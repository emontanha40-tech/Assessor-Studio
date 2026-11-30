"""Extensão MCP de Observabilidade Operacional (somente leitura) do Assessor-Studio.

Compõe o Hub MCP base (`assessor.mcp_hub`) com ferramentas seguras de observabilidade:
- `docker_containers_status`: lista status de containers Docker (somente leitura)
- `service_recent_logs`: consulta enxuta e sanitizada de logs recentes de serviços permitidos
- `projects_health_check`: checagem de saúde local (/api/saude, /api/health, /) dos projetos Connect
"""

from __future__ import annotations

from app.logging_setup import get_logger
_log = get_logger(__name__)

from app.config import ASSESSOR_ROOT

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

_ASSESSOR_ROOT = ASSESSOR_ROOT
if str(_ASSESSOR_ROOT) not in sys.path:
    sys.path.insert(0, str(_ASSESSOR_ROOT))

from assessor import mcp_hub, mcp_server  # noqa: E402

from app import observability  # noqa: E402

PROTOCOL_VERSION = getattr(mcp_server, "PROTOCOL_VERSION", "2024-11-05")
SERVER_INFO = {"name": "connect-mcp-hub", "version": "1.1.0"}

ALLOWED_SYSTEM_SERVICES = {
    "assessor-studio.service",
    "antigravity-telegram-bot.service",
}
ALLOWED_USER_SERVICES = {
    "pulpito-iasd.service",
    "pulpito-iasd",
    "agiliza-ai.service",
    "agiliza-ai",
    "studio-visual-pro.service",
    "studio-visual-pro",
}
ALLOWED_DOCKER_LOG_TARGETS = {
    "docker:pixcard-web-1",
    "docker:pixcard-api-1",
    "docker:agiliza-ai-prod",
}

_SECRET_PATTERNS = [
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-+/=]{8,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password|passwd|pin)\s*[=:]\s*)([^\s,;\"']+)"),
    re.compile(r"\b(sk-[A-Za-z0-9_\-]{12,}|ghp_[A-Za-z0-9]{16,}|gho_[A-Za-z0-9]{16,})\b"),
]

_EXTRA_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "nome": "docker_containers_status",
        "descricao": "Observabilidade (somente leitura): lista status, estado e portas de containers Docker.",
        "schema": {
            "filtro": {"type": "string", "description": "Filtro opcional por nome/prefixo do container."},
            "incluir_parados": {"type": "boolean", "description": "Se true, inclui containers parados."},
        },
    },
    {
        "nome": "service_recent_logs",
        "descricao": "Observabilidade (somente leitura): retorna últimas linhas sanitizadas de log de serviços Connect permitidos.",
        "schema": {
            "servico": {"type": "string", "description": "Nome do serviço permitido (ex.: assessor-studio.service, pulpito-iasd, docker:pixcard-web-1)."},
            "linhas": {"type": "integer", "description": "Quantidade de linhas recentes (1 a 50, padrão 20)."},
        },
    },
    {
        "nome": "projects_health_check",
        "descricao": "Observabilidade (somente leitura): checa saúde local (/api/saude, /api/health, /) dos projetos Connect.",
        "schema": {
            "projeto": {"type": "string", "description": "Projeto específico opcional (ex.: Assessor-Studio, Agiliza-AI, pixcard)."},
        },
    },
]


def _redact_secrets(text: str) -> str:
    out = text
    out = _SECRET_PATTERNS[0].sub(r"\1[REDACTED]", out)
    out = _SECRET_PATTERNS[1].sub(r"\1[REDACTED]", out)
    out = _SECRET_PATTERNS[2].sub("[REDACTED]", out)
    return out


def _tool_docker_containers_status(params: dict[str, Any]) -> dict[str, Any]:
    filtro_raw = str(params.get("filtro") or "").strip()
    filtro = re.sub(r"[^a-zA-Z0-9_.\-]", "", filtro_raw)[:40]
    incluir_parados = bool(params.get("incluir_parados", False))

    cmd = ["docker", "ps"]
    if incluir_parados:
        cmd.append("-a")
    cmd.extend(["--format", "{{json .}}"])

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    except FileNotFoundError:
        return {"ok": False, "erro": "Docker CLI não disponível neste host."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "erro": "Timeout ao consultar containers Docker."}

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "falha ao consultar docker").strip()[:200]
        return {"ok": False, "erro": _redact_secrets(err)}

    containers: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except Exception as _exc:
            _log.warning("Falha tratada em _tool_docker_containers_status: %r", _exc)
            _log.debug("Detalhe da falha em _tool_docker_containers_status", exc_info=True)
            continue
        name = str(row.get("Names") or "")
        # Preserva isolamento do pastoreio.app.br (não inspeciona nem expõe)
        if "pastoreio" in name.lower():
            continue
        if filtro and filtro.lower() not in name.lower():
            continue
        containers.append(
            {
                "nome": name,
                "imagem": str(row.get("Image") or ""),
                "estado": str(row.get("State") or ""),
                "status": str(row.get("Status") or ""),
                "portas": str(row.get("Ports") or ""),
            }
        )

    return {
        "ok": True,
        "total": len(containers),
        "filtro": filtro or None,
        "containers": containers,
    }


def _tool_service_recent_logs(params: dict[str, Any]) -> dict[str, Any]:
    svc = str(params.get("servico") or "").strip()
    try:
        linhas = max(1, min(50, int(params.get("linhas", 20))))
    except (TypeError, ValueError):
        linhas = 20

    allowed_all = sorted(ALLOWED_SYSTEM_SERVICES | ALLOWED_USER_SERVICES | ALLOWED_DOCKER_LOG_TARGETS)
    if svc not in (ALLOWED_SYSTEM_SERVICES | ALLOWED_USER_SERVICES | ALLOWED_DOCKER_LOG_TARGETS):
        return {"ok": False, "erro": f"Serviço não permitido. Use um de: {allowed_all}"}

    try:
        if svc in ALLOWED_DOCKER_LOG_TARGETS:
            cname = svc.split("docker:", 1)[1]
            proc = subprocess.run(
                ["docker", "logs", "--tail", str(linhas), cname],
                capture_output=True,
                text=True,
                timeout=5,
            )
            raw = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
        elif svc in ALLOWED_USER_SERVICES:
            uid = os.getuid()
            env_u = {
                **os.environ,
                "XDG_RUNTIME_DIR": f"/run/user/{uid}",
                "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{uid}/bus",
            }
            proc = subprocess.run(
                ["journalctl", "--user", "-u", svc, "-n", str(linhas), "--no-pager", "-o", "short-iso"],
                capture_output=True,
                text=True,
                timeout=5,
                env=env_u,
            )
            raw = (proc.stdout or proc.stderr or "").strip()
        else:
            proc = subprocess.run(
                ["journalctl", "-u", svc, "-n", str(linhas), "--no-pager", "-o", "short-iso"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            raw = (proc.stdout or proc.stderr or "").strip()
    except FileNotFoundError:
        return {"ok": False, "erro": "Utilitário de log indisponível neste host."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "erro": "Timeout ao consultar logs recentes."}

    if proc.returncode != 0 and not raw:
        return {"ok": False, "erro": f"Falha ao ler logs de {svc} (exit {proc.returncode})."}

    sanitized_lines = [_redact_secrets(ln)[:300] for ln in raw.splitlines()[-linhas:]]
    return {
        "ok": True,
        "servico": svc,
        "linhas_solicitadas": linhas,
        "total_linhas": len(sanitized_lines),
        "logs": sanitized_lines,
    }


def _tool_projects_health_check(params: dict[str, Any]) -> dict[str, Any]:
    proj = str(params.get("projeto") or "").strip() or None
    return observability.check_all_projects_health(projeto=proj)


_EXTRA_REGISTRY = {
    "docker_containers_status": _tool_docker_containers_status,
    "service_recent_logs": _tool_service_recent_logs,
    "projects_health_check": _tool_projects_health_check,
}


def listar_ferramentas() -> list[dict[str, str]]:
    base = list(mcp_hub.listar_ferramentas())
    extras = [{"nome": t["nome"], "descricao": t["descricao"]} for t in _EXTRA_TOOL_SPECS]
    return base + extras


def executar_ferramenta(nome: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    fn = _EXTRA_REGISTRY.get(nome)
    if fn is not None:
        try:
            return fn(params or {})
        except Exception as exc:
            _log.warning("Falha tratada em executar_ferramenta: %r", exc)
            _log.debug("Detalhe da falha em executar_ferramenta", exc_info=True)
            return {"ok": False, "erro": _redact_secrets(str(exc))[:200]}
    return mcp_hub.executar_ferramenta(nome, params)


def _rpc_tools() -> list[dict[str, Any]]:
    base_tools = list(mcp_server._tools())
    extra_tools = [
        {
            "name": t["nome"],
            "description": t["descricao"],
            "inputSchema": {"type": "object", "properties": t["schema"]},
        }
        for t in _EXTRA_TOOL_SPECS
    ]
    return base_tools + extra_tools


def handle_rpc(msg: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
    """Processa requisição MCP JSON-RPC 2.0 cobrindo Hub base + Observabilidade Studio."""
    if isinstance(msg, list):
        res = [r for r in (handle_rpc(m) for m in msg) if r is not None]
        return res or None
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return mcp_server._err(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    rid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if "id" not in msg:
        return None
    if method == "initialize":
        result: Any = {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": _rpc_tools()}
    elif method == "tools/call":
        name = params.get("name")
        if name not in {t["name"] for t in _rpc_tools()}:
            return mcp_server._err(rid, -32602, f"Unknown tool: {name}")
        r = executar_ferramenta(name, params.get("arguments") or {})
        result = {"content": [{"type": "text", "text": json.dumps(r, ensure_ascii=False)}], "isError": not r.get("ok", False)}
    else:
        return mcp_server._err(rid, -32601, f"Method not found: {method}")
    return {"jsonrpc": "2.0", "id": rid, "result": result}
