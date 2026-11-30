"""Rotas MCP do Assessor-Studio (REST + JSON-RPC 2.0) com Observabilidade Operacional."""

from __future__ import annotations

import asyncio
import time
from typing import Callable

from assessor import mcp_server
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import mcp_observability
from app.logging_setup import get_logger

_log = get_logger(__name__)


class McpCallReq(BaseModel):
    tool: str
    params: dict = {}


def create_mcp_router(get_current_user: Callable[..., str]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/mcp/tools")
    async def mcp_tools(user_id: str = Depends(get_current_user)) -> dict:
        return {"tools": mcp_observability.listar_ferramentas()}

    @router.post("/api/mcp/rpc")
    async def mcp_rpc(request: Request, user_id: str = Depends(get_current_user)):
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(mcp_server._err(None, -32700, "Parse error"))
        res = await asyncio.to_thread(mcp_observability.handle_rpc, body)
        if isinstance(body, dict) and body.get("method") == "tools/call":
            _log.info("MCP rpc tools/call tool=%s usuario=%s", (body.get("params") or {}).get("name"), user_id)
        return Response(status_code=202) if res is None else JSONResponse(res)

    @router.post("/api/mcp/call")
    async def mcp_call(req: McpCallReq, user_id: str = Depends(get_current_user)) -> dict:
        t0 = time.time()
        res = await asyncio.to_thread(mcp_observability.executar_ferramenta, req.tool, req.params)
        _log.info("MCP call tool=%s usuario=%s ok=%s ms=%d", req.tool, user_id, res.get("ok"), (time.time() - t0) * 1000)
        return res

    return router
