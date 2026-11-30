"""Aprovações do pastor (cartão "Aprovar?").

Cada pedido negado pela política vira um registro. O pastor aprova ou recusa; se aprovar, a liberação vale
**uma única vez** (`consume`), **só para o comando exato** e **por tempo limitado** (30 min por padrão).
O cliente nunca envia o padrão de liberação: ele nasce no servidor, a partir do que o agente tentou.
"""

from __future__ import annotations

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
TTL_S = int(float(os.getenv("STUDIO_APPROVAL_TTL_MIN", "30")) * 60)
MAX_PENDENTES = 20

PENDENTE, APROVADA, RECUSADA, USADA, EXPIRADA, BLOQUEADA = "pendente", "aprovada", "recusada", "usada", "expirada", "bloqueada"

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS approvals ("
    "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, project TEXT, job_id TEXT, tool TEXT, title TEXT, why TEXT, detail TEXT, "
    "pattern TEXT, can_approve INTEGER NOT NULL, status TEXT NOT NULL, cwd TEXT, "
    "created_at REAL NOT NULL, decided_at REAL, used_at REAL)"
)


def _publico(r: sqlite3.Row) -> dict[str, Any]:
    return {"id": r["id"], "title": r["title"], "why": r["why"], "detail": r["detail"], "project": r["project"] or "",
            "can_approve": bool(r["can_approve"]) and r["status"] == PENDENTE, "status": r["status"]}


class ApprovalStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or DEFAULT_DB)

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute(_SCHEMA)
        return conn

    def create_many(self, user_id: str, project: str, job_id: str, decisoes: list[dict[str, Any]], cwd: str,
                    now: float | None = None) -> list[dict[str, Any]]:
        """Registra os pedidos negados. Pedido igual ainda pendente é reaproveitado (sem cartão repetido)."""
        t = now if now is not None else time.time()
        out: list[dict[str, Any]] = []
        with self._conn() as conn:
            self._expirar(conn, t)
            pend = conn.execute("SELECT COUNT(*) FROM approvals WHERE user_id=? AND status=?", (user_id, PENDENTE)).fetchone()[0]
            for d in decisoes:
                aprovavel = bool(d.get("can_approve")) and bool(d.get("pattern"))
                if aprovavel:
                    ja = conn.execute("SELECT * FROM approvals WHERE user_id=? AND status=? AND pattern=? AND COALESCE(project,'')=?",
                                      (user_id, PENDENTE, d["pattern"], project or "")).fetchone()
                    if ja is not None:
                        out.append(_publico(ja))
                        continue
                    if pend >= MAX_PENDENTES:
                        _log.warning("Aprovações pendentes demais (%d) para %s; pedido ignorado.", pend, user_id)
                        continue
                    pend += 1
                rid = secrets.token_hex(6)
                conn.execute(
                    "INSERT INTO approvals (id,user_id,project,job_id,tool,title,why,detail,pattern,can_approve,status,cwd,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (rid, user_id, project or "", job_id or "", d.get("tool", ""), d.get("title", ""), d.get("why", ""),
                     d.get("detail", ""), d.get("pattern", "") if aprovavel else "", 1 if aprovavel else 0,
                     PENDENTE if aprovavel else BLOQUEADA, cwd, t),
                )
                out.append(_publico(conn.execute("SELECT * FROM approvals WHERE id=?", (rid,)).fetchone()))
        return out

    @staticmethod
    def _expirar(conn: sqlite3.Connection, t: float) -> None:
        conn.execute("UPDATE approvals SET status=? WHERE status=? AND created_at < ?", (EXPIRADA, PENDENTE, t - TTL_S))
        conn.execute("UPDATE approvals SET status=? WHERE status=? AND decided_at < ?", (EXPIRADA, APROVADA, t - TTL_S))

    def list_pending(self, user_id: str, now: float | None = None) -> list[dict[str, Any]]:
        t = now if now is not None else time.time()
        with self._conn() as conn:
            self._expirar(conn, t)
            rows = conn.execute("SELECT * FROM approvals WHERE user_id=? AND status=? ORDER BY created_at", (user_id, PENDENTE)).fetchall()
        return [_publico(r) for r in rows]

    def get(self, approval_id: str, user_id: str) -> dict[str, Any] | None:
        """Só o dono enxerga. Inclui dados internos (`pattern`, `cwd`) — não devolver ao cliente."""
        with self._conn() as conn:
            r = conn.execute("SELECT * FROM approvals WHERE id=? AND user_id=?", (approval_id, user_id)).fetchone()
        return dict(r) if r else None

    def decide(self, approval_id: str, user_id: str, aprovar: bool, now: float | None = None) -> dict[str, Any]:
        """Aprova ou recusa. Levanta KeyError (não existe/não é seu) ou ValueError (não dá mais para decidir)."""
        t = now if now is not None else time.time()
        with self._conn() as conn:
            self._expirar(conn, t)
            r = conn.execute("SELECT * FROM approvals WHERE id=? AND user_id=?", (approval_id, user_id)).fetchone()
            if r is None:
                raise KeyError("Pedido não encontrado")
            if r["status"] == BLOQUEADA or not r["can_approve"]:
                raise ValueError("Isto é bloqueado por segurança e não pode ser aprovado.")
            if r["status"] == EXPIRADA:
                raise ValueError("O pedido expirou. Peça de novo ao agente.")
            if r["status"] != PENDENTE:
                raise ValueError("Este pedido já foi decidido.")
            conn.execute("UPDATE approvals SET status=?, decided_at=? WHERE id=?", (APROVADA if aprovar else RECUSADA, t, approval_id))
            r2 = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
        _log.info("Aprovação %s %s por %s (%s).", approval_id, "APROVADA" if aprovar else "recusada", user_id, r2["title"])
        return dict(r2)

    def consume(self, approval_id: str, user_id: str, now: float | None = None) -> str | None:
        """Gasta a aprovação (uso único). Devolve o padrão liberado, ou None se não vale (outro dono, já usada, expirada...)."""
        t = now if now is not None else time.time()
        with self._conn() as conn:
            self._expirar(conn, t)
            r = conn.execute("SELECT pattern FROM approvals WHERE id=? AND user_id=? AND status=?", (approval_id, user_id, APROVADA)).fetchone()
            if r is None:
                return None
            n = conn.execute("UPDATE approvals SET status=?, used_at=? WHERE id=? AND status=?", (USADA, t, approval_id, APROVADA)).rowcount
            return r["pattern"] if n == 1 and r["pattern"] else None
