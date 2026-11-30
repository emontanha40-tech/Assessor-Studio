"""Rotas do cartão "Aprovar?": listar pendentes e decidir (aprovar libera UMA vez e já continua a tarefa)."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import permissions
from app.approvals import ApprovalStore
from app.logging_setup import get_logger

_log = get_logger(__name__)


class DecideReq(BaseModel):
    approve: bool


def create_approvals_router(get_current_user: Callable[..., str], store: ApprovalStore,
                            start_follow_up: Callable[[str, str, str, str], tuple[str, str, int]]) -> APIRouter:
    """`start_follow_up(user_id, projeto, mensagem, approval_id)` inicia a tarefa de continuação e devolve (job_id, eta, segundos)."""
    router = APIRouter()

    @router.get("/api/approvals")
    async def listar(status: str = "pending", user_id: str = Depends(get_current_user)) -> dict:
        if status != "pending":
            raise HTTPException(status_code=400, detail="Só é possível listar os pedidos pendentes.")
        return {"ok": True, "approvals": await asyncio.to_thread(store.list_pending, user_id)}

    @router.post("/api/approvals/{approval_id}/decide")
    async def decidir(approval_id: str, req: DecideReq, user_id: str = Depends(get_current_user)) -> dict[str, Any]:
        try:
            ap = await asyncio.to_thread(store.decide, approval_id, user_id, req.approve)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not req.approve:
            return {"ok": True, "status": ap["status"]}
        msg = permissions.prompt_de_continuacao({"title": ap["title"], "detail": ap["detail"]})
        # direto no laço de eventos (cria uma tarefa em segundo plano; não pode rodar em thread auxiliar)
        job_id, eta_label, eta_secs = start_follow_up(user_id, ap["project"] or "", msg, approval_id)
        return {"ok": True, "status": ap["status"], "job_id": job_id, "eta_label": eta_label, "eta_secs": eta_secs}

    return router
