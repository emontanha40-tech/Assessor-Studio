"""Missão 3 — Fábrica Noturna (fila autônoma programada da Connect).

A fila guarda os pedidos; o executor (em `app/main.py`) só roda se `STUDIO_NIGHT_FACTORY=1`,
apenas dentro da janela da noite e uma tarefa por vez. Tarefas interrompidas por reinício voltam
para a fila (no máximo 2 tentativas).
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from app.config import STUDIO_ROOT
from app.logging_setup import get_logger

_log = get_logger(__name__)

QUEUE_FILE = STUDIO_ROOT / "data/night_factory/queue.json"
MAX_ATTEMPTS = 2
WINDOW_START = int(os.getenv("STUDIO_NIGHT_START", "22"))
WINDOW_END = int(os.getenv("STUDIO_NIGHT_END", "6"))
TZ_NAME = os.getenv("STUDIO_TZ", "America/Sao_Paulo")
_LOCK = threading.Lock()


def enabled() -> bool:
    return os.getenv("STUDIO_NIGHT_FACTORY") == "1"


def local_hour(now: float | None = None) -> int:
    return datetime.fromtimestamp(now if now is not None else time.time(), ZoneInfo(TZ_NAME)).hour


def in_window(hour: int, start: int | None = None, end: int | None = None) -> bool:
    """Janela que pode atravessar a meia-noite (ex.: 22h–6h)."""
    a = WINDOW_START if start is None else start
    b = WINDOW_END if end is None else end
    return (a <= hour < b) if a < b else (hour >= a or hour < b)


def _load_queue() -> list[dict[str, Any]]:
    if not QUEUE_FILE.is_file():
        return []
    try:
        data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        _log.error("Fila noturna ilegível: %s", QUEUE_FILE, exc_info=True)
        return []


def _save_queue(items: list[dict[str, Any]]) -> None:
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = QUEUE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, QUEUE_FILE)


def enqueue_night_mission(project: str, title: str, prompt: str) -> dict[str, Any]:
    with _LOCK:
        items = _load_queue()
        item = {
            "id": f"nf_{int(time.time())}_{len(items) + 1}",
            "project": (project or "studio-visual-pro").strip(),
            "title": (title or "Missão Noturna").strip()[:80],
            "prompt": (prompt or "").strip(),
            "status": "na_fila",
            "attempts": 0,
            "created_at": int(time.time()),
        }
        items.append(item)
        _save_queue(items)
    return {"ok": True, "item": item, "total_na_fila": sum(1 for x in items if x["status"] == "na_fila")}


def list_night_queue() -> dict[str, Any]:
    items = _load_queue()
    return {"ok": True, "total": len(items), "items": list(reversed(items[-30:]))}


def items_with_status(status: str) -> list[dict[str, Any]]:
    return [x for x in _load_queue() if x.get("status") == status]


def update_item(item_id: str, **fields: Any) -> None:
    with _LOCK:
        items = _load_queue()
        for x in items:
            if x.get("id") == item_id:
                x.update(fields)
        _save_queue(items)


def claim_next() -> dict[str, Any] | None:
    """Pega o próximo pedido da fila e marca como 'executando'."""
    with _LOCK:
        items = _load_queue()
        for x in items:
            if x.get("status") == "na_fila" and x.get("prompt"):
                x.update(status="executando", attempts=int(x.get("attempts") or 0) + 1, started_at=int(time.time()))
                _save_queue(items)
                return dict(x)
    return None


def recover_interrupted(job_alive: Callable[[str], bool]) -> int:
    """No início: pedidos 'executando' sem job vivo (reinício) voltam à fila ou viram erro."""
    n = 0
    with _LOCK:
        items = _load_queue()
        for x in items:
            if x.get("status") == "executando" and not job_alive(x.get("job_id") or ""):
                if int(x.get("attempts") or 0) >= MAX_ATTEMPTS:
                    x.update(status="erro", error="interrompido por reinício (limite de tentativas)")
                else:
                    x.update(status="na_fila")
                n += 1
        if n:
            _save_queue(items)
    if n:
        _log.warning("Fábrica Noturna: %d pedido(s) interrompido(s) por reinício foram reavaliados.", n)
    return n
