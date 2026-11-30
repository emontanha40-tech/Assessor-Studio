"""Rotas da Sala de Evolução (usa a lógica real de `app/evolution.py`)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException

from app import evolution


def create_evolution_router(get_current_user: Callable[..., str], agents_dir: Callable[[], Path], jobs_db: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/api/agents/evolution")
    async def get_agents_evolution(user_id: str = Depends(get_current_user)) -> dict:
        """Histórico de propostas (com evidência e estado de prova) e métricas reais."""
        now = time.time()
        await asyncio.to_thread(evolution.evaluate_trials, jobs_db, agents_dir(), now)
        sig = await asyncio.to_thread(evolution.collect_signals, jobs_db, now, 3650)
        log = evolution.load_log(agents_dir())
        stats = {"total_jobs": sig["total_jobs"], "done_jobs": sig["done_jobs"], "error_jobs": sig["error_jobs"]}
        return {"ok": True, "stats": stats, "proposals": list(reversed(log))}

    @router.post("/api/agents/retrospective")
    async def run_agents_retrospective(user_id: str = Depends(get_current_user)) -> dict:
        """Retrospectiva baseada em fatos reais: só gera proposta quando há evidência."""
        res = await asyncio.to_thread(evolution.run_retrospective, jobs_db, agents_dir())
        return {"ok": True, "created": len(res["created"]), "proposals": res["proposals"], "signals": res["signals"]}

    @router.post("/api/agents/evolve")
    async def approve_agent_evolution(req: dict[str, Any], user_id: str = Depends(get_current_user)) -> dict:
        """Aprova uma proposta: a habilidade entra em prova; a nota só sobe quando a melhoria for comprovada."""
        prop_id = str(req.get("proposal_id") or "").strip()
        if not prop_id:
            raise HTTPException(status_code=400, detail="proposal_id obrigatório")
        try:
            res = await asyncio.to_thread(evolution.approve, prop_id, jobs_db, agents_dir())
        except (KeyError, LookupError) as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0]) if exc.args else "Não encontrado") from exc
        if res["already"]:
            return {"ok": True, "already_approved": True, "proposal": res["proposal"]}
        return {"ok": True, "agent": res["agent"], "proposal": res["proposal"]}

    @router.get("/api/agents/lessons")
    async def agents_lessons(user_id: str = Depends(get_current_user)) -> dict:
        """Lições que os agentes compartilham entre si (entram no prompt do CEO e da Sala de Programação)."""
        return {"ok": True, "digest": evolution.lessons_digest(agents_dir())}

    return router
