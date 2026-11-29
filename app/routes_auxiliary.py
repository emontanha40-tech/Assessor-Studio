"""Rotas auxiliares modularizadas do Assessor-Studio (Screenshot, Decisões, Site Builder, Reverse, Backoffice, Missões)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel


class ScreenshotReq(BaseModel):
    url: str
    wait_ms: int = 1500


class DecisaoReq(BaseModel):
    project: str
    title: str
    summary: str
    impact: str = "alto"


def capture_screenshot_sync(url: str, wait_ms: int = 1500, screenshots_dir: Path | None = None) -> Path | None:
    """Captura screenshot de uma URL via Playwright headless de forma segura."""
    try:
        from playwright.sync_api import sync_playwright

        out_dir = screenshots_dir or (Path(__file__).resolve().parent.parent / "static" / "screenshots")
        out_dir.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"])
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url, timeout=15000, wait_until="load")
            if wait_ms > 0:
                page.wait_for_timeout(min(wait_ms, 5000))
            clean_host = (
                url.replace("https://", "").replace("http://", "").replace("/", "_").replace(":", "_").replace("?", "_")[:30]
            )
            fname = f"{int(time.time())}_{clean_host}.png"
            dest = out_dir / fname
            page.screenshot(path=str(dest), full_page=False)
            browser.close()
            return dest
    except Exception:
        return None


def create_auxiliary_router(
    get_current_user: Callable[..., str],
    mentalista: Any,
    static_dir: Path,
    screenshots_dir: Path,
    studio_root: Path | None = None,
) -> APIRouter:
    router = APIRouter()
    data_root = (studio_root or Path("/home/ubuntu/workspaces/Projetos/Assessor-Studio")) / "data"

    @router.get("/api/screenshot")
    async def get_screenshot(url: str, wait_ms: int = 1500) -> FileResponse:
        if not url.startswith("http://") and not url.startswith("https://"):
            raise HTTPException(status_code=400, detail="URL inválida")
        fp = await asyncio.to_thread(capture_screenshot_sync, url, wait_ms, screenshots_dir)
        if not fp or not fp.is_file():
            raise HTTPException(status_code=500, detail="Falha ao capturar screenshot")
        return FileResponse(fp, media_type="image/png")

    @router.post("/api/screenshot")
    async def post_screenshot(req: ScreenshotReq) -> dict:
        if not req.url.startswith("http://") and not req.url.startswith("https://"):
            raise HTTPException(status_code=400, detail="URL inválida")
        fp = await asyncio.to_thread(capture_screenshot_sync, req.url, req.wait_ms, screenshots_dir)
        if not fp or not fp.is_file():
            raise HTTPException(status_code=500, detail="Falha ao capturar screenshot")
        return {"ok": True, "url": f"/static/screenshots/{fp.name}", "name": fp.name}

    @router.post("/api/decisao")
    async def registrar_decisao(req: DecisaoReq, user_id: str = Depends(get_current_user)) -> dict:
        did = mentalista.registrar_decisao(req.project, req.title, req.summary, req.impact)
        return {"ok": True, "id": did}

    @router.get("/api/decisoes")
    async def listar_decisoes(project: str = "", user_id: str = Depends(get_current_user)) -> dict:
        decs = mentalista.obter_decisoes_projeto(project, limite=15)
        return {"project": project, "decisoes": decs}

    @router.get("/api/site-builder/presets")
    async def site_builder_presets(user_id: str = Depends(get_current_user)) -> dict:
        from site_builder.engine import DEFAULT_MODULES, SCROLL_PRESETS, TEMPLATES

        return {"presets": SCROLL_PRESETS, "modulos": DEFAULT_MODULES, "modelos": TEMPLATES}

    @router.post("/api/site-builder/ai-copy")
    async def site_builder_ai_copy(request: Request, user_id: str = Depends(get_current_user)) -> dict:
        body = await request.json()
        marca = str(body.get("marca") or "Connect").strip()
        nicho = str(body.get("nicho") or "tecnologia e automação sob medida").strip()
        diferencial = str(body.get("diferencial") or "personalização real para o dia a dia do cliente").strip()
        return {
            "ok": True,
            "slogan": f"{marca}: conectando você ao que há de melhor.",
            "subtitulo": f"Soluções em {nicho} desenhadas com {diferencial} — sem pacotes engessados.",
        }

    @router.post("/api/site-builder/upload")
    async def site_builder_upload(file: UploadFile = File(...), user_id: str = Depends(get_current_user)) -> dict:
        up_dir = data_root / "site_uploads"
        up_dir.mkdir(parents=True, exist_ok=True)
        safe_name = "".join(c for c in (file.filename or "asset.jpg") if c.isalnum() or c in (".", "-", "_")) or "asset.jpg"
        dest = up_dir / f"{int(time.time())}_{safe_name}"
        dest.write_bytes(await file.read())
        return {"ok": True, "path": str(dest), "filename": dest.name}

    @router.post("/api/site-builder/build")
    async def site_builder_build(request: Request, user_id: str = Depends(get_current_user)) -> dict:
        from site_builder.engine import SiteBriefing, build_site

        body = await request.json()
        briefing = SiteBriefing.from_dict(body if isinstance(body, dict) else {})
        safe_slug = "".join(c for c in briefing.slug if c.isalnum() or c in ("-", "_")) or "site-gerado"
        out_dir = Path("/home/ubuntu/workspaces/Projetos") / f"site-{safe_slug}"
        return await asyncio.to_thread(build_site, briefing, out_dir)

    @router.get("/site-builder")
    async def site_builder_ui() -> FileResponse:
        return FileResponse(
            static_dir / "site-builder.html",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @router.get("/api/site-builder/preview/{slug}/{filepath:path}")
    async def site_builder_preview(slug: str, filepath: str = "index.html") -> FileResponse:
        safe_slug = "".join(c for c in slug if c.isalnum() or c in ("-", "_")) or "connect-oficial"
        base = (Path("/home/ubuntu/workspaces/Projetos") / f"site-{safe_slug}").resolve()
        target = (base / (filepath or "index.html")).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            raise HTTPException(status_code=404, detail="Arquivo não encontrado")
        return FileResponse(target, headers={"Cache-Control": "no-store"})

    @router.post("/api/reverse/analyze")
    async def reverse_analyze(request: Request, user_id: str = Depends(get_current_user)) -> dict:
        """Agente Engenheiro Reverso Digital: disseca URLs, imagens ou vídeos."""
        from app.reverse_engineer import analyze_media_file, analyze_url

        ctype = (request.headers.get("content-type") or "").lower()
        if "multipart/form-data" in ctype:
            form = await request.form()
            up = form.get("file")
            if up is None or not hasattr(up, "read"):
                raise HTTPException(status_code=400, detail="Envie um arquivo em 'file' ou uma 'url' em JSON")
            up_dir = data_root / "reverse_uploads"
            up_dir.mkdir(parents=True, exist_ok=True)
            safe = "".join(c for c in (getattr(up, "filename", "") or "ref.bin") if c.isalnum() or c in (".", "-", "_")) or "ref.bin"
            dest = up_dir / f"{int(time.time())}_{safe}"
            dest.write_bytes(await up.read())
            return await asyncio.to_thread(analyze_media_file, dest)
        body = await request.json()
        url = str(body.get("url") or "").strip()
        if not url:
            raise HTTPException(status_code=400, detail="Informe 'url' para engenharia reversa")
        return await asyncio.to_thread(analyze_url, url)

    @router.post("/api/backoffice/contrato")
    async def backoffice_contrato(request: Request, user_id: str = Depends(get_current_user)) -> dict:
        from app.backoffice import gerar_contrato

        return await asyncio.to_thread(gerar_contrato, await request.json())

    @router.post("/api/backoffice/nfe")
    async def backoffice_nfe(request: Request, user_id: str = Depends(get_current_user)) -> dict:
        from app.backoffice import emitir_nfe

        return await asyncio.to_thread(emitir_nfe, await request.json())

    @router.post("/api/backoffice/disparo")
    async def backoffice_disparo(request: Request, user_id: str = Depends(get_current_user)) -> dict:
        from app.backoffice import agendar_disparo

        return await asyncio.to_thread(agendar_disparo, await request.json())

    @router.post("/api/missions/plan")
    async def create_mission_plan(request: Request, user_id: str = Depends(get_current_user)) -> dict:
        """Agente Gerente de Missões & Produto (PM IA): gera plano completo de missão com squad, custo e blocos."""
        from app.missions import plan_mission

        return await asyncio.to_thread(plan_mission, await request.json())

    return router
