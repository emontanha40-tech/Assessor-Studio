"""Tokens de acesso ao MCP (para clientes externos, como o Claude, que não fazem login por PIN).

- O token é mostrado UMA vez na criação; no banco fica só o hash (SHA-256).
- Todo token tem dono, validade e pode ser revogado.
- Escopos:
    * ``read``: só as ferramentas de leitura da lista `READ_TOOLS`;
    * ``full``: todas as ferramentas (só o usuário admin pode criar).
Sessões por cookie (PIN) continuam como antes.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

from app.config import STUDIO_ROOT
from app.logging_setup import get_logger

_log = get_logger(__name__)

DEFAULT_DB = STUDIO_ROOT / "data" / "jobs.db"
TOKEN_PREFIX = "mcp_"
DEFAULT_DAYS = 90
MAX_DAYS = 365
SCOPES = ("read", "full")

# Ferramentas que um token "read" pode chamar (todas somente leitura).
# Conferidas no código do Assessor-Programacao (mcp_hub.py): só leem. `memoria_anotar` GRAVA, por isso fica só no escopo `full`.
_BASE_READ_TOOLS = {
    "docker_containers_status", "service_recent_logs", "projects_health_check",  # observabilidade do Studio
    "git_status", "systemd_status", "memoria_buscar", "finops_relatorio",          # hub base (somente leitura)
}


def read_tools() -> set[str]:
    """Lista de leitura; dá para acrescentar nomes em STUDIO_MCP_READ_TOOLS (separados por vírgula)."""
    extra = {t.strip() for t in os.getenv("STUDIO_MCP_READ_TOOLS", "").split(",") if t.strip()}
    return _BASE_READ_TOOLS | extra


def tool_allowed(scope: str, tool: str) -> bool:
    return scope == "full" or (scope == "read" and tool in read_tools())


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS mcp_tokens ("
    "id TEXT PRIMARY KEY, name TEXT NOT NULL, user_id TEXT NOT NULL, scope TEXT NOT NULL, "
    "token_hash TEXT NOT NULL UNIQUE, created_at REAL NOT NULL, expires_at REAL NOT NULL, "
    "last_used_at REAL, revoked_at REAL)"
)


class TokenStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or DEFAULT_DB)

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute(_SCHEMA)
        return conn

    def create(self, user_id: str, name: str, scope: str = "read", days: int = DEFAULT_DAYS, now: float | None = None) -> dict[str, Any]:
        if scope not in SCOPES:
            raise ValueError("Escopo inválido: use 'read' ou 'full'.")
        days = max(1, min(MAX_DAYS, int(days)))
        t = now if now is not None else time.time()
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        tid = secrets.token_hex(6)
        clean = (name or "").strip()[:60] or "sem nome"
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO mcp_tokens (id, name, user_id, scope, token_hash, created_at, expires_at) VALUES (?,?,?,?,?,?,?)",
                (tid, clean, user_id, scope, _hash(token), t, t + days * 86400),
            )
        _log.info("Token MCP criado (id=%s, dono=%s, escopo=%s, validade=%dd).", tid, user_id, scope, days)
        return {"id": tid, "name": clean, "scope": scope, "expires_at": t + days * 86400, "token": token}

    def verify(self, token: str | None, now: float | None = None) -> dict[str, Any] | None:
        """Devolve {id, user_id, scope} se o token existir, não expirou e não foi revogado."""
        if not token or not token.startswith(TOKEN_PREFIX) or len(token) > 200:
            return None
        t = now if now is not None else time.time()
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM mcp_tokens WHERE token_hash=?", (_hash(token),)).fetchone()
            if row is None or row["revoked_at"] is not None or row["expires_at"] <= t:
                return None
            conn.execute("UPDATE mcp_tokens SET last_used_at=? WHERE id=?", (t, row["id"]))
            return {"token_id": row["id"], "user_id": row["user_id"], "scope": row["scope"]}

    def list(self, user_id: str | None = None) -> list[dict[str, Any]]:
        q = "SELECT id, name, user_id, scope, created_at, expires_at, last_used_at, revoked_at FROM mcp_tokens"
        args: tuple = ()
        if user_id:
            q += " WHERE user_id=?"
            args = (user_id,)
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(q + " ORDER BY created_at DESC", args).fetchall()]

    def revoke(self, token_id: str, user_id: str | None = None, now: float | None = None) -> bool:
        """Revoga um token (se `user_id` for dado, só se for dono dele)."""
        t = now if now is not None else time.time()
        q = "UPDATE mcp_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL"
        args: list[Any] = [t, token_id]
        if user_id:
            q += " AND user_id=?"
            args.append(user_id)
        with self._conn() as conn:
            changed = conn.execute(q, args).rowcount > 0
        if changed:
            _log.info("Token MCP revogado (id=%s).", token_id)
        return changed
