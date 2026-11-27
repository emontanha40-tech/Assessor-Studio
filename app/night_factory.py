"""Missão 3 — Fábrica Noturna (Fila Autônoma Programada da Connect)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

QUEUE_FILE = Path("/home/ubuntu/workspaces/Projetos/Assessor-Studio/data/night_factory/queue.json")


def _load_queue() -> list[dict[str, Any]]:
    if not QUEUE_FILE.is_file():
        return []
    try:
        data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_queue(items: list[dict[str, Any]]) -> None:
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    QUEUE_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def enqueue_night_mission(project: str, title: str, prompt: str) -> dict[str, Any]:
    items = _load_queue()
    item = {
        "id": f"nf_{int(time.time())}_{len(items) + 1}",
        "project": (project or "studio-visual-pro").strip(),
        "title": (title or "Missão Noturna").strip()[:80],
        "prompt": (prompt or "").strip(),
        "status": "na_fila",
        "created_at": int(time.time()),
    }
    items.append(item)
    _save_queue(items)
    return {"ok": True, "item": item, "total_na_fila": sum(1 for x in items if x["status"] == "na_fila")}


def list_night_queue() -> dict[str, Any]:
    items = _load_queue()
    return {"ok": True, "total": len(items), "items": list(reversed(items[-30:]))}
