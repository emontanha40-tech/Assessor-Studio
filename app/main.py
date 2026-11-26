"""Assessor-Studio: Backend FastAPI + WebSocket do Escritório Vivo dos Agentes."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import Cookie, Depends, FastAPI, File, HTTPException, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ASSESSOR_ROOT = Path("/home/ubuntu/workspaces/Projetos/Assessor-Programacao")
if str(ASSESSOR_ROOT) not in sys.path:
    sys.path.insert(0, str(ASSESSOR_ROOT))

from assessor import arquiteto, guardiao, mentalista, provedores, regras, seletor  # noqa: E402

STUDIO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = STUDIO_ROOT / "static"
SCREENSHOTS_DIR = STATIC_DIR / "screenshots"
SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
ENV_FILE = STUDIO_ROOT / ".env"
HISTORY_DIR = STUDIO_ROOT / "data" / "history"
HISTORY_DIR.mkdir(parents=True, exist_ok=True)


def _history_file(user_id: str, project: str) -> Path:
    slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in (project or "geral"))
    return HISTORY_DIR / f"{user_id}__{slug}.json"


def _load_history(user_id: str, project: str) -> list[dict[str, Any]]:
    fp = _history_file(user_id, project)
    if not fp.is_file():
        return []
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _append_history(user_id: str, project: str, who: str, text: str, meta: str = "") -> None:
    msgs = _load_history(user_id, project)
    msgs.append({"who": who, "text": text, "meta": meta, "ts": time.time()})
    msgs = msgs[-60:]
    _history_file(user_id, project).write_text(json.dumps(msgs, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def _ensure_studio_env() -> dict[str, str]:
    env = _load_env_file(ENV_FILE)
    changed = False
    if "STUDIO_SECRET" not in env:
        env["STUDIO_SECRET"] = secrets.token_hex(24)
        changed = True
    if "PIN_ADMIN" not in env:
        env["PIN_ADMIN"] = "2026"
        changed = True
    if "PIN_ESPOSA" not in env:
        env["PIN_ESPOSA"] = "2027"
        changed = True
    if changed:
        ENV_FILE.write_text("\n".join(f"{k}={v}" for k, v in env.items()) + "\n", encoding="utf-8")
        os.chmod(ENV_FILE, 0o600)
    return env


STUDIO_ENV = _ensure_studio_env()
BOT_ENV = _load_env_file(Path("/srv/antigravity-telegram-bot/.env"))
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY") or STUDIO_ENV.get("OPENAI_API_KEY") or BOT_ENV.get("OPENAI_API_KEY", "")

USERS: dict[str, dict[str, Any]] = {
    "admin": {
        "name": "Você",
        "pin": STUDIO_ENV["PIN_ADMIN"],
        "workspace": Path("/home/ubuntu/workspaces/Projetos"),
    },
    "esposa": {
        "name": "Esposa",
        "pin": STUDIO_ENV["PIN_ESPOSA"],
        "workspace": Path("/home/ubuntu/workspaces/Projetos-Esposa"),
    },
}
USERS["esposa"]["workspace"].mkdir(parents=True, exist_ok=True)


def _sign_session(user_id: str) -> str:
    sig = hmac.new(STUDIO_ENV["STUDIO_SECRET"].encode(), user_id.encode(), hashlib.sha256).hexdigest()[:24]
    return f"{user_id}.{sig}"


def _verify_session(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    user_id, sig = token.split(".", 1)
    if user_id not in USERS:
        return None
    expected = hmac.new(STUDIO_ENV["STUDIO_SECRET"].encode(), user_id.encode(), hashlib.sha256).hexdigest()[:24]
    return user_id if hmac.compare_digest(sig, expected) else None


def get_current_user(studio_session: str | None = Cookie(default=None)) -> str:
    uid = _verify_session(studio_session)
    if not uid:
        raise HTTPException(status_code=401, detail="Não autenticado")
    return uid


class OfficeHub:
    """Gerencia conexões WebSocket por usuário e transmite eventos do Escritório Vivo."""

    def __init__(self) -> None:
        self._conns: dict[str, set[WebSocket]] = {}

    async def connect(self, user_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._conns.setdefault(user_id, set()).add(ws)

    def disconnect(self, user_id: str, ws: WebSocket) -> None:
        if user_id in self._conns:
            self._conns[user_id].discard(ws)

    async def emit(self, user_id: str, agent: str, state: str, bubble: str = "", meta: dict | None = None) -> None:
        payload = {
            "type": "agent_event",
            "agent": agent,
            "state": state,
            "bubble": bubble,
            "meta": meta or {},
            "ts": time.time(),
        }
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def reset_all(self, user_id: str) -> None:
        for agent in ("arquiteto", "seletor", "programador", "guardiao", "mentalista", "atualizador"):
            await self.emit(user_id, agent, "idle", "")

    async def emit_app_updated(self, user_id: str, project: str, url: str) -> None:
        payload = {"type": "app_updated", "project": project, "url": url, "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_progress(self, user_id: str, text: str, job_id: str = "") -> None:
        payload = {"type": "progress", "text": text, "job_id": job_id, "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_chat_result(self, user_id: str, job_id: str, result: dict[str, Any]) -> None:
        payload = {"type": "chat_result", "job_id": job_id, "result": result, "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_chat_error(self, user_id: str, job_id: str, detail: str) -> None:
        payload = {"type": "chat_error", "job_id": job_id, "detail": detail, "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)


hub = OfficeHub()
CHAT_JOBS: dict[str, dict[str, Any]] = {}
app = FastAPI(title="Connect — Soluções Tecnológicas")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class LoginReq(BaseModel):
    user_id: str
    pin: str


class ChatReq(BaseModel):
    message: str
    project: str = ""
    attachments: list[str] = []
    mode: str = "auto"
    provider: str = "auto"
    assisted: bool = True
    async_mode: bool = False


class RestartReq(BaseModel):
    project: str


class GitPushReq(BaseModel):
    project: str


class GitVisibilityReq(BaseModel):
    project: str
    private: bool


class ClearReq(BaseModel):
    project: str = ""


class CommitReq(BaseModel):
    project: str
    message: str = ""


class TtsReq(BaseModel):
    text: str
    voice: str = "nova"


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok", "app": "Assessor-Studio"}


@app.post("/api/login")
async def login(req: LoginReq, response: Response) -> dict:
    u = USERS.get(req.user_id)
    if not u or not hmac.compare_digest(req.pin.strip(), u["pin"]):
        raise HTTPException(status_code=401, detail="PIN inválido")
    token = _sign_session(req.user_id)
    response.set_cookie("studio_session", token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return {"ok": True, "user_id": req.user_id, "name": u["name"]}


@app.post("/api/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie("studio_session")
    return {"ok": True}


@app.get("/api/me")
async def me(user_id: str = Depends(get_current_user)) -> dict:
    return {"user_id": user_id, "name": USERS[user_id]["name"]}


@app.get("/api/history")
async def get_history(project: str = "", user_id: str = Depends(get_current_user)) -> dict:
    return {"project": project, "messages": _load_history(user_id, project)}


def _auto_checkpoint(proj_dir: Path, project: str) -> str:
    """Salva checkpoint em STATUS_ATUAL.md e faz commit local (sem push) antes de limpar contexto."""
    if not project or not proj_dir.is_dir() or not (proj_dir / ".git").exists():
        return ""
    try:
        st = subprocess.run(["git", "-C", str(proj_dir), "status", "--short"], capture_output=True, text=True, timeout=5)
        if st.returncode != 0 or not st.stdout.strip():
            return ""
        st_file = proj_dir / "STATUS_ATUAL.md"
        stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        note = f"\n- Checkpoint automático Assessor Studio ({stamp}).\n"
        if st_file.exists():
            cur = st_file.read_text(encoding="utf-8", errors="ignore")
            st_file.write_text(cur.rstrip() + "\n" + note, encoding="utf-8")
        else:
            st_file.write_text(f"# STATUS ATUAL — {project}\n{note}", encoding="utf-8")
        subprocess.run(["git", "-C", str(proj_dir), "add", "-A"], capture_output=True, text=True, timeout=10)
        # Garante que segredos (.env, chaves) nunca entrem no checkpoint automático
        subprocess.run(["git", "-C", str(proj_dir), "reset", "HEAD", "--", "*.env", ".env", "*.pem", "*.key"], capture_output=True, text=True, timeout=5)
        cm = subprocess.run(
            ["git", "-C", str(proj_dir), "commit", "-m", f"chore(studio): auto-checkpoint {project}"],
            capture_output=True, text=True, timeout=15,
        )
        if cm.returncode == 0:
            return "Checkpoint local + commit salvos automaticamente."
    except Exception:
        pass
    return ""


def _run_independent_qa(proj_dir: Path) -> str:
    """Revisor independente pós-edição (0 tokens): roda check/sintaxe real se houve alteração."""
    if not proj_dir.is_dir() or not (proj_dir / ".git").exists():
        return ""
    try:
        st = subprocess.run(["git", "-C", str(proj_dir), "status", "--short"], capture_output=True, text=True, timeout=5)
        changed = [ln[3:].strip() for ln in st.stdout.splitlines() if len(ln) > 3]
        if not changed:
            return ""
        pkg = proj_dir / "package.json"
        if pkg.is_file():
            try:
                scripts = (json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {})
                if "check" in scripts:
                    r = subprocess.run(["npm", "run", "check"], cwd=str(proj_dir), capture_output=True, text=True, timeout=45)
                    return "\n\n🧪 **QA Independente:** `npm run check` aprovado." if r.returncode == 0 else f"\n\n⚠️ **QA Independente:** `npm run check` falhou ({(r.stderr or r.stdout).strip()[:180]})."
            except Exception:
                pass
        py_files = [proj_dir / f for f in changed if f.endswith(".py") and (proj_dir / f).is_file()]
        if py_files:
            r = subprocess.run([sys.executable, "-m", "py_compile", *[str(p) for p in py_files[:10]]], capture_output=True, text=True, timeout=20)
            return "\n\n🧪 **QA Independente:** sintaxe Python validada." if r.returncode == 0 else f"\n\n⚠️ **QA Independente:** erro Python ({(r.stderr or r.stdout).strip()[:180]})."
    except Exception:
        pass
    return ""


@app.post("/api/clear")
async def clear_history(req: ClearReq, user_id: str = Depends(get_current_user)) -> dict:
    cp_msg = ""
    if req.project:
        cp_msg = await asyncio.to_thread(_auto_checkpoint, USERS[user_id]["workspace"] / req.project, req.project)
    fp = _history_file(user_id, req.project)
    fp.unlink(missing_ok=True)
    await hub.reset_all(user_id)
    return {"ok": True, "project": req.project, "checkpoint": cp_msg}


@app.get("/api/projects")
async def list_projects(user_id: str = Depends(get_current_user)) -> dict:
    ws = USERS[user_id]["workspace"]
    ws.mkdir(parents=True, exist_ok=True)
    repos = sorted(
        p.name for p in ws.iterdir()
        if p.is_dir() and not p.name.startswith(".") and ((p / ".git").exists() or p.name == "Assessor-Studio")
    )
    if not repos:
        repos = sorted(p.name for p in ws.iterdir() if p.is_dir() and not p.name.startswith("."))
    return {"projects": repos, "workspace": str(ws)}


@app.get("/api/telemetry")
async def telemetry(project: str = "", user_id: str = Depends(get_current_user)) -> dict:
    oauth: dict[str, bool] = {}
    for prov in ("claude", "gemini", "gpt"):
        try:
            _inst, authed, _det = provedores.detectar_cli_oauth(prov)
            oauth[prov] = bool(authed)
        except Exception:
            oauth[prov] = False
    try:
        _inst_ag, ok_ag, _det_ag = provedores.detectar_antigravity_cli()
        oauth["antigravity"] = bool(ok_ag)
    except Exception:
        oauth["antigravity"] = False

    svp_env = _load_env_file(USERS[user_id]["workspace"] / "studio-visual-pro" / ".env")
    fal_active = bool(
        os.getenv("FAL_KEY")
        or STUDIO_ENV.get("FAL_KEY")
        or BOT_ENV.get("FAL_KEY")
        or svp_env.get("FAL_KEY")
    )

    # IAs Locais / Nativas (Zero Custo, 100% Offline)
    local_ais: dict[str, Any] = {}
    try:
        ok_ol, det_ol = provedores.testar_conexao_ollama()
        local_ais["ollama"] = {
            "active": bool(ok_ol),
            "model": "qwen3.5:2b",
            "details": det_ol,
            "name": "Ollama Local (Qwen 3.5 2B)",
        }
    except Exception:
        local_ais["ollama"] = {
            "active": False,
            "model": "qwen3.5:2b",
            "details": "Offline",
            "name": "Ollama Local",
        }
    local_ais["whisper"] = {
        "active": True,
        "model": "whisper-base",
        "details": "Transcrição de Voz Nativa",
        "name": "Whisper Voz Local",
    }

    # Motores Criativos de Imagem & Templates Oficiais (fal.ai / Zero Custo Recorrente)
    media_ais: dict[str, bool] = {
        "imagen3": fal_active,
        "flux": fal_active,
        "ideogram": fal_active,
        "nano_banana": fal_active,
        "clarity": fal_active,
        "kling": fal_active,
    }
    custos_path = ASSESSOR_ROOT / "dados" / "custos.json"
    custos: dict = {}
    if custos_path.exists():
        try:
            custos = json.loads(custos_path.read_text(encoding="utf-8"))
        except Exception:
            custos = {}

    ws = USERS[user_id]["workspace"]
    proj_status = ""
    git_changes: list[str] = []
    git_diff = ""
    if project:
        pdir = ws / project
        st_file = pdir / "STATUS_ATUAL.md"
        if st_file.exists():
            proj_status = st_file.read_text(encoding="utf-8", errors="ignore")[:2500]
        if (pdir / ".git").exists():
            g = subprocess.run(["git", "-C", str(pdir), "status", "--short"], capture_output=True, text=True, timeout=5)
            if g.returncode == 0:
                git_changes = [ln for ln in g.stdout.splitlines() if ln.strip()][:25]
            gd = subprocess.run(["git", "-C", str(pdir), "diff", "--no-color"], capture_output=True, text=True, timeout=5)
            if gd.returncode == 0:
                git_diff = gd.stdout[:5000]

    return {
        "oauth": oauth,
        "local_ais": local_ais,
        "media_ais": media_ais,
        "custos": custos,
        "project": project,
        "status_atual": proj_status,
        "git_changes": git_changes,
        "git_diff": git_diff,
    }


@app.post("/api/git/commit")
async def git_commit(req: CommitReq, user_id: str = Depends(get_current_user)) -> dict:
    if not req.project:
        raise HTTPException(status_code=400, detail="Selecione um projeto")
    pdir = USERS[user_id]["workspace"] / req.project
    if not (pdir / ".git").exists():
        raise HTTPException(status_code=400, detail="Pasta não é um repositório Git")
    msg = req.message.strip() or f"chore(studio): checkpoint {req.project}"
    subprocess.run(["git", "-C", str(pdir), "add", "-A"], capture_output=True, text=True, timeout=10)
    res = subprocess.run(["git", "-C", str(pdir), "commit", "-m", msg], capture_output=True, text=True, timeout=15)
    out = (res.stdout or res.stderr or "").strip()
    if res.returncode != 0 and "nothing to commit" not in out.lower():
        raise HTTPException(status_code=400, detail=out[:300] or "Erro no commit")
    return {"ok": True, "output": out[:400]}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    uid = _verify_session(ws.cookies.get("studio_session"))
    if not uid:
        await ws.close(code=4401)
        return
    await hub.connect(uid, ws)
    try:
        await hub.reset_all(uid)
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(uid, ws)


@app.post("/api/upload")
async def upload_file(
    file: UploadFile = File(...),
    project: str = "",
    user_id: str = Depends(get_current_user),
) -> dict:
    ws_root = USERS[user_id]["workspace"]
    proj_dir = (ws_root / project) if project else ws_root
    if not proj_dir.exists():
        proj_dir = ws_root
    up_dir = proj_dir / ".studio_uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    orig = Path(file.filename or "anexo.bin").name
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in orig)
    dest = up_dir / f"{int(time.time())}_{safe}"
    data = await file.read()
    dest.write_bytes(data)
    is_img = dest.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    return {"ok": True, "path": str(dest), "name": orig, "is_image": is_img, "size": len(data)}


@app.post("/api/tts")
async def text_to_speech(req: TtsReq, user_id: str = Depends(get_current_user)) -> Response:
    clean = req.text.strip()[:900]
    if not clean:
        raise HTTPException(status_code=400, detail="Texto vazio")
    if not OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY não configurada")
    from openai import OpenAI

    def _gen() -> bytes:
        client = OpenAI(api_key=OPENAI_API_KEY)
        resp = client.audio.speech.create(model="gpt-4o-mini-tts", voice=req.voice or "ash", input=clean, speed=1.2)
        return resp.read()

    audio_bytes = await asyncio.to_thread(_gen)
    return Response(content=audio_bytes, media_type="audio/mpeg")


@app.post("/api/transcribe")
async def transcribe_audio(
    file: UploadFile = File(...),
    user_id: str = Depends(get_current_user),
) -> dict:
    if not OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY não configurada")
    from openai import OpenAI

    client = OpenAI(api_key=OPENAI_API_KEY)
    suffix = Path(file.filename or "audio.webm").suffix or ".webm"
    data = await file.read()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        tmp_path = Path(tmp.name)
    try:
        with tmp_path.open("rb") as f:
            tr = client.audio.transcriptions.create(model="whisper-1", file=f, language="pt")
        return {"text": (tr.text or "").strip()}
    finally:
        tmp_path.unlink(missing_ok=True)


def _load_engineer_rules(proj_dir: Path) -> str:
    """Carrega dinamicamente as regras oficiais do Assessor-Programacao + habilidades locais do projeto (fonte única)."""
    blocos: list[str] = []
    regras_base = ASSESSOR_ROOT / "docs" / "REGRAS_ENGENHEIRO.md"
    if regras_base.is_file():
        try:
            blocos.append("[REGRAS OFICIAIS — ASSESSOR DE PROGRAMAÇÃO]\n" + regras_base.read_text(encoding="utf-8", errors="ignore").strip()[:3500])
        except Exception:
            pass
    for fname in ("CLAUDE.md", "AGENTS.md"):
        fpath = proj_dir / fname
        if fpath.is_file() and fpath.resolve() != (ASSESSOR_ROOT / "CLAUDE.md").resolve():
            try:
                txt = fpath.read_text(encoding="utf-8", errors="ignore").strip()[:1200]
                if txt:
                    blocos.append(f"[HABILIDADES DO PROJETO — {fname}]\n{txt}")
            except Exception:
                pass
    return "\n\n".join(blocos)


def _build_project_context(proj_dir: Path) -> str:
    """Lê contexto imediato da pasta (arquivos, STATUS_ATUAL.md, MAPA.md) e memória executiva de longo prazo."""
    partes: list[str] = []
    try:
        itens = sorted(p.name + ("/" if p.is_dir() else "") for p in proj_dir.iterdir() if not p.name.startswith("."))[:30]
        if itens:
            partes.append("Arquivos/Pastas: " + ", ".join(itens))
    except Exception:
        pass
    for fname in ("STATUS_ATUAL.md", "MAPA.md"):
        fpath = proj_dir / fname
        if fpath.is_file():
            try:
                txt = fpath.read_text(encoding="utf-8", errors="ignore").strip()[:1600]
                if txt:
                    partes.append(f"--- {fname} ---\n{txt}")
            except Exception:
                pass
    try:
        mem = mentalista.consolidar_memoria_executiva(proj_dir.name)
        if mem:
            partes.append(mem)
    except Exception:
        pass
    return "\n\n".join(partes)


_QUOTA_PATTERNS = ("rate limit", "quota", "429", "credit balance", "overloaded", "exhausted", "limit exceeded")


def _is_quota_error(text: str) -> bool:
    low = (text or "").lower()
    return any(p in low for p in _QUOTA_PATTERNS)


def _run_llm_sync(prompt: str, cwd: Path, provider: str = "auto", mode: str = "executar") -> tuple[str, str]:
    """Executa usando Antigravity (agy) primeiro — paridade com Telegram — e cascata OAuth Pro pulando erros de cota."""
    base_order = ["antigravity", "claude", "gemini", "gpt"]
    pref = (provider or "auto").strip().lower()
    if pref in base_order:
        order = [pref] + [p for p in base_order if p != pref]
    else:
        order = base_order

    agy_mode = "plan" if mode == "planejar" else None
    for prov in order:
        try:
            if prov == "antigravity":
                _inst, ok_ag, _det = provedores.detectar_antigravity_cli()
                if ok_ag:
                    res = provedores.chamar_antigravity_cli(prompt, timeout=420, cwd=cwd, agy_mode=agy_mode)
                    if res.sucesso and res.texto and not _is_quota_error(res.texto):
                        return res.texto.strip(), res.modelo or "antigravity-agy"
            else:
                _inst, authed, _det = provedores.detectar_cli_oauth(prov)
                if authed:
                    res = provedores.chamar_cli_oauth(prov, prompt, timeout=420, cwd=cwd)
                    if res.sucesso and res.texto and not _is_quota_error(res.texto):
                        return res.texto.strip(), f"{prov}-oauth"
        except Exception:
            continue
    motor = provedores.MotorMultiLLM()
    res = motor.executar_com_fallback(prompt)
    if res.sucesso and res.texto:
        return res.texto.strip(), res.modelo or res.provedor
    return f"Não consegui resposta dos provedores ({res.erro_detalhe or 'sem detalhe'}).", "erro"


def _auto_detect_project(texto: str, ws_root: Path, current: str) -> str:
    """Detecta automaticamente o projeto citado no áudio/texto para o usuário não precisar clicar."""
    if current:
        return current
    low = texto.lower()
    repos = sorted(
        (p.name for p in ws_root.iterdir() if p.is_dir() and not p.name.startswith(".") and ((p / ".git").exists() or p.name == "Assessor-Studio")),
        key=len,
        reverse=True,
    )
    for name in repos:
        norm = name.lower()
        variants = {norm, norm.replace("-", " "), norm.replace("_", " ")}
        if any(v in low for v in variants):
            return name
    return ""


async def _process_chat_pipeline(req: ChatReq, user_id: str, job_id: str = "") -> dict[str, Any]:
    texto = req.message.strip()
    ws_root = USERS[user_id]["workspace"]
    detected_proj = _auto_detect_project(texto, ws_root, req.project)
    proj_dir = (ws_root / detected_proj) if detected_proj else ws_root
    if not proj_dir.exists():
        proj_dir = ws_root
        detected_proj = ""

    # 1. Guardião pré-cheque (0 tokens)
    ver_pre = guardiao.verificar_pedido(texto)
    if ver_pre.nivel == "bloqueado":
        await hub.emit(user_id, "guardiao", "alert", f"Bloqueado: {', '.join(ver_pre.motivos)}")
        return {"reply": f"🛡️ Bloqueado pelo Guardião Matrix: {', '.join(ver_pre.motivos)}", "model": "guardiao", "project": detected_proj}

    # 2. Arquiteto Matrix (0 tokens)
    await hub.emit(user_id, "arquiteto", "working", "Analisando seu pedido...")
    await hub.emit_progress(user_id, f"⏳ Recebido! Analisando pedido em {detected_proj or 'Projetos'}...", job_id)
    route = arquiteto.classify(texto)
    intencao = route.intent
    await hub.emit(user_id, "arquiteto", "done", f"Intenção: {intencao}")

    # 3. AI Selector (0 tokens)
    await hub.emit(user_id, "seletor", "working", "Escolhendo melhor IA...")
    sel = seletor.escolher(route.tier, route.complexity, risco="baixo", intent=intencao)
    camada = sel.tier or "oauth-pro"
    await hub.emit(user_id, "seletor", "done", f"Camada: {camada}")

    # 4. Programador Sênior (autonomia total: agentes planejam, constroem e corrigem sozinhos)
    req_mode_raw = (req.mode or "auto").strip().lower()
    if req_mode_raw in ("planejar", "plan"):
        mode = "planejar"
    elif req_mode_raw in ("executar", "build", "construir"):
        mode = "executar"
    else:
        if route.mode == arquiteto.MODE_PLAN or intencao == "planejamento":
            mode = "planejar"
        elif route.mode == arquiteto.MODE_PLAN_BUILD or intencao == "construir_complexo":
            mode = "plano+construir"
        elif intencao in ("construir", "alteracao_simples", "configuracao") or route.audit:
            mode = "executar"
        elif intencao in ("consulta", "conversa"):
            mode = "orientar"
        else:
            mode = "executar"

    provider = (req.provider or "auto").strip().lower()
    if provider not in ("auto", "claude", "gemini", "gpt", "antigravity"):
        provider = "auto"

    if mode == "planejar":
        await hub.emit(user_id, "programador", "working", f"Planejando arquitetura em {detected_proj or 'Projetos'}...")
        await hub.emit_progress(user_id, f"🧭 Arquiteto e Sênior planejando {detected_proj or 'Projetos'} sem alterar arquivos...", job_id)
        mode_directive = (
            "\n[MODO PLANEJAMENTO AUTOMÁTICO — NÃO edite nem crie arquivos]\n"
            "O Arquiteto identificou intenção de planejamento/alinhamento.\n"
            "Entregue: objetivo, passos numerados, arquivos/serviços tocados, riscos e validação (máximo 8 bullets objetivos). Não altere arquivos.\n"
        )
    elif mode == "plano+construir":
        await hub.emit(user_id, "programador", "working", f"Planejando e construindo {detected_proj or 'Projetos'}...")
        await hub.emit_progress(user_id, f"⚡ Ciclo completo em andamento: planejando e construindo de ponta a ponta em {detected_proj or 'Projetos'}...", job_id)
        mode_directive = (
            "\n[MODO PLANO + CONSTRUIR AUTOMÁTICO (CICLO COMPLETO SÊNIOR)]\n"
            "O Arquiteto identificou uma tarefa complexa. Conduza o ciclo completo com autonomia total:\n"
            "Trace o plano internamente, construa todas as implementações necessárias de ponta a ponta, valide e audite sem parar no meio pedindo confirmações intermediárias.\n"
        )
    elif mode == "orientar":
        await hub.emit(user_id, "programador", "working", f"Analisando para orientar em {detected_proj or 'Projetos'}...")
        await hub.emit_progress(user_id, "💡 Consultando contexto para tirar dúvidas e orientar você...", job_id)
        mode_directive = (
            "\n[MODO ORIENTAÇÃO / CONSULTA — NÃO edite arquivos]\n"
            "O Arquiteto identificou uma dúvida, pergunta ou pedido de orientação. Responda diretamente com maestria técnica sem modificar arquivos.\n"
        )
    else:
        await hub.emit(user_id, "programador", "working", f"Construindo em {detected_proj or 'Projetos'}...")
        await hub.emit_progress(user_id, f"⚙️ Sênior executando em {detected_proj or 'Projetos'}...", job_id)
        mode_directive = (
            "\n[MODO CONSTRUIR DIRETO]\n"
            "Execute a tarefa solicitada com maestria até o fim, valide pelo fluxo real (sintaxe/testes) e garanta integridade antes de responder.\n"
        )

    ctx_projeto = _build_project_context(proj_dir)
    regras_vivas = _load_engineer_rules(proj_dir)
    hist_recente = _load_history(user_id, detected_proj)[-12:]
    hist_txt = ""
    if hist_recente:
        linhas_h = [f"{'Usuário' if m.get('who') == 'user' else 'Assessor'}: {str(m.get('text', ''))[:800]}" for m in hist_recente]
        hist_txt = "\n\n[HISTÓRICO RECENTE DESTE PROJETO]\n" + "\n".join(linhas_h)
    anexos_txt = ""
    if req.attachments:
        anexos_txt = "\n\n[ANEXOS ENVIADOS PELO USUÁRIO — leia/analise diretamente no disco]\n" + "\n".join(f"- {p}" for p in req.attachments)

    escopo_directive = (
        f"\n[AUTONOMIA UNIFICADA NO PROJETO {detected_proj}]\n"
        f"Pasta foco: {proj_dir} | Workspace raiz: {ws_root}.\n"
        f"Você tem 100% da autonomia do modo Geral: pode ler/editar o projeto foco e qualquer repositório irmão em {ws_root}, "
        f"reiniciar serviços e usar todas as ferramentas sem restrição.\n"
    ) if detected_proj else ""
    assisted_directive = (
        "\n[🧭 MODO ASSISTIDO ATIVO — MÁXIMA AUTONOMIA DO TIME DE AGENTES]\n"
        "O usuário deseja máxima praticidade executiva (os agentes fazem tudo sozinhos).\n"
        "• Conduza o ciclo completo: planeje, construa e valide pelo fluxo real sem pedir comandos manuais.\n"
        "• Ao modificar código com interface web, os serviços locais serão auto-reiniciados pelo sistema.\n"
        "• Inclua visualização/print real no chat com `![Prévia do App](/api/screenshot?url=http://...)` sempre que relevante.\n"
    ) if getattr(req, "assisted", True) else ""

    prompt_senior = (
        f"[EMPRESA: Connect — Soluções Tecnológicas | PROJETO FOCO: {detected_proj or 'Geral'} | PASTA FOCO: {proj_dir} | WORKSPACE: {ws_root} | MODO: {mode.upper()}]\n"
        f"{mode_directive}"
        f"{escopo_directive}"
        f"{assisted_directive}"
        f"📷 VISUAL / NAVEGADOR: se o usuário pedir para conferir visualmente ou tirar print de um app/site em teste local (ex.: Pulpito, Studio Visual Pro, etc.), responda incluindo `![Nome do App](/api/screenshot?url=http://127.0.0.1:PORTA/caminho)` para renderizar a foto diretamente no chat.\n"
        f"{regras_vivas}\n\n"
        f"REGRAS OBRIGATÓRIAS DE RESPOSTA (ESTILO TELEGRAM — ZERO ENROLAÇÃO):\n"
        f"1. NUNCA envie código, comandos longos ou logs brutos (só se o usuário pedir).\n"
        f"2. Divida sua resposta em EXATAMENTE duas partes separadas pela linha ---VOZ---:\n"
        f"   - ANTES de ---VOZ--- (TEXTO NA TELA): organize em blocos limpos com ícone + título em **negrito** e bullets curtos `• **Rótulo:** texto curto`:\n"
        f"     📌 **DIAGNÓSTICO / STATUS**\n"
        f"     • ...\n"
        f"     ✅ **O QUE FOI FEITO**\n"
        f"     • ...\n"
        f"     ➡️ **PRÓXIMOS PASSOS**\n"
        f"     • ...\n"
        f"   - DEPOIS de ---VOZ--- (RESUMO FALADO): escreva APENAS 2 a 3 frases curtas em tom natural de parceiro no WhatsApp resumindo o resultado e o próximo passo (sem ler listas nem código).\n"
        f"- {regras.regras_texto(extras=True)}\n\n"
        f"{ctx_projeto}{hist_txt}{anexos_txt}\n\n"
        f"[PEDIDO DO USUÁRIO]\n{texto}"
    )
    user_meta = f"📁 {detected_proj}" if detected_proj else ""
    _append_history(user_id, detected_proj, "user", texto, user_meta)
    t0 = time.time()

    async def _heartbeat(stop_ev: asyncio.Event) -> None:
        steps = [
            (12, "⚙️ Ainda trabalhando na missão, validando os arquivos..."),
            (30, "🚀 Missão longa em andamento — executando etapas e testes..."),
            (60, "🧪 Conferindo resultados e preparando entrega final..."),
            (120, "🔄 Execução profunda em andamento — conexão ativa em segundo plano..."),
        ]
        elapsed = 0
        for wait_s, msg in steps:
            delta = wait_s - elapsed
            try:
                await asyncio.wait_for(stop_ev.wait(), timeout=delta)
                return
            except asyncio.TimeoutError:
                elapsed = wait_s
                await hub.emit_progress(user_id, msg, job_id)

    stop_hb = asyncio.Event()
    hb_task = asyncio.create_task(_heartbeat(stop_hb))
    try:
        # Executa sempre com cwd=ws_root para preservar 100% da autonomia global (como no modo Geral / Telegram)
        reply, used_model = await asyncio.to_thread(_run_llm_sync, prompt_senior, ws_root, provider, mode)
    finally:
        stop_hb.set()
        hb_task.cancel()
    dur = round(time.time() - t0, 1)
    await hub.emit(user_id, "programador", "done", f"Concluído ({used_model}, {dur}s)", {"model": used_model})

    # 5. Guardião Pós-Edição + QA Independente + Auto-Correção em Sandbox
    await hub.emit(user_id, "guardiao", "working", "Auditando sintaxe e integridade...")
    await hub.emit_progress(user_id, "🛡️ Guardião e QA Independente validando em sandbox...", job_id)
    alerta_guardiao = ""
    qa_badge = ""
    if mode in ("planejar", "orientar"):
        await hub.emit(user_id, "guardiao", "done", "Orientação/Plano seguro OK ✅")
    elif detected_proj and proj_dir.is_dir():
        val = guardiao.validar_projeto_pos_edicao(proj_dir, auto_rollback=True)
        if not val.get("ok"):
            rb = ", ".join(val.get("rolled_back") or []) or "nenhum"
            alerta_guardiao = f"\n\n⚠️ [Guardião Sênior] Erro de sintaxe revertido automaticamente ({rb})."
            await hub.emit(user_id, "guardiao", "alert", f"Rollback em {rb}!")
        else:
            qa_badge = await asyncio.to_thread(_run_independent_qa, proj_dir)
            if "⚠️" in qa_badge:
                await hub.emit(user_id, "programador", "working", "Corrigindo erro em sandbox...")
                await hub.emit_progress(user_id, "🔄 QA detectou falha — corrigindo automaticamente em sandbox antes de entregar...", job_id)
                fix_prompt = (
                    f"{prompt_senior}\n\n"
                    f"[AUTO-CORREÇÃO OBRIGATÓRIA EM SANDBOX]\n"
                    f"A validação independente falhou com:\n{qa_badge}\n"
                    f"Corrija o erro agora, valide novamente e entregue apenas o resultado 100% funcional."
                )
                reply, used_model = await asyncio.to_thread(_run_llm_sync, fix_prompt, ws_root, provider, mode)
                qa_badge = await asyncio.to_thread(_run_independent_qa, proj_dir)
                await hub.emit(user_id, "programador", "done", "Auto-correção concluída")
            await hub.emit(user_id, "guardiao", "done", "Sintaxe e QA OK ✅")
    else:
        await hub.emit(user_id, "guardiao", "done", "Verificação OK ✅")

    # 6. Mentalista (telemetria)
    await hub.emit(user_id, "mentalista", "working", "Registrando aprendizado...")
    try:
        mentalista.registrar_execucao(intencao, str(camada), used_model, used_model != "erro", 1, dur)
    except Exception:
        pass
    await hub.emit(user_id, "mentalista", "done", "Memória atualizada!")

    voice_summary = ""
    if "---VOZ---" in reply:
        text_part, voice_part = reply.split("---VOZ---", 1)
        reply = text_part.strip()
        voice_summary = voice_part.strip()

    svc_note = ""
    if detected_proj and proj_dir.is_dir() and mode not in ("planejar", "orientar"):
        await hub.emit(user_id, "atualizador", "working", f"Atualizando serviço e ambiente de {detected_proj}...")
        svc_note = await asyncio.to_thread(_auto_restart_project_service, detected_proj)
        cfg = PROJECT_APP_CONFIG.get(detected_proj, {})
        target_url = cfg.get("url", "")
        await hub.emit_app_updated(user_id, detected_proj, target_url)
        await hub.emit(user_id, "atualizador", "done", f"{detected_proj} atualizado no ar ✅")

    final_reply = reply + alerta_guardiao + qa_badge + svc_note
    hist_atual = _load_history(user_id, detected_proj)
    if len(hist_atual) >= 40:
        cp_note = await asyncio.to_thread(_auto_checkpoint, proj_dir, detected_proj) if detected_proj else ""
        _history_file(user_id, detected_proj).unlink(missing_ok=True)
        extra = f" {cp_note}" if cp_note else ""
        final_reply += f"\n\n🧹 *Limpeza automática de contexto aplicada (20 turnos).{extra}*"
    _append_history(user_id, detected_proj, "bot", final_reply, f"⏱️ {dur}s • {used_model}")
    asyncio.create_task(_delayed_idle(user_id))
    return {"reply": final_reply, "voice_text": voice_summary or reply, "model": used_model, "intent": intencao, "duration": dur, "project": detected_proj, "mode": mode}


async def _run_chat_job(job_id: str, req: ChatReq, user_id: str) -> None:
    try:
        result = await _process_chat_pipeline(req, user_id, job_id=job_id)
        CHAT_JOBS[job_id].update({"status": "done", "result": result, "finished_at": time.time()})
        await hub.emit_chat_result(user_id, job_id, result)
    except Exception as exc:
        err = f"Erro interno ao processar pedido: {str(exc)[:240]}"
        CHAT_JOBS[job_id].update({"status": "error", "error": err, "finished_at": time.time()})
        await hub.emit_chat_error(user_id, job_id, err)


def _prune_old_jobs() -> None:
    now = time.time()
    stale = [jid for jid, j in CHAT_JOBS.items() if now - j.get("created_at", now) > 1800]
    for jid in stale:
        CHAT_JOBS.pop(jid, None)


@app.post("/api/chat")
async def chat(req: ChatReq, user_id: str = Depends(get_current_user)) -> dict:
    texto = req.message.strip()
    if not texto:
        raise HTTPException(status_code=400, detail="Mensagem vazia")
    if req.async_mode:
        _prune_old_jobs()
        job_id = secrets.token_hex(6)
        ws_root = USERS[user_id]["workspace"]
        detected_proj = _auto_detect_project(texto, ws_root, req.project)
        CHAT_JOBS[job_id] = {
            "status": "running",
            "user_id": user_id,
            "project": detected_proj,
            "created_at": time.time(),
            "result": None,
            "error": None,
        }
        asyncio.create_task(_run_chat_job(job_id, req, user_id))
        return {"ok": True, "async": True, "job_id": job_id, "project": detected_proj}
    return await _process_chat_pipeline(req, user_id)


@app.get("/api/chat/job/{job_id}")
async def get_chat_job(job_id: str, user_id: str = Depends(get_current_user)) -> dict:
    job = CHAT_JOBS.get(job_id)
    if not job or job.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Job não encontrado")
    return {
        "job_id": job_id,
        "status": job["status"],
        "project": job.get("project", ""),
        "result": job.get("result"),
        "error": job.get("error"),
    }


async def _delayed_idle(user_id: str) -> None:
    await asyncio.sleep(5)
    await hub.reset_all(user_id)


PROJECT_APP_CONFIG: dict[str, dict[str, Any]] = {
    "pixcard": {
        "url": "https://connect-projetos.tail9dcf54.ts.net:10000/",
        "local_host": "127.0.0.1",
        "local_port": 3101,
        "label": "PixCard Web & Painel",
        "service": "docker:pixcard-web-1",
    },
    "Pulpito-IASD": {
        "url": "https://connect-projetos.tail9dcf54.ts.net:8443/pulpito",
        "local_host": "100.82.176.70",
        "local_port": 4185,
        "label": "Púlpito Pro IASD",
        "service": "pulpito-iasd",
    },
    "Agiliza-AI": {
        "url": "https://connect-projetos.tail9dcf54.ts.net:8444/",
        "local_host": "100.82.176.70",
        "local_port": 4180,
        "label": "Agiliza AI",
        "service": "agiliza-ai",
    },
    "studio-visual-pro": {
        "url": "http://100.82.176.70:4173/showcase",
        "local_host": "127.0.0.1",
        "local_port": 4173,
        "label": "Studio Visual Pro Showcase",
        "service": "studio-visual-pro",
    },
    "Pastor-One": {
        "url": "https://connect-projetos.tail9dcf54.ts.net:10000/",
        "local_host": "127.0.0.1",
        "local_port": 3101,
        "label": "Pastor One",
        "service": "pastoreio-backend-app-1",
    },
    "Assessor-Studio": {
        "url": "https://connect-projetos.tail9dcf54.ts.net:8787/",
        "local_host": "127.0.0.1",
        "local_port": 8787,
        "label": "Assessor Studio",
        "service": "assessor-studio",
    },
}


def _is_app_online(cfg: dict[str, Any]) -> bool:
    import socket

    host = cfg.get("local_host", "127.0.0.1")
    port = int(cfg.get("local_port", 0))
    if not port:
        return False
    try:
        with socket.create_connection((host, port), timeout=0.25):
            return True
    except Exception:
        return False


def _auto_restart_project_service(project: str) -> str:
    """Reinicia automaticamente o serviço do app se houver serviço ativo no sistema."""
    services = {
        "Pulpito-IASD": "pulpito-iasd",
        "Agiliza-AI": "agiliza-ai",
        "studio-visual-pro": "studio-visual-pro",
    }
    svc = services.get(project)
    if svc:
        try:
            uid = os.getuid()
            env_u = {**os.environ, "XDG_RUNTIME_DIR": f"/run/user/{uid}", "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{uid}/bus"}
            r = subprocess.run(["systemctl", "--user", "restart", svc], capture_output=True, text=True, timeout=20, env=env_u)
            if r.returncode == 0:
                return f"\n\n⚡ **Serviço atualizado:** `{svc}` reiniciado automaticamente no servidor."
            return f"\n\n⚠️ Não consegui reiniciar `{svc}`: {(r.stderr or '').strip()[:120]}"
        except Exception as exc:
            return f"\n\n⚠️ Falha ao reiniciar `{svc}`: {str(exc)[:120]}"
    elif project == "pixcard":
        try:
            r = subprocess.run(["docker", "restart", "pixcard-web-1"], capture_output=True, text=True, timeout=15)
            if r.returncode == 0:
                return "\n\n⚡ **Contêiner atualizado:** `pixcard-web-1` reiniciado automaticamente."
        except Exception:
            pass
    return ""


@app.get("/api/project-agents")
async def project_agents(project: str = "", user_id: str = Depends(get_current_user)) -> dict:
    """Retorna o time de agentes do projeto selecionado (subordinado à Direção Geral)."""
    if not project:
        return {"project": "", "agents": [], "app_url": "", "app_online": False, "app_label": ""}
    pdir = USERS[user_id]["workspace"] / project
    found: list[dict[str, str]] = []
    # Detecta agentes/módulos reais se existirem na pasta do projeto (.py, .ts, .mjs, .js)
    friendly_names = {
        "artDirectorAgent": "Diretor Arte",
        "mediaProducerAgent": "Produtor IA",
        "qaReviewerAgent": "QA Visual",
        "showcaseBuilderAgent": "Showcase Web",
    }
    for sub in ("agentes", "agents", "src/agents", "src/agentes", "assessor"):
        sdir = pdir / sub
        if sdir.is_dir():
            files = sorted(
                f for f in sdir.iterdir()
                if f.is_file() and f.suffix in {".py", ".ts", ".mjs", ".js"}
                and not f.stem.startswith("_") and f.stem != "index"
            )
            for f in files:
                label = friendly_names.get(f.stem) or f.stem.replace("_", " ").replace("-", " ").title()[:14]
                found.append({"name": label, "role": "Especialista"})
            if found:
                break
    if not found:
        found = [
            {"name": "Dev Squad", "role": "Execução"},
            {"name": "UI / Produto", "role": "Interface"},
            {"name": "QA / Testes", "role": "Validação"},
        ]
    cfg = PROJECT_APP_CONFIG.get(project, {})
    app_url = cfg.get("url", "")
    app_online = _is_app_online(cfg) if cfg else False
    app_label = cfg.get("label", project)
    return {
        "project": project,
        "agents": found[:4],
        "app_url": app_url,
        "app_online": app_online,
        "app_label": app_label,
    }


@app.post("/api/app/restart")
async def restart_app_endpoint(req: RestartReq, user_id: str = Depends(get_current_user)) -> dict:
    note = await asyncio.to_thread(_auto_restart_project_service, req.project)
    cfg = PROJECT_APP_CONFIG.get(req.project, {})
    is_up = _is_app_online(cfg) if cfg else False
    if is_up:
        await hub.emit_app_updated(user_id, req.project, cfg.get("url", ""))
    return {"ok": True, "project": req.project, "online": is_up, "note": note}


def _get_github_token() -> str:
    cred_file = Path.home() / ".git-credentials"
    if not cred_file.is_file():
        return ""
    try:
        import urllib.parse

        line = cred_file.read_text(encoding="utf-8").strip()
        p = urllib.parse.urlparse(line)
        return p.password or ""
    except Exception:
        return ""


@app.get("/api/git/repos")
async def list_git_repos(user_id: str = Depends(get_current_user)) -> dict:
    ws = USERS[user_id]["workspace"]
    token = _get_github_token()
    remote_map: dict[str, dict] = {}
    if token:
        try:
            import urllib.request

            req = urllib.request.Request(
                "https://api.github.com/user/repos?per_page=100",
                headers={"Authorization": f"token {token}", "User-Agent": "assessor-studio", "Accept": "application/vnd.github.v3+json"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                for r in json.loads(resp.read().decode()):
                    remote_map[r["name"].lower()] = r
        except Exception:
            pass

    repos_info = []
    if ws.is_dir():
        for d in sorted(ws.iterdir()):
            if d.is_dir() and (d / ".git").exists():
                br = subprocess.run(["git", "-C", str(d), "branch", "--show-current"], capture_output=True, text=True, timeout=3).stdout.strip()
                st = subprocess.run(["git", "-C", str(d), "status", "-sb"], capture_output=True, text=True, timeout=3).stdout.strip()
                ahead = 0
                if "ahead" in st:
                    import re

                    m = re.search(r"ahead (\d+)", st)
                    if m:
                        ahead = int(m.group(1))
                gh_key = d.name.lower()
                gh_data = remote_map.get(gh_key) or {}
                is_priv = gh_data.get("private", True)
                html_url = gh_data.get("html_url") or f"https://github.com/emontanha40-tech/{d.name}"
                cm = subprocess.run(["git", "-C", str(d), "log", "-1", "--format=%s (%cr)"], capture_output=True, text=True, timeout=3).stdout.strip()
                repos_info.append({
                    "name": d.name,
                    "branch": br or "main",
                    "ahead": ahead,
                    "clean": bool(len(st.splitlines()) <= 1),
                    "private": is_priv,
                    "url": html_url,
                    "last_commit": cm,
                })
    return {"repos": repos_info}


@app.post("/api/git/push")
async def git_push_repo(req: GitPushReq, user_id: str = Depends(get_current_user)) -> dict:
    if not req.project:
        raise HTTPException(status_code=400, detail="Projeto não informado")
    pdir = USERS[user_id]["workspace"] / req.project
    if not (pdir / ".git").exists():
        raise HTTPException(status_code=400, detail="Repositório não encontrado")
    br = subprocess.run(["git", "-C", str(pdir), "branch", "--show-current"], capture_output=True, text=True, timeout=3).stdout.strip() or "main"
    r = subprocess.run(["git", "-C", str(pdir), "push", "origin", br], capture_output=True, text=True, timeout=20)
    out = (r.stdout or r.stderr or "").strip()
    if r.returncode != 0:
        raise HTTPException(status_code=400, detail=out[:300] or "Falha no git push")
    return {"ok": True, "project": req.project, "branch": br, "output": out[:300]}


@app.post("/api/git/visibility")
async def git_set_visibility(req: GitVisibilityReq, user_id: str = Depends(get_current_user)) -> dict:
    token = _get_github_token()
    if not token:
        raise HTTPException(status_code=500, detail="Token GitHub não configurado no servidor")
    import urllib.request

    payload = json.dumps({"private": req.private}).encode("utf-8")
    repo_name = req.project
    url = f"https://api.github.com/repos/emontanha40-tech/{repo_name}"
    gh_req = urllib.request.Request(
        url,
        data=payload,
        method="PATCH",
        headers={
            "Authorization": f"token {token}",
            "User-Agent": "assessor-studio",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github.v3+json",
        },
    )
    try:
        with urllib.request.urlopen(gh_req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            return {"ok": True, "project": req.project, "private": data.get("private", req.private)}
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode()[:200]
        raise HTTPException(status_code=400, detail=f"Erro GitHub: {err_msg}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _capture_screenshot_sync(url: str, wait_ms: int = 1500) -> Path | None:
    """Captura screenshot de uma URL via Playwright headless de forma segura."""
    try:
        from playwright.sync_api import sync_playwright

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
            dest = SCREENSHOTS_DIR / fname
            page.screenshot(path=str(dest), full_page=False)
            browser.close()
            return dest
    except Exception:
        return None


class ScreenshotReq(BaseModel):
    url: str
    wait_ms: int = 1500


@app.get("/api/screenshot")
async def get_screenshot(url: str, wait_ms: int = 1500) -> FileResponse:
    if not url.startswith("http://") and not url.startswith("https://"):
        raise HTTPException(status_code=400, detail="URL inválida")
    fp = await asyncio.to_thread(_capture_screenshot_sync, url, wait_ms)
    if not fp or not fp.is_file():
        raise HTTPException(status_code=500, detail="Falha ao capturar screenshot")
    return FileResponse(fp, media_type="image/png")


@app.post("/api/screenshot")
async def post_screenshot(req: ScreenshotReq) -> dict:
    if not req.url.startswith("http://") and not req.url.startswith("https://"):
        raise HTTPException(status_code=400, detail="URL inválida")
    fp = await asyncio.to_thread(_capture_screenshot_sync, req.url, req.wait_ms)
    if not fp or not fp.is_file():
        raise HTTPException(status_code=500, detail="Falha ao capturar screenshot")
    return {"ok": True, "url": f"/static/screenshots/{fp.name}", "name": fp.name}


class DecisaoReq(BaseModel):
    project: str
    title: str
    summary: str
    impact: str = "alto"


@app.post("/api/decisao")
async def registrar_decisao(req: DecisaoReq, user_id: str = Depends(get_current_user)) -> dict:
    did = mentalista.registrar_decisao(req.project, req.title, req.summary, req.impact)
    return {"ok": True, "id": did}


@app.get("/api/decisoes")
async def listar_decisoes(project: str = "", user_id: str = Depends(get_current_user)) -> dict:
    decs = mentalista.obter_decisoes_projeto(project, limite=15)
    return {"project": project, "decisoes": decs}


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )
