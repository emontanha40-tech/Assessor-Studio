"""Rotas MCP do Assessor-Studio (REST + JSON-RPC 2.0) com observabilidade, tokens e escopos.

Quem pode chamar:
- sessão por cookie (login com PIN): acesso total, como antes;
- token `Authorization: Bearer mcp_...` (para clientes externos): escopo `read` ou `full`.
A criação e a revogação de tokens só aceitam a sessão por cookie (um token não cria outro token).
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any, Callable

from assessor import mcp_hub, mcp_server
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import mcp_auth, mcp_observability, security
from app.logging_setup import get_logger

_log = get_logger(__name__)

_FORBIDDEN = -32001


class McpCallReq(BaseModel):
    tool: str
    params: dict = {}


class TokenReq(BaseModel):
    name: str = ""
    scope: str = "read"
    days: int = mcp_auth.DEFAULT_DAYS


def _deny(msg: Any, scope: str) -> dict | None:
    """Erro JSON-RPC se a mensagem chama uma ferramenta que o escopo não permite."""
    if isinstance(msg, dict) and msg.get("method") == "tools/call":
        name = (msg.get("params") or {}).get("name")
        if not mcp_auth.tool_allowed(scope, str(name)):
            return {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": _FORBIDDEN, "message": f"Sem permissão: o token (escopo '{scope}') não pode usar '{name}'."}}
    return None


def _dispatch(body: Any, scope: str) -> Any:
    if isinstance(body, list):
        res = [r for r in (_dispatch(m, scope) for m in body) if r is not None]
        return res or None
    denied = _deny(body, scope)
    if denied is not None:
        return denied
    res = mcp_observability.handle_rpc(body)
    if isinstance(res, dict) and scope != "full" and isinstance(body, dict) and body.get("method") == "tools/list":
        tools = (res.get("result") or {}).get("tools")
        if isinstance(tools, list):
            res["result"]["tools"] = [t for t in tools if mcp_auth.tool_allowed(scope, str(t.get("name")))]
    return res


def create_mcp_router(get_current_user: Callable[..., str], token_db: Path | None = None) -> APIRouter:
    router = APIRouter()
    store = mcp_auth.TokenStore(token_db)
    limiter = security.SlidingWindowLimiter(limit=int(os.getenv("STUDIO_MCP_RATE", "60")), window=60)

    async def principal(request: Request) -> dict:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            who = await asyncio.to_thread(store.verify, auth[7:].strip())
            if who is None:
                _log.warning("MCP: token inválido, expirado ou revogado.")
                raise HTTPException(status_code=401, detail="Token inválido, expirado ou revogado", headers={"WWW-Authenticate": "Bearer"})
            who["via"] = f"token:{who['token_id']}"
        else:
            who = {"user_id": get_current_user(request.cookies.get("studio_session")), "scope": "full", "token_id": None}
            who["via"] = "cookie"
        if not limiter.allow(who["via"] + "|" + who["user_id"]):
            _log.warning("MCP: limite de chamadas por minuto excedido (%s).", who["via"])
            raise HTTPException(status_code=429, detail="Muitas chamadas. Aguarde um minuto.", headers={"Retry-After": "60"})
        return who

    @router.get("/api/mcp/tools")
    async def mcp_tools(who: dict = Depends(principal)) -> dict:
        try:
            tools = mcp_observability.listar_ferramentas()
        except Exception:
            _log.error("MCP: falha na lista com observabilidade; usando o hub base.", exc_info=True)
            tools = mcp_hub.listar_ferramentas()
        return {"tools": [t for t in tools if mcp_auth.tool_allowed(who["scope"], t["nome"])]}

    @router.post("/api/mcp/rpc")
    async def mcp_rpc(request: Request, who: dict = Depends(principal)):
        try:
            body = await request.json()
        except Exception:
            _log.warning("MCP rpc: JSON inválido recebido de %s.", who["via"])
            return JSONResponse(mcp_server._err(None, -32700, "Parse error"))
        try:
            res = await asyncio.to_thread(_dispatch, body, who["scope"])
        except Exception:
            _log.error("MCP rpc: falha na extensão de observabilidade.", exc_info=True)
            if who["scope"] != "full":
                # o plano B (servidor base) não confere escopo: só pode ser usado com acesso total
                return JSONResponse(mcp_server._err(None, -32603, "Erro interno do servidor MCP"))
            res = await asyncio.to_thread(mcp_server.handle, body)
        if isinstance(body, dict) and body.get("method") == "tools/call":
            _log.info("MCP rpc tools/call tool=%s usuario=%s via=%s", (body.get("params") or {}).get("name"), who["user_id"], who["via"])
        return Response(status_code=202) if res is None else JSONResponse(res)

    @router.post("/api/mcp/call")
    async def mcp_call(req: McpCallReq, who: dict = Depends(principal)):
        if not mcp_auth.tool_allowed(who["scope"], req.tool):
            _log.warning("MCP call negada: tool=%s via=%s escopo=%s", req.tool, who["via"], who["scope"])
            return JSONResponse(status_code=403, content={"ok": False, "erro": f"Sem permissão: o token (escopo '{who['scope']}') não pode usar '{req.tool}'."})
        t0 = time.time()
        try:
            res = await asyncio.to_thread(mcp_observability.executar_ferramenta, req.tool, req.params)
        except Exception:
            _log.error("MCP call: falha na extensão de observabilidade; usando o hub base.", exc_info=True)
            res = await asyncio.to_thread(mcp_hub.executar_ferramenta, req.tool, req.params)
        _log.info("MCP call tool=%s usuario=%s via=%s ok=%s ms=%d", req.tool, who["user_id"], who["via"], res.get("ok"), (time.time() - t0) * 1000)
        return res

    # ---------- gestão de tokens (somente sessão por cookie) ----------

    @router.post("/api/mcp/tokens")
    async def create_token(req: TokenReq, user_id: str = Depends(get_current_user)) -> dict:
        if req.scope not in mcp_auth.SCOPES:
            raise HTTPException(status_code=400, detail="Escopo inválido: use 'read' ou 'full'.")
        if req.scope == "full" and user_id != "admin":
            raise HTTPException(status_code=403, detail="Só o administrador pode criar token com escopo 'full'.")
        created = await asyncio.to_thread(store.create, user_id, req.name, req.scope, req.days)
        return {"ok": True, **created, "aviso": "Guarde o token agora: ele não será mostrado de novo."}

    @router.get("/api/mcp/tokens")
    async def list_tokens(user_id: str = Depends(get_current_user)) -> dict:
        return {"ok": True, "tokens": await asyncio.to_thread(store.list, user_id)}

    @router.delete("/api/mcp/tokens/{token_id}")
    async def revoke_token(token_id: str, user_id: str = Depends(get_current_user)) -> dict:
        if not await asyncio.to_thread(store.revoke, token_id, user_id):
            raise HTTPException(status_code=404, detail="Token não encontrado (ou já revogado)")
        return {"ok": True}

    return router
