"""Assessor-Studio: Backend FastAPI + WebSocket do Escritório Vivo dos Agentes."""

from __future__ import annotations

from app.config import ASSESSOR_ROOT, PROJECTS_ROOT, PROJECTS_ROOT_ESPOSA
from app import approvals, cli_session, evolution, fatias, guided, permissions, security
from app.routes_approvals import create_approvals_router
from app.routes_evolution import create_evolution_router
from app.texto_limpo import sem_emoji
from app.logging_setup import get_logger
_log = get_logger(__name__)

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import Cookie, Depends, FastAPI, File, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

if str(ASSESSOR_ROOT) not in sys.path:
    sys.path.insert(0, str(ASSESSOR_ROOT))

from assessor import arquiteto, guardiao, mcp_hub, mcp_server, mentalista, provedores, regras, sandbox, seletor  # noqa: E402

from app.routes_mcp import create_mcp_router  # noqa: E402  (precisa do caminho do `assessor` já configurado)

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
    except Exception as _exc:
        _log.warning("Falha tratada em _load_history: %r", _exc)
        _log.debug("Detalhe da falha em _load_history", exc_info=True)
        return []


def _append_history(user_id: str, project: str, who: str, text: str, meta: str = "") -> None:
    msgs = _load_history(user_id, project)
    msgs.append({"who": who, "text": text, "meta": meta, "ts": time.time()})
    msgs = msgs[-60:]
    _history_file(user_id, project).write_text(json.dumps(msgs, ensure_ascii=False, indent=2), encoding="utf-8")


def _build_mission_briefing(texto: str, project: str) -> str:
    proj_label = (project or "Geral").strip()
    raw = re.sub(r"\s+", " ", (texto or "").strip())
    raw = re.sub(r"^\[[^\]]+\]\s*", "", raw)
    raw = re.sub(r"^Autorizado\s*\([^)]*\)\s*:\s*", "", raw, flags=re.IGNORECASE)
    summary = raw[:190].rstrip(" ,;:") + ("..." if len(raw) > 190 else "")
    if not summary:
        summary = "Executar a melhoria solicitada com segurança no projeto."
    return (
        f"🎯 **MISSÃO EM EXECUÇÃO — {proj_label}**\n"
        f"{summary}\n\n"
        f"👥 **TIME ACIONADO**\n"
        f"• **Arquiteto:** organiza a tarefa em blocos seguros e define o plano.\n"
        f"• **Engenheiro Sênior:** executa as alterações no código e valida cada etapa.\n"
        f"• **Guardião / QA:** testa e confirma que tudo subiu sem erro.\n"
        f"• **Assessor:** consolida e entrega o resumo final pronto para uso.\n\n"
        f"📦 **ENTREGA PREVISTA**\n"
        f"Alteração aplicada, testada e validada no projeto **{proj_label}**, com resumo claro do que mudou ao atingir 100%."
    )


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
    for chave, rotulo in (("PIN_ADMIN", "admin"), ("PIN_ESPOSA", "esposa")):
        if chave not in env:
            env[chave] = security.generate_pin()
            changed = True
            _log.warning("PIN do usuário '%s' não estava definido: foi gerado um PIN aleatório e salvo em .env (veja o arquivo).", rotulo)
    if changed:
        ENV_FILE.write_text("\n".join(f"{k}={v}" for k, v in env.items()) + "\n", encoding="utf-8")
        os.chmod(ENV_FILE, 0o600)
    return env


STUDIO_ENV = _ensure_studio_env()
for _chave in ("PIN_ADMIN", "PIN_ESPOSA"):
    if security.is_weak_pin(STUDIO_ENV[_chave]):
        _log.warning("%s é fraco (menos de 6 dígitos ou muito comum). Troque no arquivo .env por um PIN de 6+ dígitos.", _chave)
        if os.getenv("STUDIO_REQUIRE_STRONG_PIN") == "1":
            raise SystemExit(f"{_chave} fraco e STUDIO_REQUIRE_STRONG_PIN=1: defina um PIN forte no .env.")
BOT_ENV = _load_env_file(Path("/srv/antigravity-telegram-bot/.env"))
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY") or STUDIO_ENV.get("OPENAI_API_KEY") or BOT_ENV.get("OPENAI_API_KEY", "")

USERS: dict[str, dict[str, Any]] = {
    "admin": {
        "name": "Você",
        "pin": STUDIO_ENV["PIN_ADMIN"],
        "workspace": PROJECTS_ROOT,
    },
    "esposa": {
        "name": "Esposa",
        "pin": STUDIO_ENV["PIN_ESPOSA"],
        "workspace": PROJECTS_ROOT_ESPOSA,
    },
}
USERS["esposa"]["workspace"].mkdir(parents=True, exist_ok=True)


def _sign_session(user_id: str) -> str:
    return security.sign_session(STUDIO_ENV["STUDIO_SECRET"], user_id)


def _verify_session(token: str | None) -> str | None:
    return security.verify_session(STUDIO_ENV["STUDIO_SECRET"], token, set(USERS))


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
            "bubble": sem_emoji(bubble),
            "meta": meta or {},
            "ts": time.time(),
        }
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception as _exc:
                _log.warning("Falha tratada em emit: %r", _exc)
                _log.debug("Detalhe da falha em emit", exc_info=True)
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
            except Exception as _exc:
                _log.warning("Falha tratada em emit_app_updated: %r", _exc)
                _log.debug("Detalhe da falha em emit_app_updated", exc_info=True)
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_progress(self, user_id: str, text: str, job_id: str = "") -> None:
        payload = {"type": "progress", "text": sem_emoji(text), "job_id": job_id, "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception as _exc:
                _log.warning("Falha tratada em emit_progress: %r", _exc)
                _log.debug("Detalhe da falha em emit_progress", exc_info=True)
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_text(self, user_id: str, job_id: str, text: str) -> None:
        """Texto que o Claude está escrevendo agora (resposta ao vivo). Sem os marcadores internos e sem emojis."""
        limpo = text or ""
        for marca in ("---VOZ---", "---OPCOES---"):
            limpo = limpo.split(marca)[0]
        payload = {"type": "partial_text", "job_id": job_id, "text": sem_emoji(limpo).rstrip(), "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception as _exc:
                _log.warning("Falha tratada em emit_text: %r", _exc)
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_step(self, user_id: str, job_id: str, agent: str, summary: str, status: str = "working") -> None:
        agent, summary = sem_emoji(agent), sem_emoji(summary)
        payload = {
            "type": "pipeline_step",
            "job_id": job_id,
            "agent": agent,
            "summary": summary,
            "status": status,
            "ts": time.time(),
        }
        # Persiste o histórico de blocos/etapas no job ativo para sobreviver à troca de app no iPhone
        if job_id and job_id in CHAT_JOBS:
            steps = CHAT_JOBS[job_id].setdefault("steps", [])
            updated = False
            for s in steps:
                if s.get("agent") == agent:
                    s["summary"] = summary
                    s["status"] = status
                    updated = True
                    break
            if not updated:
                steps.append({"agent": agent, "summary": summary, "status": status})
            CHAT_JOBS[job_id]["step_label"] = f"{agent}: {summary}"
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception as _exc:
                _log.warning("Falha tratada em emit_step: %r", _exc)
                _log.debug("Detalhe da falha em emit_step", exc_info=True)
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_chat_result(self, user_id: str, job_id: str, result: dict[str, Any]) -> None:
        payload = {"type": "chat_result", "job_id": job_id, "result": result, "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception as _exc:
                _log.warning("Falha tratada em emit_chat_result: %r", _exc)
                _log.debug("Detalhe da falha em emit_chat_result", exc_info=True)
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_chat_error(self, user_id: str, job_id: str, detail: str) -> None:
        payload = {"type": "chat_error", "job_id": job_id, "detail": detail, "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception as _exc:
                _log.warning("Falha tratada em emit_chat_error: %r", _exc)
                _log.debug("Detalhe da falha em emit_chat_error", exc_info=True)
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def emit_context_action(self, user_id: str, project: str, action: str, meta: dict | None = None) -> None:
        payload = {"type": "context_action", "project": project, "action": action, "meta": meta or {}, "ts": time.time()}
        dead: list[WebSocket] = []
        for ws in list(self._conns.get(user_id, set())):
            try:
                await ws.send_json(payload)
            except Exception as _exc:
                _log.warning("Falha tratada em emit_context_action: %r", _exc)
                _log.debug("Detalhe da falha em emit_context_action", exc_info=True)
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)


hub = OfficeHub()
CHAT_JOBS: dict[str, dict[str, Any]] = {}
app = FastAPI(title="CEO")


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Registra qualquer erro não tratado (antes ele sumia sem deixar rastro)."""
    _log.error("Erro não tratado em %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Erro interno. Já foi registrado no log."})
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
    voice_live: bool = False
    use_worktree: bool | None = None
    approval_id: str = ""   # aprovação do pastor (uso único); o servidor confere, o cliente nunca envia a permissão


class RestartReq(BaseModel):
    project: str


class GitPushReq(BaseModel):
    project: str


class GitVisibilityReq(BaseModel):
    project: str
    private: bool


class ClearReq(BaseModel):
    project: str = ""


class CompactReq(BaseModel):
    project: str = ""


class CommitReq(BaseModel):
    project: str
    message: str = ""


class TtsReq(BaseModel):
    text: str
    voice: str = "ash"


class ProfAskReq(BaseModel):
    question: str


@app.post("/api/prof/ask")
async def prof_ask(req: ProfAskReq, user_id: str = Depends(get_current_user)) -> dict:
    q = (req.question or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="Pergunta vazia")
    # Garante tabela de memória oculta do Professor no SQLite
    past_ctx = ""
    total_mem = 0
    try:
        with _jobs_db_conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS prof_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            rows = conn.execute(
                "SELECT question, answer FROM prof_memory WHERE user_id = ? ORDER BY id DESC LIMIT 8",
                (user_id,),
            ).fetchall()
            total_mem = int(conn.execute("SELECT COUNT(*) FROM prof_memory WHERE user_id = ?", (user_id,)).fetchone()[0] or 0)
            if rows:
                past_ctx = "\n".join(f"- Aluno perguntou: {r['question'][:140]} | Explicado: {r['answer'][:160]}" for r in reversed(rows))
    except Exception:
        _log.warning("Falha ignorada em prof_ask", exc_info=True)

    sys_prompt = (
        "Você é o Prof. de Programação da Connect — mentor particular em português do Brasil que leva o aluno do básico ao nível Sênior. "
        "Explique em no máximo 3 frases curtas, claras e naturais (estilo conversa de WhatsApp), com 1 analogia simples da vida real. "
        "Sem código complexo. Use a memória oculta abaixo apenas para saber o que o aluno já domina e evoluir o nível sem repetir o básico."
    )
    if past_ctx:
        sys_prompt += f"\n\n[MEMÓRIA OCULTA DO ALUNO — {total_mem} dúvidas já registradas]\n{past_ctx}"

    if OPENAI_API_KEY:
        try:
            from openai import OpenAI

            def _ask() -> str:
                client = OpenAI(api_key=OPENAI_API_KEY)
                c = client.chat.completions.create(
                    model="gpt-4o-mini",
                    max_tokens=190,
                    temperature=0.4,
                    messages=[
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": q},
                    ],
                )
                return (c.choices[0].message.content or "").strip()

            ans = await asyncio.to_thread(_ask)
            if ans:
                try:
                    with _jobs_db_conn() as conn:
                        conn.execute(
                            "INSERT INTO prof_memory (user_id, question, answer, created_at) VALUES (?,?,?,?)",
                            (user_id, q[:800], ans[:1500], time.time()),
                        )
                        total_mem += 1
                except Exception:
                    _log.warning("Falha ignorada em _ask", exc_info=True)
                return {"ok": True, "answer": ans, "total_learned": total_mem}
        except Exception as exc:
            _log.warning("Falha tratada em _ask: %r", exc)
            _log.debug("Detalhe da falha em _ask", exc_info=True)
            raise HTTPException(status_code=503, detail=f"Professor temporariamente indisponível: {str(exc)[:120]}") from exc
    raise HTTPException(status_code=503, detail="Motor de resposta rápida não configurado")


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok", "app": "Assessor-Studio", "jobs_db": JOBS_DB_PATH.exists(), "ts": int(time.time())}


LOGIN_LIMITER = security.LoginLimiter()
# Limite "global" por usuário (qualquer IP): protege contra quem troca de IP para continuar tentando.
LOGIN_USER_LIMITER = security.LoginLimiter(max_failures=20, window=15 * 60, lock=5 * 60)


def _client_ip(request: Request) -> str:
    """IP real do cliente; `X-Forwarded-For` só vale vindo de proxy de confiança (STUDIO_TRUSTED_PROXIES)."""
    peer = request.client.host if request.client else None
    return security.client_ip(peer, request.headers.get("x-forwarded-for"))


@app.post("/api/login")
async def login(req: LoginReq, request: Request, response: Response) -> dict:
    key = f"{_client_ip(request)}|{req.user_id}"
    user_key = f"*|{req.user_id}"
    wait = max(LOGIN_LIMITER.retry_after(key), LOGIN_USER_LIMITER.retry_after(user_key))
    if wait:
        _log.warning("Login bloqueado por excesso de tentativas (usuário=%s, ip=%s).", req.user_id, _client_ip(request))
        raise HTTPException(status_code=429, detail=f"Muitas tentativas. Tente novamente em {wait}s.", headers={"Retry-After": str(wait)})
    u = USERS.get(req.user_id)
    if not u or not hmac.compare_digest(req.pin.strip(), u["pin"]):
        bloqueou = LOGIN_LIMITER.register_failure(key)
        bloqueou = LOGIN_USER_LIMITER.register_failure(user_key) or bloqueou
        _log.warning("PIN inválido (usuário=%s, ip=%s)%s.", req.user_id, _client_ip(request), " — bloqueio ativado" if bloqueou else "")
        raise HTTPException(status_code=401, detail="PIN inválido")
    LOGIN_LIMITER.register_success(key)
    LOGIN_USER_LIMITER.register_success(user_key)
    token = _sign_session(req.user_id)
    peer = request.client.host if request.client else None
    https = security.forwarded_proto(peer, request.headers.get("x-forwarded-proto"), request.url.scheme) == "https"
    response.set_cookie("studio_session", token, httponly=True, samesite="lax", secure=https, max_age=security.SESSION_MAX_AGE)
    _log.info("Login realizado (usuário=%s).", req.user_id)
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
    msgs = _load_history(user_id, project)
    if not msgs and project:
        ws = PROJECTS_ROOT
        candidates = [
            ws / project / "STATUS_ATUAL.md",
            ws / "maquina-edicao-ia" / project / "STATUS_ATUAL.md",
        ]
        st_file = next((c for c in candidates if c.is_file()), None)
        if st_file:
            raw = st_file.read_text(encoding="utf-8", errors="ignore").strip()
            tail_lines = [ln for ln in raw.splitlines() if ln.strip()][-10:]
            resumo = "\n".join(tail_lines)
            msgs = [{
                "who": "bot",
                "meta": f"📍 Retomada Automática · {project}",
                "text": (
                    f"📌 **DE ONDE PARAMOS ({project})**\n"
                    f"{resumo}\n\n"
                    f"➡️ **PRÓXIMO PASSO**\n"
                    f"1. **⭐ (Recomendado pelo time)** Diga **\"continuar daqui\"** para eu executar a próxima pendência acima com segurança.\n"
                    f"2. Ou me diga uma nova ideia/ajuste que eu te guio com opções prontas."
                ),
                "ts": time.time(),
            }]
    return {"project": project, "messages": msgs}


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
        _log.warning("Falha ignorada em _auto_checkpoint", exc_info=True)
    return ""


def _avaliar_qa_da_copia(wt_dir: Path) -> tuple[bool, str]:
    """Testes de verdade na cópia isolada, antes de aplicar. Devolve (bloqueia, nota em português, sem emoji).

    Teste que falha BLOQUEIA a aplicação; teste que não pôde rodar não bloqueia, mas a resposta avisa claramente.
    """
    from app import qa_seal
    try:
        status, detalhe = qa_seal.run_real_qa(wt_dir)
    except Exception as exc:
        _log.warning("Falha tratada ao testar a cópia isolada: %r", exc)
        status, detalhe = "QA_PENDENTE_OU_ERRO", f"erro ao rodar os testes: {str(exc)[:100]}"
    if status == "QA_OK":
        return False, f"\n\nTestes na cópia isolada: {detalhe}."
    if status == "QA_ALERTA":
        return True, f"\n\nNão apliquei: os testes falharam na cópia isolada ({detalhe}). O projeto principal ficou intacto."
    return False, f"\n\nNão consegui testar automaticamente ({detalhe}). Revise antes de usar."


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
                _log.warning("Falha ignorada em _run_independent_qa", exc_info=True)
        py_files = [proj_dir / f for f in changed if f.endswith(".py") and (proj_dir / f).is_file()]
        if py_files:
            r = subprocess.run([sys.executable, "-m", "py_compile", *[str(p) for p in py_files[:10]]], capture_output=True, text=True, timeout=20)
            return "\n\n🧪 **QA Independente:** sintaxe Python validada." if r.returncode == 0 else f"\n\n⚠️ **QA Independente:** erro Python ({(r.stderr or r.stdout).strip()[:180]})."
    except Exception:
        _log.warning("Falha ignorada em _run_independent_qa", exc_info=True)
    return ""


def _compact_history(user_id: str, project: str) -> dict[str, Any]:
    """Sintetiza mensagens antigas do histórico em um resumo executivo compacto, preservando o foco."""
    msgs = _load_history(user_id, project)
    if len(msgs) <= 3:
        return {"compacted": False, "saved": 0, "remaining": len(msgs)}

    # Preserva o último par de mensagens (pergunta do usuário e resposta atual do bot)
    to_compact = msgs[:-2]
    preserved = msgs[-2:]

    pontos: list[str] = []
    for m in to_compact:
        who = "Usuário" if m.get("who") == "user" else "Agente"
        raw = (m.get("text") or "").strip()
        linhas = [
            ln.strip()
            for ln in raw.splitlines()
            if ln.strip()
            and not ln.startswith("---VOZ---")
            and not ln.startswith("🧹")
            and not ln.startswith("📦")
            and not ln.startswith("🛡️")
            and not ln.startswith("⏱️")
        ]
        if linhas:
            primeira = linhas[0][:140]
            pontos.append(f"• **{who}:** {primeira}")

    resumo_linhas = pontos[-6:] if len(pontos) > 6 else pontos
    stamp = time.strftime("%H:%M UTC", time.gmtime())

    compact_node = {
        "who": "system",
        "text": (
            f"📦 **Contexto Compactado pelo Mentalista ({stamp})**\n"
            "Resumo executivo do histórico anterior sintetizado para manter velocidade e economia de cota:\n"
            + "\n".join(resumo_linhas)
        ),
        "meta": "📦 compactado",
        "ts": time.time(),
    }

    new_msgs = [compact_node] + preserved
    _history_file(user_id, project).write_text(json.dumps(new_msgs, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"compacted": True, "saved": len(to_compact), "remaining": len(new_msgs)}


def _evaluate_context_hygiene(
    user_id: str,
    project: str,
    user_text: str,
    bot_reply: str,
    mode: str,
) -> tuple[str, str]:
    """O Agente Mentalista avalia semântica e volume para decidir autônomamente entre:
    - 'clear': fim de etapa concluída, release gate, checkpoint salvo ou saturação crítica (>=24 msgs);
    - 'compact': trabalho contínuo com histórico moderado/pesado (>=8 msgs ou >7000 chars);
    - 'none': histórico ainda enxuto.
    """
    hist = _load_history(user_id, project)
    msg_count = len(hist)
    total_chars = sum(len(m.get("text", "")) for m in hist)

    low_user = (user_text or "").lower()
    low_bot = (bot_reply or "").lower()

    # 1. Checagem de Fim de Etapa / Conclusão para CLEAR
    stage_done_patterns = (
        "etapa concluída",
        "etapa finalizada",
        "tarefa concluída",
        "tudo testado e auditado",
        "release gate",
        "checkpoint salvo",
        "100% construída",
        "finalizado com sucesso",
        "concluímos essa etapa",
        "concluído com sucesso",
        "missão concluída",
    )
    is_stage_done = any(p in low_bot for p in stage_done_patterns) or any(
        p in low_user for p in ("etapa concluída", "pode limpar", "finalizamos", "resetar contexto", "limpar conversa")
    )
    is_critical_saturation = msg_count >= 24 or total_chars >= 20000

    if is_stage_done or is_critical_saturation:
        reason = "Fim de etapa detectado" if is_stage_done else f"Saturação de contexto ({msg_count} mensagens)"
        return "clear", reason

    # 2. Checagem de Compactação para COMPACT
    wants_compact = any(w in low_user for w in ("compactar", "compacta", "compacte", "compacto"))
    is_compact_density = (msg_count >= 8 or total_chars >= 7000)

    if is_compact_density or wants_compact:
        reason = "Densidade acumulada em tarefa contínua" if is_compact_density else "Pedido de compactação"
        return "compact", reason

    return "none", ""


@app.post("/api/clear")
async def clear_history(req: ClearReq, user_id: str = Depends(get_current_user)) -> dict:
    cp_msg = ""
    if req.project:
        cp_msg = await asyncio.to_thread(_auto_checkpoint, USERS[user_id]["workspace"] / req.project, req.project)
    fp = _history_file(user_id, req.project)
    fp.unlink(missing_ok=True)
    try:
        await asyncio.to_thread(cli_session.SessionStore(JOBS_DB_PATH).forget_project, user_id, req.project)
    except Exception as _exc:
        _log.warning("Falha tratada em clear_history (sessões): %r", _exc)
    await hub.reset_all(user_id)
    await hub.emit_context_action(user_id, req.project, "clear", {"checkpoint": cp_msg})
    return {"ok": True, "project": req.project, "checkpoint": cp_msg}


@app.post("/api/compact")
async def compact_history(req: CompactReq, user_id: str = Depends(get_current_user)) -> dict:
    res = _compact_history(user_id, req.project)
    await hub.emit(user_id, "mentalista", "done", "Contexto compactado com sucesso ✅")
    await hub.emit_context_action(user_id, req.project, "compact", res)
    return {"ok": True, "project": req.project, **res}


@app.get("/api/context/status")
async def context_status(project: str = "", user_id: str = Depends(get_current_user)) -> dict:
    hist = _load_history(user_id, project)
    count = len(hist)
    chars = sum(len(m.get("text", "")) for m in hist)
    action, reason = _evaluate_context_hygiene(user_id, project, "", "", "orientar")
    return {
        "project": project,
        "message_count": count,
        "total_chars": chars,
        "recommended_action": action,
        "reason": reason,
    }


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
        except Exception as _exc:
            _log.warning("Falha tratada em telemetry: %r", _exc)
            _log.debug("Detalhe da falha em telemetry", exc_info=True)
            oauth[prov] = False
    try:
        _inst_ag, ok_ag, _det_ag = provedores.detectar_antigravity_cli()
        oauth["antigravity"] = bool(ok_ag)
    except Exception as _exc:
        _log.warning("Falha tratada em telemetry: %r", _exc)
        _log.debug("Detalhe da falha em telemetry", exc_info=True)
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
    except Exception as _exc:
        _log.warning("Falha tratada em telemetry: %r", _exc)
        _log.debug("Detalhe da falha em telemetry", exc_info=True)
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
        except Exception as _exc:
            _log.warning("Falha tratada em telemetry: %r", _exc)
            _log.debug("Detalhe da falha em telemetry", exc_info=True)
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
        "circuit_breaker": provedores.motor_llm.estado_circuit_breaker(),
        "tier_models": provedores.obter_mapa_tiers(),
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
    total_size = 0
    with dest.open("wb") as out_f:
        while True:
            chunk = await file.read(1024 * 1024)  # 1 MB streaming chunks para vídeos longos/pesados
            if not chunk:
                break
            out_f.write(chunk)
            total_size += len(chunk)
    ext = dest.suffix.lower()
    is_img = ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    is_vid = ext in {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}
    return {"ok": True, "path": str(dest), "name": orig, "is_image": is_img, "is_video": is_vid, "size": total_size}


@app.post("/api/tts")
async def text_to_speech(req: TtsReq, user_id: str = Depends(get_current_user)) -> Response:
    clean = req.text.strip()[:900]
    if not clean:
        raise HTTPException(status_code=400, detail="Texto vazio")

    if OPENAI_API_KEY:
        try:
            from openai import OpenAI

            def _gen_openai() -> bytes:
                client = OpenAI(api_key=OPENAI_API_KEY)
                resp = client.audio.speech.create(
                    model="gpt-4o-mini-tts",
                    voice=req.voice or "ash",
                    input=clean,
                    speed=1.2,
                )
                return resp.read()

            audio_bytes = await asyncio.to_thread(_gen_openai)
            return Response(content=audio_bytes, media_type="audio/mpeg")
        except Exception:
            _log.warning("Falha ignorada em _gen_openai", exc_info=True)

    # Fallback gratuito e neural em Português do Brasil via edge-tts (voz masculina padrão)
    try:
        import edge_tts

        voice_name = "pt-BR-FranciscaNeural" if (req.voice or "") in {"nova", "shimmer", "alloy"} else "pt-BR-AntonioNeural"
        communicate = edge_tts.Communicate(clean, voice_name, rate="+14%")
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        if chunks:
            return Response(content=b"".join(chunks), media_type="audio/mpeg")
    except Exception as exc:
        _log.warning("Falha tratada em _gen_openai: %r", exc)
        _log.debug("Detalhe da falha em _gen_openai", exc_info=True)
        raise HTTPException(status_code=503, detail=f"TTS indisponível: {exc}") from exc

    raise HTTPException(status_code=503, detail="Nenhum provedor de TTS disponível")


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
            _log.warning("Falha ignorada em _load_engineer_rules", exc_info=True)
    for fname in ("CLAUDE.md", "AGENTS.md"):
        fpath = proj_dir / fname
        if fpath.is_file() and fpath.resolve() != (ASSESSOR_ROOT / "CLAUDE.md").resolve():
            try:
                txt = fpath.read_text(encoding="utf-8", errors="ignore").strip()[:1200]
                if txt:
                    blocos.append(f"[HABILIDADES DO PROJETO — {fname}]\n{txt}")
            except Exception:
                _log.warning("Falha ignorada em _load_engineer_rules", exc_info=True)
    return "\n\n".join(blocos)


def _build_project_context(proj_dir: Path) -> str:
    """Lê contexto imediato da pasta (arquivos, STATUS_ATUAL.md, MAPA.md) e memória executiva de longo prazo."""
    partes: list[str] = []
    try:
        itens = sorted(p.name + ("/" if p.is_dir() else "") for p in proj_dir.iterdir() if not p.name.startswith("."))[:30]
        if itens:
            partes.append("Arquivos/Pastas: " + ", ".join(itens))
    except Exception:
        _log.warning("Falha ignorada em _build_project_context", exc_info=True)
    for fname in ("STATUS_ATUAL.md", "MAPA.md"):
        fpath = proj_dir / fname
        if fpath.is_file():
            try:
                txt = fpath.read_text(encoding="utf-8", errors="ignore").strip()[:1600]
                if txt:
                    partes.append(f"--- {fname} ---\n{txt}")
            except Exception:
                _log.warning("Falha ignorada em _build_project_context", exc_info=True)
    try:
        mem = mentalista.consolidar_memoria_executiva(proj_dir.name)
        if mem:
            partes.append(mem)
    except Exception:
        _log.warning("Falha ignorada em _build_project_context", exc_info=True)
    try:
        licoes = evolution.lessons_digest(_agents_dir())
        if licoes:
            partes.append(licoes)
    except Exception:
        _log.warning("Falha ao ler as lições da equipe", exc_info=True)
    return "\n\n".join(partes)


def _is_quota_error(text: str) -> bool:
    return provedores.is_quota_error(text)


def _make_progress_cb(user_id: str, job_id: str, loop: asyncio.AbstractEventLoop):
    """Entrega o passo atual do agente à tela (chamado de dentro de uma thread)."""

    def _cb(label: str) -> None:
        asyncio.run_coroutine_threadsafe(hub.emit_step(user_id, job_id, "Programador", label, "working"), loop)

    return _cb


def _make_text_cb(user_id: str, job_id: str, loop: asyncio.AbstractEventLoop):
    """Entrega à tela o texto que o Claude está escrevendo (chamado de dentro de uma thread)."""

    def _cb(texto: str) -> None:
        asyncio.run_coroutine_threadsafe(hub.emit_text(user_id, job_id, texto), loop)

    return _cb


def _try_session_run(prompt: str, cwd: Path, timeout: int, mode: str = "executar") -> tuple[str, str] | None:
    """Conversa contínua com o Claude (memória, estilo e progresso real). None = usar o caminho antigo."""
    owner = cli_session.SESSION_OWNER.get()
    if not owner or provedores.motor_llm.em_cooldown("claude"):
        return None
    res = cli_session.run(prompt, cwd, owner[0], owner[1], timeout, cli_session.PROGRESS_CB.get(), mode=mode)
    if res.ok:
        provedores.motor_llm.registrar_sucesso("claude")
        return res.text, "claude-sessao"
    if res.error_type == "timeout":
        # não repete: a tarefa pode ter alterado arquivos antes de estourar o tempo
        return f"Não consegui concluir a tempo ({res.error_detail}).", "erro"
    if res.error_type in ("quota", "auth"):
        provedores.motor_llm.registrar_falha("claude", res.error_type, res.error_detail)
    _log.warning("Sessão contínua falhou (%s: %s); usando o caminho antigo.", res.error_type, res.error_detail[:120])
    return None


def _run_llm_sync(
    prompt: str,
    cwd: Path,
    provider: str = "auto",
    mode: str = "executar",
    tier: str | None = None,
) -> tuple[str, str]:
    """Motor unificado: conecta a camada escolhida pelo Seletor ao modelo real com circuit breaker persistente."""
    agy_mode = "plan" if mode == "planejar" else None
    pref = (provider or "auto").strip().lower()
    allow_local = mode in ("orientar", "planejar") or tier == "local" or pref == "local"
    dyn_timeout = int(os.environ.get("STUDIO_LLM_TIMEOUT_LONG", "300")) if (len(prompt) > 1200 or mode == "work") else int(os.environ.get("STUDIO_LLM_TIMEOUT", "180"))
    if "MODO NOTURNO" in prompt.upper():
        dyn_timeout = max(dyn_timeout, int(os.environ.get("STUDIO_LLM_TIMEOUT_NIGHT", "900")))
    if cli_session.enabled() and cli_session.wants(pref, tier) and cli_session.SESSION_OWNER.get():
        sess = _try_session_run(prompt, cwd, dyn_timeout, mode)
        if sess is not None:
            return sess
    res = provedores.motor_llm.executar_roteado(
        prompt=prompt,
        tier=tier,
        provider=pref,
        cwd=cwd,
        agy_mode=agy_mode,
        timeout=dyn_timeout,
        allow_local=allow_local,
    )
    if res.sucesso and res.texto:
        nota = ""
        if cli_session.enabled() and cli_session.wants(pref, tier) and cli_session.SESSION_OWNER.get() and permissions.modo() == permissions.POLITICA:
            nota = "\n\n⚠️ Esta resposta usou o caminho alternativo, **sem a política de permissões** (a sessão contínua não estava disponível)."
        return res.texto.strip() + nota, res.modelo or res.provedor
    return f"Não consegui resposta dos provedores ({res.erro_detalhe or 'sem detalhe'}).", "erro"


def _invoke_llm_sync(
    prompt: str,
    cwd: Path,
    provider: str = "auto",
    mode: str = "executar",
    tier: str | None = None,
) -> tuple[str, str]:
    """Chama _run_llm_sync propagando tier (mantém compatibilidade com mocks de 4 argumentos em testes)."""
    import inspect

    try:
        sig = inspect.signature(_run_llm_sync)
        if "tier" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        ):
            return _run_llm_sync(prompt, cwd, provider, mode, tier=tier)
    except Exception:
        _log.warning("Falha ignorada em _invoke_llm_sync", exc_info=True)
    return _run_llm_sync(prompt, cwd, provider, mode)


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


def _is_incomplete_waiting_reply(reply: str) -> bool:
    """Detecta respostas inacabadas em que o agente encerrou o turno esperando timer/notificação assíncrona."""
    low = (reply or "").strip().lower()
    if not low:
        return True
    waiting_patterns = (
        "aguardo a notificação",
        "aguardo a notificacao",
        "já há um timer ativo",
        "ja ha um timer ativo",
        "timer ativo; aguardo",
        "encerro a espera ociosa",
        "o sistema me notifica",
        "aguardando a notificação",
        "aguardando a notificacao",
        "aguardando notificação",
        "aguardando notificacao",
        "esperando notificação",
        "esperando notificacao",
    )
    has_waiting = any(p in low for p in waiting_patterns)
    has_structured_end = ("próximo passo" in low or "proximo passo" in low) and ("---voz---" in low or "📌" in low or "✅" in low)
    return has_waiting and not has_structured_end


_GATILHOS_APROVACAO = (
    "autorizado", "autorizo", "aprovado", "aprovo", "pode rodar", "pode fazer",
    "pode executar", "pode realizar", "pode iniciar", "pode avançar", "pode aplicar",
    "pode seguir", "manda ver", "fatia ", "etapa ",
)
_INICIOS_DE_PERGUNTA = ("qual ", "quais ", "como ", "o que ", "onde ", "quando ", "por que ", "porque ", "me explica", "qual é")
_GATILHOS_DE_ACAO = (
    "não funciona", "nao funciona", "http://", "https://", "link", "url",
    "erro", "falha", "quebrou", "parou", "porta", "consert", "arrum",
    "verific", "testa", "teste", "continua", "rodar", "subir", "abrir",
)
_INTENCOES_QUE_ALTERAM = ("construir", "construir_complexo", "alteracao_simples", "configuracao")


def _intencao_efetiva(texto: str, intencao: str) -> str:
    """Ajusta a intenção do Arquiteto: pergunta pura é consulta; conversa com aprovação ou pedido de ação vira construir."""
    low = (texto or "").lower().strip()
    pergunta_pura = (low.endswith("?") or any(low.startswith(q) for q in _INICIOS_DE_PERGUNTA)) and not any(t in low for t in _GATILHOS_APROVACAO)
    if pergunta_pura and intencao in _INTENCOES_QUE_ALTERAM:
        return "consulta"
    if intencao in ("conversa", "consulta") and (any(t in low for t in _GATILHOS_APROVACAO) or any(t in low for t in _GATILHOS_DE_ACAO)):
        return "construir"
    return intencao


def _precisa_fila(req: "ChatReq") -> bool:
    """Só obra (que pode alterar arquivos) espera a fila do projeto. Conversa, pergunta e plano respondem na hora."""
    if req.approval_id or req.use_worktree or (req.mode or "auto").strip().lower() in ("work", "autonomo", "pavh", "executar", "build", "construir"):
        return True
    texto = (req.message or "").strip()
    try:
        intencao = _intencao_efetiva(texto, arquiteto.classify(texto).intent)
    except Exception as exc:
        _log.warning("Falha tratada ao classificar o pedido para a fila: %r", exc)
        return True
    return intencao not in ("conversa", "consulta", "planejamento")


async def _process_chat_pipeline(req: ChatReq, user_id: str, job_id: str = "") -> dict[str, Any]:
    texto = req.message.strip()
    ws_root = USERS[user_id]["workspace"]
    detected_proj = _auto_detect_project(texto, ws_root, req.project)
    proj_dir = (ws_root / detected_proj) if detected_proj else ws_root
    if not proj_dir.exists():
        proj_dir = ws_root
        detected_proj = ""

    cli_session.SESSION_OWNER.set((user_id, detected_proj))
    cli_session.PATH_EXTRA.set([d for d in (str(proj_dir / ".venv" / "bin"), str(Path(sys.executable).parent)) if Path(d).is_dir()])
    cli_session.DENIALS.set([])
    cli_session.ALLOWED_EXTRA.set(None)
    if req.approval_id:   # continuação de um cartão aprovado: libera SÓ aquele comando, UMA vez
        _padrao = await asyncio.to_thread(APPROVALS.consume, req.approval_id, user_id)
        if _padrao:
            cli_session.ALLOWED_EXTRA.set([_padrao])
        else:
            _log.warning("Aprovação %s inválida, usada ou expirada: seguindo sem liberação extra.", req.approval_id)
    cli_session.PROGRESS_CB.set(_make_progress_cb(user_id, job_id, asyncio.get_running_loop()))
    cli_session.TEXT_CB.set(_make_text_cb(user_id, job_id, asyncio.get_running_loop()) if job_id else None)

    # 1. Guardião pré-cheque (0 tokens)
    ver_pre = guardiao.verificar_pedido(texto)
    if ver_pre.nivel == "bloqueado":
        await hub.emit(user_id, "guardiao", "alert", f"Bloqueado: {', '.join(ver_pre.motivos)}")
        return {"reply": f"🛡️ Bloqueado pelo Guardião Matrix: {', '.join(ver_pre.motivos)}", "model": "guardiao", "project": detected_proj}

    # 2. Arquiteto Matrix (0 tokens)
    await hub.emit(user_id, "arquiteto", "working", "Analisando seu pedido...")
    await hub.emit_step(user_id, job_id, "Arquiteto", f"Analisando pedido em {detected_proj or 'Projetos'}...", "working")
    route = arquiteto.classify(texto)
    intencao = route.intent
    intencao = _intencao_efetiva(texto, intencao)
    await hub.emit(user_id, "arquiteto", "done", f"Intenção: {intencao}")
    await hub.emit_step(user_id, job_id, "Arquiteto", f"Estratégia definida ({intencao})", "done")

    # 3. AI Selector (0 tokens) — nunca usar Ollama CPU lento para tarefas de construção/código
    await hub.emit(user_id, "seletor", "working", "Escolhendo melhor IA...")
    await hub.emit_step(user_id, job_id, "Seletor", "Selecionando motor de IA ideal...", "working")
    tier_req = route.tier
    comp_req = route.complexity
    if intencao in ("construir", "construir_complexo", "alteracao_simples", "configuracao") and tier_req == "local":
        tier_req = "neon"
        try:
            comp_req = max(2, int(comp_req))
        except Exception as _exc:
            _log.warning("Falha tratada em _process_chat_pipeline: %r", _exc)
            _log.debug("Detalhe da falha em _process_chat_pipeline", exc_info=True)
            comp_req = 2
    sel = seletor.escolher(tier_req, comp_req, risco=ver_pre.risco, intent=intencao)
    camada = sel.tier or "neon"
    if intencao in ("construir", "construir_complexo", "alteracao_simples", "configuracao") and camada == "local":
        camada = "neon"
    modelo_alvo = sel.modelo if camada == sel.tier else provedores.tier_to_model(camada)
    modelo_alvo = modelo_alvo or provedores.tier_to_model(camada)
    await hub.emit(user_id, "seletor", "done", f"Camada: {camada} ({modelo_alvo})")
    await hub.emit_step(user_id, job_id, "Seletor", f"Motor selecionado ({camada} → {modelo_alvo})", "done")

    # 4. Programador Sênior (autonomia total: agentes planejam, constroem e corrigem sozinhos)
    _vago = False
    _fatias_registradas = False
    req_mode_raw = (req.mode or "auto").strip().lower()
    if req_mode_raw in ("work", "autonomo", "pavh"):
        mode = "work"
    elif req_mode_raw in ("planejar", "plan"):
        mode = "planejar"
    elif req_mode_raw in ("executar", "build", "construir"):
        mode = "executar"
    else:
        _vago = fatias.pedido_vago(texto, intencao, comp_req)
        if _vago:
            mode = "planejar"
            if camada in (None, "", "local"):
                camada = "neon"      # planejar bem exige mais que o modelo local grátis
            await hub.emit_step(user_id, job_id, "Arquiteto", "Pedido pouco claro — vou propor um plano com opções antes de mexer em algo", "done")
        elif route.mode == arquiteto.MODE_PLAN or intencao == "planejamento":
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
    if provider not in ("auto", "claude", "gemini", "gpt", "antigravity", "local"):
        provider = "auto"

    if mode == "work":
        await hub.emit(user_id, "programador", "working", f"Modo Work (P-A-V-H) em {detected_proj or 'Projetos'}...")
        mode_directive = (
            "\n[MODO WORK — ENGENHEIRO AUTÔNOMO (PLAN → ACT → VERIFY → HEAL)]\n"
            "Opere com foco total em resultado validado e economia de contexto:\n"
            "1. Planeje internamente em silêncio e execute as alterações necessárias.\n"
            "2. Antes de encerrar, rode testes/verificação real no terminal; se falhar, corrija e re-teste.\n"
            "3. Atualize o STATUS_ATUAL.md do projeto com o que foi entregue.\n"
        )
    elif mode == "planejar":
        await hub.emit(user_id, "programador", "working", f"Planejando arquitetura em {detected_proj or 'Projetos'}...")
        await hub.emit_progress(user_id, f"🧭 Arquiteto e Sênior planejando {detected_proj or 'Projetos'} sem alterar arquivos...", job_id)
        mode_directive = (
            "\n[MODO PLANEJAMENTO AUTOMÁTICO — NÃO edite nem crie arquivos]\n"
            "O Arquiteto identificou intenção de planejamento/alinhamento.\n"
            "Entregue: objetivo, passos numerados, arquivos/serviços tocados, riscos e validação (máximo 8 bullets objetivos). Não altere arquivos.\n"
        )
        if _vago:
            mode_directive += fatias.DIRETIVA_VAGO
    elif mode == "plano+construir":
        await hub.emit(user_id, "programador", "working", f"Planejando e construindo {detected_proj or 'Projetos'}...")
        await hub.emit_progress(user_id, f"⚡ Ciclo completo em andamento: planejando e construindo de ponta a ponta em {detected_proj or 'Projetos'}...", job_id)
        mode_directive = (
            "\n[MODO PLANO + CONSTRUIR AUTOMÁTICO (CICLO COMPLETO SÊNIOR — MICRO-FATIAS RÁPIDAS)]\n"
            "O Arquiteto identificou uma tarefa complexa. Conduza em micro-fatias rápidas (~60–90s) sem varreduras desnecessárias:\n"
            "Trace o plano internamente, construa a entrega validada de ponta a ponta, rode testes direcionados e audite sem travar.\n"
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
            "\n[MODO CONSTRUIR DIRETO — EXECUÇÃO RÁPIDA E FOCADA]\n"
            "Execute a tarefa solicitada com foco cirúrgico (alvo ~60–90s), valide pelo fluxo real (sintaxe/testes) e garanta integridade antes de responder.\n"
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
        "• REGRA DE BLINDAGEM: NUNCA execute `systemctl restart assessor-studio` no meio da tarefa (isso derruba sua própria resposta). Ao alterar o Assessor-Studio, finalize normalmente — o sistema agendará o reinício seguro 2s após entregar a resposta.\n"
        "• Inclua visualização/print real no chat com `![Prévia do App](/api/screenshot?url=http://...)` sempre que relevante.\n"
    ) if getattr(req, "assisted", True) else ""

    # Via expressa de voz APENAS quando o modo voz ao vivo estiver explicitamente ativo (nunca sequestrar chat de texto!)
    is_express_voice = bool(getattr(req, "voice_live", False))
    if is_express_voice and mode in ("orientar", "planejar"):
        prompt_senior = (
            f"[MODO CONVERSA AO VIVO — ASSESSOR NATIVO]\n"
            f"Você é o Assessor conversando em tempo real por voz com o usuário (como ChatGPT Voice / parceiro ao lado dele).\n"
            f"REGRA ABSOLUTA: responda em APENAS 1 frase curta (máximo 15 palavras), natural, humana e direta.\n"
            f"PROIBIDO listas, código, nomes de arquivo ou explicações longas.\n"
            f"Pedido do usuário: {texto}\n"
            f"Responda apenas a frase falada (sem ---VOZ---)."
        )
    elif cli_session.enabled() and os.getenv("STUDIO_PROMPT_LEVE", "1") != "0":
        # Conversa contínua com o Claude: pedido enxuto, sem o molde fixo de entrega nem a "autonomia total" (a política de
        # permissões e o cartão "Aprovar?" mandam). `STUDIO_PROMPT_LEVE=0` volta ao pedido completo antigo.
        prompt_senior = (
            f"[Connect | PROJETO FOCO: {detected_proj or 'Geral'} | PASTA FOCO: {proj_dir} | WORKSPACE: {ws_root} | MODO: {mode.upper()}]\n"
            f"{mode_directive}"
            f"{regras_vivas}\n\n"
            "COMO RESPONDER: como numa conversa, em português simples, curto e direto. Pergunta simples, resposta simples. "
            "Nada de molde fixo (STATUS / O QUE FOI FEITO / PRÓXIMO PASSO) em toda resposta: estruture só quando houve trabalho de verdade. "
            "Não reinicie o serviço assessor-studio no meio da tarefa. Para mostrar um app em teste local, use "
            "`![Nome](/api/screenshot?url=http://127.0.0.1:PORTA/caminho)`. Não use links file:/// nem caminhos longos. "
            "Não use emojis nem símbolos decorativos. No fim, uma linha ---VOZ--- e 1 frase curta e natural para leitura em áudio.\n"
            f"{guided.DIRETIVA}\n"
            f"- {regras.regras_texto(extras=True)}\n\n"
            f"{ctx_projeto}{hist_txt}{anexos_txt}\n\n"
            f"[PEDIDO DO USUÁRIO]\n{texto}"
        )
    else:
        prompt_senior = (
            f"[EMPRESA: Connect — Soluções Tecnológicas | PROJETO FOCO: {detected_proj or 'Geral'} | PASTA FOCO: {proj_dir} | WORKSPACE: {ws_root} | MODO: {mode.upper()}]\n"
            f"{mode_directive}"
            f"{escopo_directive}"
            f"{assisted_directive}"
            f"📷 VISUAL / NAVEGADOR: se o usuário pedir para conferir visualmente ou tirar print de um app/site em teste local (ex.: Pulpito, Studio Visual Pro, etc.), responda incluindo `![Nome do App](/api/screenshot?url=http://127.0.0.1:PORTA/caminho)` para renderizar a foto diretamente no chat.\n"
            f"{regras_vivas}\n\n"
            f"REGRAS OBRIGATÓRIAS DE ENTREGA FINAL (PADRÃO BIG TECH MOBILE — ESCANEÁVEL EM 3 SEGUNDOS):\n"
            f"1. Você é o **Assessor** (líder do time Connect). NUNCA escreva blocos longos de texto corrido.\n"
            f"2. Estruture TODA resposta em linguagem simples (sem jargão técnico solto), em no máximo 3 seções curtas:\n"
            f"   📌 **STATUS** (1 linha direta explicando o resultado real em português claro)\n"
            f"   ✅ **O QUE FOI FEITO**\n"
            f"   • **Tópico curto:** o que mudou na prática, em até 12 palavras\n"
            f"   ➡️ **PRÓXIMO PASSO** (SEMPRE numerado passo a passo: **1. Onde clicar / abrir**, **2. O que digitar ou colar**, **3. O que vai aparecer na tela**)\n"
            f"3. AUTONOMIA GUIADA COM SEGURANÇA (OBRIGATÓRIO): sempre que houver uma decisão OU uma ideia do usuário ainda aberta/pouco detalhada, apresente **2 a 3 opções numeradas**, marcando a mais segura e inteligente com **⭐ (Recomendado pelo time)** + o porquê em 1 frase curta — assim o usuário só responde o número e você executa com segurança total.\n"
            f"4. AUTO-FATIAMENTO ANTI-TIMEOUT: se o pedido tiver mais de 2 grandes entregas simultâneas, execute a parte principal com segurança e proponha as demais como sub-fatias (ex.: 11A, 11B) no PRÓXIMO PASSO para nunca estourar timeout.\n"
            f"5. REGRA DE EVOLUÇÃO ADITIVA (ZERO REGRESSÃO): SEMPRE amplie e melhore o que já existe sem destruir nem condenar funcionalidades reais que já estão funcionando — nunca troque uma solução boa por outra que quebre a anterior.\n"
            f"6. PROIBIDO links `file:///`, caminhos longos (`/home/...`), blocos extensos de código ou parágrafos grandes.\n"
            f"4. Divida sua resposta em EXATAMENTE duas partes separadas pela linha ---VOZ---:\n"
            f"   - ANTES de ---VOZ--- (TELA): o resumo estruturado por seções e tópicos acima.\n"
            f"   - DEPOIS de ---VOZ--- (VOZ): 1 frase natural e curta para leitura em áudio.\n"
            f"5. EXECUÇÃO SÍNCRONA OBRIGATÓRIA (ANTI-TRAVAMENTO): este chat roda em turno único. NUNCA use timers (`schedule`) nem encerre o turno escrevendo 'aguardo a notificação' / 'timer ativo' / monólogo interno de debug. Rode comandos de forma síncrona com timeout curto e SEMPRE entregue o resultado real + `➡️ PRÓXIMO PASSO`.\n"
            f"7. {guided.DIRETIVA}\n"
            f"- {regras.regras_texto(extras=True)}\n\n"
            f"{ctx_projeto}{hist_txt}{anexos_txt}\n\n"
            f"[PEDIDO DO USUÁRIO]\n{texto}"
        )
    user_meta = detected_proj if detected_proj else ""
    _append_history(user_id, detected_proj, "user", texto, user_meta)
    _detalhado = os.getenv("STUDIO_MODO_DETALHADO") == "1"   # modo antigo: briefing e rodapés do Mentalista em toda resposta
    if _detalhado:
        _append_history(user_id, detected_proj, "bot", _build_mission_briefing(texto, detected_proj), "🎯 Briefing da Missão")
    t0 = time.time()

    _low_q = (texto or "").strip().lower()
    _is_readonly_q = (
        _low_q.endswith("?")
        and not any(v in _low_q for v in ("crie", "criar", "faça", "fazer", "corrija", "corrigir", "altere", "alterar", "implemente", "adicione", "remova", "rode", "execute", "suba", "publique"))
    )
    _is_fast_op = (
        len(_low_q) < 140
        and any(k in _low_q for k in ("commit", "git push", "reiniciar", "restart", "qual fatia", "status", "mande o link"))
        and not any(v in _low_q for v in ("refatore", "reescreva", "crie um", "implemente"))
    )
    usar_worktree = (
        bool(req.use_worktree)
        if req.use_worktree is not None
        else (not _is_readonly_q and not _is_fast_op and bool(detected_proj) and sandbox.deve_usar_worktree(proj_dir, mode, intencao))
    )
    wt_dir: Path | None = None
    worktree_meta: dict[str, Any] | None = None
    worktree_note = ""
    exec_cwd = ws_root
    if usar_worktree and detected_proj and proj_dir.is_dir():
        try:
            await hub.emit(user_id, "guardiao", "working", f"Preparando uma cópia isolada de {detected_proj}...")
            await hub.emit_step(user_id, job_id, "Ambiente isolado", f"Criando cópia isolada de {detected_proj}...", "working")
            wt_dir = await asyncio.to_thread(sandbox.criar_worktree, proj_dir)
            exec_cwd = wt_dir
            prompt_senior = (
                f"{prompt_senior}\n\n"
                f"[SANDBOX WORKTREE ISOLADO ATIVO]\n"
                f"Trabalhe e edite os arquivos exclusivamente no worktree isolado: {wt_dir}\n"
                f"Após concluir, o sistema rodará testes e revisão Multi-IA em paralelo antes de aplicar no projeto principal."
            )
            await hub.emit_step(user_id, job_id, "Ambiente isolado", "Cópia isolada pronta", "done")
        except Exception as _exc:
            _log.warning("Falha tratada em _process_chat_pipeline: %r", _exc)
            _log.debug("Detalhe da falha em _process_chat_pipeline", exc_info=True)
            wt_dir = None
            exec_cwd = ws_root

    async def _heartbeat(stop_ev: asyncio.Event) -> None:
        steps = [
            (15, "Lendo arquivos e preparando alterações (est. ~1–3 min)..."),
            (45, "Implementando código e ajustando módulos..."),
            (90, "Executando testes e validações de sintaxe..."),
            (150, "Conferindo resultados e finalizando entrega..."),
            (240, "Tarefa longa ainda ativa — concluindo validações finais..."),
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

    await hub.emit_step(user_id, job_id, "Engenheiro Sênior", f"Executando em {detected_proj or 'Projetos'}...", "working")
    stop_hb = asyncio.Event()
    hb_task = asyncio.create_task(_heartbeat(stop_hb))
    alerta_guardiao = ""
    qa_badge = ""
    try:
        try:
            # Via expressa HTTP (~1-2s) exclusivamente para conversa ao vivo por voz (provider auto)
            if is_express_voice and provider == "auto" and mode == "orientar":
                def _run_fast_http() -> tuple[str, str]:
                    sys_prompt = (
                        "Você é o Assessor, assistente masculino da Connect conversando em tempo real por voz em português do Brasil. "
                        "Responda em APENAS 1 frase curta (máximo 15 palavras), natural, humana e direta. "
                        "Nunca use listas, markdown ou explicações longas."
                    )
                    if OPENAI_API_KEY:
                        try:
                            from openai import OpenAI
                            client = OpenAI(api_key=OPENAI_API_KEY)
                            c = client.chat.completions.create(
                                model="gpt-4o-mini",
                                max_tokens=60,
                                temperature=0.35,
                                messages=[
                                    {"role": "system", "content": sys_prompt},
                                    {"role": "user", "content": texto},
                                ],
                            )
                            txt = (c.choices[0].message.content or "").strip()
                            if txt:
                                return txt, "gpt-4o-mini-voice"
                        except Exception:
                            _log.warning("Falha ignorada em _run_fast_http", exc_info=True)
                    return "", ""

                fast_reply, fast_model = await asyncio.to_thread(_run_fast_http)
                if fast_reply:
                    reply, used_model = fast_reply, fast_model
                else:
                    reply, used_model = await asyncio.to_thread(_invoke_llm_sync, prompt_senior, exec_cwd, provider, mode, camada)
            else:
                # Fila Automática de Blocos (Plan-and-Execute Queue): divide mega-prompts numerados OU áudios/ideias livres
                from app.block_queue import split_into_blocks, split_freeform_with_architect
                q_blocks = split_into_blocks(texto) if mode not in ("orientar", "planejar") else []
                if not q_blocks and mode not in ("orientar", "planejar") and len(texto) >= 450:
                    await hub.emit_step(user_id, job_id, "Arquiteto", "Refinando ideia/áudio em blocos de execução...", "working")
                    q_blocks = await asyncio.to_thread(split_freeform_with_architect, texto)
                    if q_blocks:
                        await hub.emit_step(user_id, job_id, "Arquiteto", f"Ideia organizada em {len(q_blocks)} blocos", "done")
                if not q_blocks and mode not in ("orientar", "planejar"):
                    q_blocks = fatias.fatiar_offline(texto)   # sem chave da OpenAI: divide em etapas sem gastar IA
                    if q_blocks:
                        await hub.emit_step(user_id, job_id, "Arquiteto", f"Pedido grande organizado em {len(q_blocks)} etapas", "done")
                if len(q_blocks) >= 2:
                    for qb in q_blocks:
                        await hub.emit_step(user_id, job_id, f"Bloco {qb['index']}/{qb['total']}", f"{qb['title']} — Na fila", "working")
                    block_outputs: list[str] = []
                    used_model = "auto"
                    _fatias_registradas = True
                    _qa_testes = None
                    if os.getenv("STUDIO_QA_FATIA", "sintaxe").strip().lower() == "testes":
                        from app import qa_seal as _qa_seal
                        _qa_testes = lambda d: _qa_seal.run_real_qa(Path(d), timeout=90)
                    for qb in q_blocks:
                        b_label = f"Bloco {qb['index']}/{qb['total']}"
                        # Seletor por fatia: o ajudante mais barato que dá conta desta etapa
                        sel_b = await asyncio.to_thread(
                            fatias.camada_da_fatia, qb["prompt"], camada, ver_pre.risco, intencao,
                            classify=arquiteto.classify, escolher=seletor.escolher,
                        )
                        if sel_b["bloqueado"]:
                            await hub.emit_step(user_id, job_id, b_label, f"{qb['title']} — Parado: {sel_b['motivo']}", "alert")
                            block_outputs.append(f"⚠️ **{b_label} ({qb['title']}):** parado — {sel_b['motivo']}")
                            break
                        ajudante = fatias.rotulo_ajudante(sel_b["tier"])
                        await hub.emit_step(user_id, job_id, b_label, f"{qb['title']} — Executando (ajudante {ajudante})...", "working")
                        _log.info("Etapa %s/%s: ajudante=%s complexidade=%s motivo=%s", qb["index"], qb["total"], sel_b["tier"], sel_b["complexidade"], sel_b["motivo"])
                        bt0 = time.time()
                        prev_ctx = ("\n\n[BLOCOS ANTERIORES CONCLUÍDOS]\n" + "\n".join(block_outputs[-2:])) if block_outputs else ""
                        b_prompt = prompt_senior.replace(f"[PEDIDO DO USUÁRIO]\n{texto}", f"[PEDIDO DO USUÁRIO]\n{qb['prompt']}{prev_ctx}")
                        b_reply, b_model = await asyncio.to_thread(_invoke_llm_sync, b_prompt, exec_cwd, provider, mode, sel_b["tier"])
                        bdur = round(time.time() - bt0, 1)
                        used_model = b_model
                        if b_model == "erro":
                            await hub.emit_step(user_id, job_id, b_label, f"{qb['title']} — Pausado por segurança ({bdur}s)", "alert")
                            block_outputs.append(f"⚠️ **{b_label} ({qb['title']}):** pausado por segurança — {b_reply[:240]}")
                            break
                        seletor.registrar(sel_b["tier"], sel_b["estimativa"])
                        # QA antes de seguir: sintaxe dos arquivos alterados (e testes, se STUDIO_QA_FATIA=testes)
                        await hub.emit_step(user_id, job_id, b_label, f"{qb['title']} — Conferindo a etapa...", "working")
                        qa_b = await asyncio.to_thread(fatias.qa_da_fatia, exec_cwd, guardiao.validar_projeto_pos_edicao, _qa_testes)
                        if not qa_b["ok"]:
                            await hub.emit_step(user_id, job_id, b_label, f"{qb['title']} — A conferência reprovou ({bdur}s)", "alert")
                            block_outputs.append(f"⚠️ **{b_label} ({qb['title']}):** a conferência reprovou e a fila parou — {'; '.join(qa_b['erros'])[:240]}")
                            break
                        await hub.emit_step(user_id, job_id, b_label, f"{qb['title']} — Conferido ({bdur}s)", "done")
                        clean_b = b_reply.split("---VOZ---")[0].strip()
                        block_outputs.append(f"✅ **{b_label} ({qb['title']} · {bdur}s · ajudante {ajudante} · {qa_b['verificados']} arquivo(s) conferido(s)):**\n{clean_b[:700]}")
                    reply = (
                        f"📌 **STATUS**\nFila automática executada ({len(block_outputs)}/{len(q_blocks)} blocos processados em {detected_proj or 'Projetos'}).\n\n"
                        f"✅ **O QUE FOI FEITO**\n" + "\n\n".join(block_outputs) + "\n\n"
                        f"➡️ **PRÓXIMO PASSO**\n1. Confira os blocos concluídos acima.\n2. Se algum bloco pausou, diga **\"retomar bloco\"** para continuar exatamente dele.\n"
                        f"---VOZ---\nFila automática concluída com {len(block_outputs)} de {len(q_blocks)} blocos executados."
                    )
                else:
                    # Executa em worktree isolado quando ativo, ou em ws_root com camada real do Seletor
                    reply, used_model = await asyncio.to_thread(_invoke_llm_sync, prompt_senior, exec_cwd, provider, mode, camada)

            # Blindagem anti-resposta-incompleta: se o agente encerrou o turno esperando timer/notificação,
            # dispara 1 passe automático de consolidação síncrona para entregar resultado + próximo passo.
            if used_model != "erro" and not is_express_voice and _is_incomplete_waiting_reply(reply):
                await hub.emit(user_id, "programador", "working", "Consolidando resultado final (evitando espera ociosa)...")
                await hub.emit_step(user_id, job_id, "Engenheiro Sênior", "Consolidando entrega final e próximo passo...", "working")
                recovery_prompt = (
                    f"{prompt_senior}\n\n"
                    f"[RECUPERAÇÃO AUTOMÁTICA — RESPOSTA ANTERIOR INCOMPLETA]\n"
                    f"Sua saída anterior encerrou o turno aguardando timer/notificação assíncrona:\n"
                    f"---\n{reply[:1000]}\n---\n"
                    f"Neste ambiente NÃO existe notificação posterior após encerrar o turno.\n"
                    f"NÃO crie timers nem aguarde. Verifique imediatamente o estado real no disco/serviço de forma síncrona "
                    f"e entregue AGORA a resposta final completa no formato obrigatório (📌 **STATUS**, ✅ **ETAPAS / ENTREGUE**, "
                    f"➡️ **PRÓXIMO PASSO** e `---VOZ---`), sem monólogo de depuração."
                )
                rec_reply, rec_model = await asyncio.to_thread(_invoke_llm_sync, recovery_prompt, exec_cwd, provider, mode, camada)
                if rec_model != "erro" and rec_reply and not _is_incomplete_waiting_reply(rec_reply):
                    reply, used_model = rec_reply, rec_model
        finally:
            stop_hb.set()
            hb_task.cancel()
        dur = round(time.time() - t0, 1)
        await hub.emit(user_id, "programador", "done", f"Concluído ({used_model}, {dur}s)", {"model": used_model})
        await hub.emit_step(user_id, job_id, "Engenheiro Sênior", f"Execução concluída ({used_model}, {dur}s)", "done")

        # 5. Sandbox Worktree + Revisão Multi-IA em paralelo OU Guardião Pós-Edição direto
        await hub.emit(user_id, "guardiao", "working", "Conferindo sintaxe, testes e a revisão cruzada das IAs...")
        await hub.emit_step(user_id, job_id, "Guardião QA", "Conferindo sintaxe e a revisão cruzada das IAs...", "working")
        if wt_dir is not None and mode not in ("planejar", "orientar"):
            rev_wt = await asyncio.to_thread(sandbox.revisar_diff_paralelo, proj_dir, wt_dir, "auto", used_model)
            # Modo Turbo: máximo 1 ciclo de auto-correção para evitar cascata de 7+ min
            max_heal = 1
            heal_try = 0
            while rev_wt.get("diff_bytes", 0) > 0 and not rev_wt.get("aprovado") and heal_try < max_heal:
                heal_try += 1
                diag_t = (rev_wt.get("testes") or {}).get("saida", "")[-400:]
                diag_r = (rev_wt.get("revisao") or {}).get("resumo", "")[:400]
                await hub.emit(user_id, "programador", "working", f"Autocorreção na cópia isolada {heal_try}/{max_heal}...")
                await hub.emit_step(user_id, job_id, "Engenheiro Sênior", f"Autocorreção na cópia isolada {heal_try}/{max_heal}...", "working")
                fix_prompt = (
                    f"{prompt_senior}\n\n"
                    f"[AUTO-CORREÇÃO EM SANDBOX WORKTREE — TENTATIVA {heal_try}/{max_heal}]\n"
                    f"Testes ok={rev_wt.get('testes', {}).get('ok')}: {diag_t}\n"
                    f"Revisor ({rev_wt.get('revisor')}) ok={rev_wt.get('revisao', {}).get('ok')}: {diag_r}\n"
                    f"Corrija os problemas dentro de {wt_dir} e valide novamente."
                )
                reply, used_model = await asyncio.to_thread(_invoke_llm_sync, fix_prompt, wt_dir, provider, mode, camada)
                rev_wt = await asyncio.to_thread(sandbox.revisar_diff_paralelo, proj_dir, wt_dir, "auto", used_model)
                await hub.emit(user_id, "programador", "done", f"Correção na cópia isolada {heal_try}/{max_heal} concluída")

            app_wt: dict[str, Any] = {}
            nota_qa = ""
            if rev_wt.get("diff_bytes", 0) > 0:
                bloqueia_qa, nota_qa = await asyncio.to_thread(_avaliar_qa_da_copia, wt_dir)
                if bloqueia_qa:
                    rev_wt = {**rev_wt, "aprovado": False}   # nunca aplica código que falha nos testes
            if rev_wt.get("diff_bytes", 0) > 0:
                if rev_wt.get("aprovado"):
                    mid = job_id or f"studio-{int(time.time())}"
                    app_wt = await asyncio.to_thread(sandbox.aplicar_worktree, wt_dir, proj_dir, mid)
                    worktree_note = sandbox.resumo_revisao_worktree(rev_wt, app_wt)
                    await hub.emit(user_id, "guardiao", "done", f"Cópia isolada aprovada por {rev_wt.get('revisor')} e aplicada")
                    await hub.emit_step(user_id, job_id, "Guardião QA", "Cópia isolada aprovada e aplicada, com cópia de segurança", "done")
                else:
                    worktree_note = sandbox.resumo_revisao_worktree(rev_wt)
                    await hub.emit(user_id, "guardiao", "alert", "Junção bloqueada pela verificação de segurança")
                    await hub.emit_step(user_id, job_id, "Guardião QA", "Junção bloqueada — projeto preservado", "alert")
            else:
                await hub.emit(user_id, "guardiao", "done", "Cópia isolada sem alterações pendentes")
                await hub.emit_step(user_id, job_id, "Guardião QA", "Validado sem erros", "done")
            worktree_note += nota_qa
            worktree_meta = {
                "usado": True,
                "aprovado": bool(rev_wt.get("aprovado")),
                "revisor": rev_wt.get("revisor", ""),
                "diff_bytes": int(rev_wt.get("diff_bytes", 0)),
                "aplicados": len(app_wt.get("aplicados") or []),
                "bloqueados": len(app_wt.get("bloqueados") or []),
            }
        elif mode in ("planejar", "orientar"):
            await hub.emit(user_id, "guardiao", "done", "Orientação e plano conferidos")
            await hub.emit_step(user_id, job_id, "Guardião QA", "Revisão segura aprovada", "done")
        elif detected_proj and proj_dir.is_dir():
            val = guardiao.validar_projeto_pos_edicao(proj_dir, auto_rollback=True)
            if not val.get("ok"):
                rb = ", ".join(val.get("rolled_back") or []) or "nenhum"
                alerta_guardiao = f"\n\n• **Guardião QA:** Erro de sintaxe revertido automaticamente ({rb})."
                await hub.emit(user_id, "guardiao", "alert", f"Alteração desfeita em {rb} para proteger o projeto!")
                await hub.emit_step(user_id, job_id, "Guardião QA", f"Alteração desfeita por segurança em {rb}", "alert")
            else:
                max_heal = 3 if mode == "work" else 1
                qa_badge = await asyncio.to_thread(_run_independent_qa, proj_dir)
                heal_try = 0
                while "⚠️" in qa_badge and heal_try < max_heal:
                    heal_try += 1
                    await hub.emit(user_id, "programador", "working", f"Auto-correção {heal_try}/{max_heal}...")
                    await hub.emit_step(user_id, job_id, "Engenheiro Sênior", f"Auto-correção {heal_try}/{max_heal} após QA...", "working")
                    fix_prompt = (
                        f"{prompt_senior}\n\n"
                        f"[AUTO-CORREÇÃO OBRIGATÓRIA EM SANDBOX — TENTATIVA {heal_try}/{max_heal}]\n"
                        f"A validação independente falhou com:\n{qa_badge}\n"
                        f"Corrija o erro agora, valide novamente e entregue apenas o resultado 100% funcional."
                    )
                    reply, used_model = await asyncio.to_thread(_invoke_llm_sync, fix_prompt, ws_root, provider, mode, camada)
                    qa_badge = await asyncio.to_thread(_run_independent_qa, proj_dir)
                    await hub.emit(user_id, "programador", "done", f"Auto-correção {heal_try}/{max_heal} concluída")
                    await hub.emit_step(user_id, job_id, "Engenheiro Sênior", f"Correção {heal_try}/{max_heal} aplicada", "done")
                await hub.emit(user_id, "guardiao", "done", "Sintaxe e testes conferidos")
                await hub.emit_step(user_id, job_id, "Guardião QA", "Validado sem erros", "done")
        else:
            await hub.emit(user_id, "guardiao", "done", "Verificação concluída")
            await hub.emit_step(user_id, job_id, "Guardião QA", "Validado sem erros", "done")
    finally:
        if wt_dir is not None:
            await asyncio.to_thread(sandbox.remover_worktree, proj_dir, wt_dir)

    # 6. Mentalista (telemetria) + AI Selector (ledger de custo unificado)
    await hub.emit(user_id, "mentalista", "working", "Registrando aprendizado...")
    try:
        tier_real = provedores.model_to_tier(used_model) if used_model != "erro" else str(camada)
        if used_model != "erro":
            if not _fatias_registradas:
                seletor.registrar(tier_real, sel.estimativa)
        mentalista.registrar_execucao(intencao, tier_real, used_model, used_model != "erro", 1, dur)
    except Exception:
        _log.warning("Falha ignorada em _run_fast_http", exc_info=True)
    await hub.emit(user_id, "mentalista", "done", "Memória atualizada!")

    # Botões guiados: tira o bloco ---OPCOES--- do texto e entrega as opções para a tela
    reply, options = guided.extract_options(reply)
    if not options:
        options = guided.default_options(intencao, used_model == "erro", mode)

    voice_summary = ""
    if "---VOZ---" in reply:
        text_part, voice_part = reply.split("---VOZ---", 1)
        reply = text_part.strip()
        voice_summary = voice_part.strip()

    svc_note = ""
    if detected_proj and proj_dir.is_dir() and mode not in ("planejar", "orientar"):
        await hub.emit(user_id, "atualizador", "working", f"Atualizando serviço e ambiente de {detected_proj}...")
        await hub.emit_step(user_id, job_id, "Publicador", f"Atualizando {detected_proj} no ar...", "working")
        svc_note = await asyncio.to_thread(_auto_restart_project_service, detected_proj)
        cfg = PROJECT_APP_CONFIG.get(detected_proj, {})
        target_url = cfg.get("url", "")
        await hub.emit_app_updated(user_id, detected_proj, target_url)
        await hub.emit(user_id, "atualizador", "done", f"{detected_proj} atualizado no ar")
        await hub.emit_step(user_id, job_id, "Publicador", f"{detected_proj} atualizado no ar", "done")

    await hub.emit_step(user_id, job_id, "Assessor", "Entrega final pronta", "done")

    approvals_out: list[dict[str, Any]] = []
    approval_note = ""
    _negadas = cli_session.DENIALS.get() or []
    if _negadas:
        _decisoes = [permissions.classificar(str(d.get("tool_name") or ""), d.get("tool_input"), str(proj_dir)) for d in _negadas]
        approvals_out = await asyncio.to_thread(APPROVALS.create_many, user_id, detected_proj, job_id, _decisoes, str(proj_dir))
        _pend = sum(1 for a in approvals_out if a["can_approve"])
        approval_note = (
            f"\n\n⏸️ **Preciso da sua aprovação** para {_pend} ação(ões): veja os cartões abaixo."
            if _pend else "\n\n🚫 O agente tentou algo que a política bloqueia por segurança: veja o cartão abaixo."
        )

    final_reply = sem_emoji(reply + alerta_guardiao + qa_badge + worktree_note + svc_note + approval_note)
    action, reason = _evaluate_context_hygiene(user_id, detected_proj, texto, final_reply, mode)

    if action == "clear":
        await hub.emit(user_id, "mentalista", "working", f"Fim de etapa detectado ({reason}): criando ponto de salvamento (histórico preservado)...")
        await hub.emit_step(user_id, job_id, "Mentalista", f"Criando ponto de salvamento ({reason})...", "working")
        cp_note = await asyncio.to_thread(_auto_checkpoint, proj_dir, detected_proj) if detected_proj else ""
        # NÃO apagar o arquivo de histórico visível do Chat de Programação — manter todas as tarefas visíveis para acompanhamento
        extra = f" {cp_note}" if cp_note else ""
        if _detalhado:
            final_reply += f"\n\n🧹 **Higiene Automática (Mentalista):** Ponto de salvamento criado após o fim da etapa (histórico preservado no chat).{extra}"
        _append_history(user_id, detected_proj, "bot", final_reply, f"{dur}s • {used_model}")
        await hub.emit(user_id, "mentalista", "done", "Ponto de salvamento criado e histórico preservado ✅")
        await hub.emit_step(user_id, job_id, "Mentalista", "Ponto de salvamento criado (histórico preservado)", "done")
        await hub.emit_context_action(user_id, detected_proj, "compact", {"reason": reason, "checkpoint": cp_note})
    elif action == "compact":
        await hub.emit(user_id, "mentalista", "working", f"Contexto acumulado ({reason}): compactando histórico...")
        await hub.emit_step(user_id, job_id, "Mentalista", f"Compactando histórico ({reason})...", "working")
        _append_history(user_id, detected_proj, "bot", final_reply, f"{dur}s • {used_model}")
        comp_res = _compact_history(user_id, detected_proj)
        if comp_res.get("compacted") and _detalhado:
            final_reply += (
                f"\n\n📦 **Otimização Automática (Mentalista):** Histórico anterior sintetizado e compactado "
                f"({comp_res.get('saved', 0)} msgs condensadas) para economia de cota e foco na tarefa."
            )
            h_msgs = _load_history(user_id, detected_proj)
            if h_msgs and h_msgs[-1].get("who") == "bot":
                h_msgs[-1]["text"] = final_reply
                _history_file(user_id, detected_proj).write_text(json.dumps(h_msgs, ensure_ascii=False, indent=2), encoding="utf-8")
        await hub.emit(user_id, "mentalista", "done", "Contexto compactado com sucesso ✅")
        await hub.emit_step(user_id, job_id, "Mentalista", "Contexto compactado com sucesso", "done")
        await hub.emit_context_action(user_id, detected_proj, "compact", comp_res)
    else:
        _append_history(user_id, detected_proj, "bot", final_reply, f"{dur}s • {used_model}")
    asyncio.create_task(_delayed_idle(user_id))
    return {"reply": final_reply, "voice_text": voice_summary or reply, "model": used_model, "tier": camada, "intent": intencao, "duration": dur, "project": detected_proj, "mode": mode, "worktree": worktree_meta, "options": options, "approvals": approvals_out}


import sqlite3

JOBS_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "jobs.db"
CHAT_JOB_TASKS: dict[str, asyncio.Task] = {}


def _jobs_db_conn() -> sqlite3.Connection:
    JOBS_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(JOBS_DB_PATH), timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _jobs_db_init() -> None:
    try:
        with _jobs_db_conn() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_jobs (
                    job_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    project TEXT DEFAULT '',
                    message TEXT DEFAULT '',
                    status TEXT NOT NULL,
                    step_label TEXT DEFAULT '',
                    result_json TEXT,
                    error TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            # Jobs de um processo anterior que ficaram 'running' viram 'interrupted'
            cur = conn.execute(
                "UPDATE chat_jobs SET status='error', error='Serviço reiniciado durante a tarefa.', updated_at=? WHERE status='running'",
                (time.time(),),
            )
            if cur.rowcount:
                _log.warning("%d tarefa(s) estavam em andamento no reinício e foram marcadas como interrompidas.", cur.rowcount)
    except Exception:
        _log.warning("Falha ignorada em _jobs_db_init", exc_info=True)


def _job_db_upsert(job_id: str, user_id: str, project: str, message: str, status: str, step_label: str = "", result: dict | None = None, error: str | None = None, created_at: float | None = None) -> None:
    now = time.time()
    try:
        with _jobs_db_conn() as conn:
            conn.execute(
                """
                INSERT INTO chat_jobs (job_id, user_id, project, message, status, step_label, result_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status,
                    step_label=CASE WHEN excluded.step_label != '' THEN excluded.step_label ELSE chat_jobs.step_label END,
                    result_json=COALESCE(excluded.result_json, chat_jobs.result_json),
                    error=COALESCE(excluded.error, chat_jobs.error),
                    updated_at=excluded.updated_at
                """,
                (
                    job_id,
                    user_id,
                    project,
                    message[:500],
                    status,
                    step_label[:200],
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    error,
                    created_at or now,
                    now,
                ),
            )
    except Exception:
        _log.warning("Falha ignorada em _job_db_upsert", exc_info=True)


def _job_db_get(job_id: str) -> dict | None:
    try:
        with _jobs_db_conn() as conn:
            row = conn.execute("SELECT * FROM chat_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return None
            return {
                "job_id": row["job_id"],
                "user_id": row["user_id"],
                "project": row["project"],
                "message": row["message"],
                "status": row["status"],
                "step_label": row["step_label"] or "",
                "result": json.loads(row["result_json"]) if row["result_json"] else None,
                "error": row["error"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
    except Exception as _exc:
        _log.warning("Falha tratada em _job_db_get: %r", _exc)
        _log.debug("Detalhe da falha em _job_db_get", exc_info=True)
        return None


def _job_db_active(user_id: str) -> dict | None:
    try:
        with _jobs_db_conn() as conn:
            row = conn.execute(
                "SELECT * FROM chat_jobs WHERE user_id = ? AND status = 'running' ORDER BY created_at DESC LIMIT 1",
                (user_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "job_id": row["job_id"],
                "project": row["project"],
                "message": row["message"],
                "status": row["status"],
                "step_label": row["step_label"] or "Executando tarefa...",
                "created_at": row["created_at"],
            }
    except Exception as _exc:
        _log.warning("Falha tratada em _job_db_active: %r", _exc)
        _log.debug("Detalhe da falha em _job_db_active", exc_info=True)
        return None


_jobs_db_init()


PROJECT_LOCKS: dict[str, asyncio.Lock] = {}
JOB_HEARTBEAT_SECS = float(os.environ.get("STUDIO_JOB_HEARTBEAT_SECS", "15"))


def _project_lock(project: str) -> asyncio.Lock:
    """Mutex por projeto: impede dois jobs simultâneos no mesmo repositório (conflitos de worktree/merge)."""
    key = project or "_global"
    lock = PROJECT_LOCKS.get(key)
    if lock is None:
        lock = PROJECT_LOCKS[key] = asyncio.Lock()
    return lock


async def _run_with_project_lock(project: str, coro_factory, on_queued=None, on_acquired=None):
    """Executa coro_factory sob mutex por projeto.
    Se a task chamadora for cancelada enquanto uma thread/operação interna (ex.: asyncio.to_thread)
    ainda roda, mantém o mutex retido até a execução interna concluir de fato, impedindo que o
    próximo job altere o mesmo repositório em paralelo.
    """
    lock = _project_lock(project)
    if lock.locked() and on_queued is not None:
        on_queued()
    await lock.acquire()
    inner_task: asyncio.Task | None = None
    handed_off = False
    try:
        if on_acquired is not None:
            on_acquired()
        inner_task = asyncio.create_task(coro_factory())
        return await asyncio.shield(inner_task)
    except asyncio.CancelledError:
        if inner_task is not None and not inner_task.done():
            handed_off = True

            def _release_after_inner(t: asyncio.Task) -> None:
                try:
                    t.exception()
                except (asyncio.CancelledError, Exception):
                    pass
                try:
                    lock.release()
                except RuntimeError:
                    pass

            inner_task.add_done_callback(_release_after_inner)
        elif inner_task is not None and inner_task.done():
            try:
                inner_task.exception()
            except (asyncio.CancelledError, Exception):
                pass
        raise
    finally:
        if not handed_off:
            lock.release()


async def _job_heartbeat(job_id: str, user_id: str, req_message: str) -> None:
    """Atualiza updated_at/step_label em data/jobs.db enquanto o job roda (progresso real)."""
    started = time.time()
    while True:
        await asyncio.sleep(JOB_HEARTBEAT_SECS)
        j = CHAT_JOBS.get(job_id)
        if not j or j.get("status") != "running":
            return
        label = j.get("step_label") or "Executando tarefa..."
        _job_db_upsert(job_id, user_id, j.get("project", ""), req_message, "running", label, created_at=j.get("created_at"))
        j["heartbeat_at"] = time.time()
        j["elapsed_secs"] = int(time.time() - started)


async def _run_qa_seal(job_id: str, project: str) -> None:
    """Selo de Qualidade: teste real ao final do job; QA_OK só se o teste passar (nunca derruba o job)."""
    if os.environ.get("ASSESSOR_QA_SEAL_DISABLE") == "1":
        return
    try:
        from app import qa_seal
        await asyncio.to_thread(qa_seal.run_and_record, job_id, project, JOBS_DB_PATH)
    except Exception:
        _log.warning("Falha ignorada em _run_qa_seal", exc_info=True)


async def _run_chat_job(job_id: str, req: ChatReq, user_id: str) -> None:
    hb: asyncio.Task | None = None
    try:
        proj = CHAT_JOBS.get(job_id, {}).get("project", "")
        hb = asyncio.create_task(_job_heartbeat(job_id, user_id, req.message))

        def _mark_queued() -> None:
            qlabel = f"Na fila: aguardando outra tarefa em {proj or 'projeto'} terminar..."
            CHAT_JOBS[job_id]["step_label"] = qlabel
            _job_db_upsert(job_id, user_id, proj, req.message, "running", qlabel, created_at=CHAT_JOBS[job_id].get("created_at"))

        def _mark_running() -> None:
            CHAT_JOBS[job_id]["step_label"] = "Executando agora..."

        if _precisa_fila(req):
            result = await _run_with_project_lock(
                proj,
                lambda: _process_chat_pipeline(req, user_id, job_id=job_id),
                on_queued=_mark_queued,
                on_acquired=_mark_running,
            )
        else:   # conversa e consulta não alteram arquivos: não esperam a obra que estiver rodando
            _mark_running()
            result = await _process_chat_pipeline(req, user_id, job_id=job_id)
        CHAT_JOBS[job_id].update({"status": "done", "result": result, "finished_at": time.time(), "step_label": "Concluído"})
        _job_db_upsert(job_id, user_id, CHAT_JOBS[job_id].get("project", ""), req.message, "done", "Concluído", result=result, created_at=CHAT_JOBS[job_id].get("created_at"))
        await hub.emit_chat_result(user_id, job_id, result)
        await _run_qa_seal(job_id, proj)
    except asyncio.CancelledError:
        err = "Tarefa cancelada pelo usuário."
        if job_id in CHAT_JOBS:
            CHAT_JOBS[job_id].update({"status": "cancelled", "error": err, "finished_at": time.time()})
            _job_db_upsert(job_id, user_id, CHAT_JOBS[job_id].get("project", ""), req.message, "cancelled", "Cancelada", error=err, created_at=CHAT_JOBS[job_id].get("created_at"))
        await hub.emit_chat_error(user_id, job_id, err)
    except Exception as exc:
        _log.warning("Falha tratada em _mark_running: %r", exc)
        _log.debug("Detalhe da falha em _mark_running", exc_info=True)
        err = f"Erro interno ao processar pedido: {str(exc)[:240]}"
        CHAT_JOBS[job_id].update({"status": "error", "error": err, "finished_at": time.time()})
        _job_db_upsert(job_id, user_id, CHAT_JOBS[job_id].get("project", ""), req.message, "error", "Erro", error=err, created_at=CHAT_JOBS[job_id].get("created_at"))
        await hub.emit_chat_error(user_id, job_id, err)
    finally:
        if hb:
            hb.cancel()
        CHAT_JOB_TASKS.pop(job_id, None)


def _prune_old_jobs() -> None:
    now = time.time()
    stale = [jid for jid, j in CHAT_JOBS.items() if now - j.get("created_at", now) > 1800]
    for jid in stale:
        CHAT_JOBS.pop(jid, None)


def _estimate_task_eta(texto: str, project: str = "") -> tuple[str, int]:
    """Calcula estimativa calibrada (label, segundos) por tipo de tarefa, projeto e histórico real."""
    low = (texto or "").lower().strip()
    q_starts = ("qual ", "quais ", "como ", "o que ", "onde ", "quando ", "por que ", "porque ", "me explica")
    approvals = ("autorizado", "autorizo", "aprovado", "aprovo", "pode rodar", "pode fazer", "pode executar", "fatia ", "etapa ")
    if (low.endswith("?") or any(low.startswith(q) for q in q_starts)) and not any(a in low for a in approvals):
        return "~2–5s", 4
    if any(w in low for w in ("planej", "plano", "mapear", "estrateg", "ideia", "resumo", "avali")):
        return "~5–15s", 10
    if any(w in low for w in ("cor ", "ícone", "icone", "texto", "botão", "botao", "link", "ajuste", "alinhar", "css", "fonte")) and len(low) < 120:
        return "~25–50s", 38
    # Peso base por porte do projeto (repos grandes levam mais contexto/testes)
    proj_weights = {
        "Assessor-Studio": 1.0,
        "Assessor-Programacao": 1.15,
        "Agiliza-AI": 1.2,
        "Pulpito-IASD": 1.0,
        "pixcard": 1.25,
    }
    mult = proj_weights.get(project or "", 1.0)
    est = int(120 * mult)
    try:
        stats = mentalista.taxa_acerto(limite_dias=7)
        lats = [float(v.get("latencia_media", 0)) for k, v in stats.items() if k in ("neon", "flash", "claude") and v.get("total", 0) >= 2 and v.get("latencia_media", 0) >= 15]
        if lats:
            est = int(max(45, min(260, (sum(lats) / len(lats)) * mult)))
    except Exception:
        _log.warning("Falha ignorada em _estimate_task_eta", exc_info=True)
    low_m = max(1, int(est // 60))
    high_m = max(low_m + 1, int((est * 1.35) // 60) + 1)
    return f"~{low_m}–{high_m} min", est


def _start_async_chat_job(req: ChatReq, user_id: str, detected_proj: str, texto: str) -> tuple[str, str, int]:
    """Cria e dispara um job de chat em segundo plano (usado pelo chat e pela Fábrica Noturna)."""
    _prune_old_jobs()
    job_id = secrets.token_hex(6)
    eta_label, eta_secs = _estimate_task_eta(texto, detected_proj)
    now = time.time()
    CHAT_JOBS[job_id] = {
        "status": "running",
        "user_id": user_id,
        "project": detected_proj,
        "step_label": f"Entendi seu pedido — executando agora ({eta_label})...",
        "eta_label": eta_label,
        "eta_secs": eta_secs,
        "created_at": now,
        "result": None,
        "error": None,
    }
    _job_db_upsert(job_id, user_id, detected_proj, texto, "running", f"Entendi seu pedido — executando agora ({eta_label})...", created_at=now)
    CHAT_JOB_TASKS[job_id] = asyncio.create_task(_run_chat_job(job_id, req, user_id))
    return job_id, eta_label, eta_secs


@app.post("/api/chat")
async def chat(req: ChatReq, user_id: str = Depends(get_current_user)) -> dict:
    texto = req.message.strip()
    if not texto:
        raise HTTPException(status_code=400, detail="Mensagem vazia")
    ws_root = USERS[user_id]["workspace"]
    detected_proj = _auto_detect_project(texto, ws_root, req.project)
    if req.async_mode:
        job_id, eta_label, eta_secs = _start_async_chat_job(req, user_id, detected_proj, texto)
        return {"ok": True, "async": True, "job_id": job_id, "project": detected_proj, "eta_label": eta_label, "eta_secs": eta_secs}
    return await _run_with_project_lock(
        detected_proj,
        lambda: _process_chat_pipeline(req, user_id),
    )


# ---------- Fábrica Noturna: executor (desligado por padrão) ----------
NIGHT_TASK: asyncio.Task | None = None


def _night_job_alive(job_id: str) -> bool:
    return bool(job_id) and CHAT_JOBS.get(job_id, {}).get("status") == "running"


async def _night_factory_tick() -> None:
    from app import night_factory as nf
    from app import qa_seal

    for it in nf.items_with_status("executando"):
        jid = it.get("job_id") or ""
        if _night_job_alive(jid):
            return  # uma tarefa por vez
        job = CHAT_JOBS.get(jid) or _job_db_get(jid) or {}
        st = job.get("status")
        if st == "done":
            seal = await asyncio.to_thread(qa_seal.get_seal, jid, JOBS_DB_PATH)
            nf.update_item(it["id"], status="feito", qa=(seal or {}).get("status", "sem_selo"), finished_at=int(time.time()))
            _log.info("Fábrica Noturna: '%s' concluída (QA=%s).", it.get("title"), (seal or {}).get("status"))
        else:
            nf.update_item(it["id"], status="erro", error=str(job.get("error") or "job não concluiu")[:200], finished_at=int(time.time()))
            _log.warning("Fábrica Noturna: '%s' terminou com erro: %s", it.get("title"), job.get("error"))
    if not nf.in_window(nf.local_hour()):
        return
    item = nf.claim_next()
    if item is None:
        return
    admin_ws = USERS["admin"]["workspace"]
    proj = _auto_detect_project(item["prompt"], admin_ws, item["project"])
    if not (admin_ws / proj).is_dir():
        nf.update_item(item["id"], status="erro", error=f"projeto '{item['project']}' não encontrado", finished_at=int(time.time()))
        _log.warning("Fábrica Noturna: projeto '%s' não encontrado.", item["project"])
        return
    req = ChatReq(message=item["prompt"], project=proj, async_mode=True)
    job_id, _, _ = _start_async_chat_job(req, "admin", proj, item["prompt"])
    nf.update_item(item["id"], job_id=job_id)
    _log.info("Fábrica Noturna: iniciou '%s' em %s (job %s).", item.get("title"), proj, job_id)


async def _night_factory_loop() -> None:
    from app import night_factory as nf

    nf.recover_interrupted(lambda jid: _night_job_alive(jid) or (_job_db_get(jid) or {}).get("status") == "done")
    while True:
        await asyncio.sleep(60)
        try:
            await _night_factory_tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            _log.error("Fábrica Noturna: falha no ciclo (segue no próximo).", exc_info=True)


@app.on_event("startup")
async def _start_night_factory() -> None:
    global NIGHT_TASK
    from app import night_factory as nf

    if nf.enabled():
        NIGHT_TASK = asyncio.create_task(_night_factory_loop())
        _log.info("Fábrica Noturna ATIVA (janela %02dh–%02dh, fuso %s).", nf.WINDOW_START, nf.WINDOW_END, nf.TZ_NAME)
    else:
        _log.info("Fábrica Noturna desligada (defina STUDIO_NIGHT_FACTORY=1 para ativar).")



@app.get("/api/chat/active")
async def get_active_chat_job(user_id: str = Depends(get_current_user)) -> dict:
    for jid, j in reversed(list(CHAT_JOBS.items())):
        if j.get("user_id") == user_id and j.get("status") == "running":
            return {"active": True, "job_id": jid, "project": j.get("project", ""), "step_label": j.get("step_label", "Executando..."), "created_at": j.get("created_at", time.time()), "steps": j.get("steps", [])}
    db_active = _job_db_active(user_id)
    if db_active:
        return {"active": True, **db_active}
    return {"active": False}


@app.post("/api/chat/job/{job_id}/cancel")
async def cancel_chat_job(job_id: str, user_id: str = Depends(get_current_user)) -> dict:
    job = CHAT_JOBS.get(job_id) or _job_db_get(job_id)
    if not job or job.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Job não encontrado")
    task = CHAT_JOB_TASKS.get(job_id)
    if task and not task.done():
        task.cancel()
    return {"ok": True, "job_id": job_id, "status": "cancelling"}


@app.get("/api/chat/job/{job_id}")
async def get_chat_job(job_id: str, user_id: str = Depends(get_current_user)) -> dict:
    job = CHAT_JOBS.get(job_id) or _job_db_get(job_id)
    if not job or job.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Job não encontrado")
    return {
        "job_id": job_id,
        "status": job["status"],
        "project": job.get("project", ""),
        "step_label": job.get("step_label", ""),
        "created_at": job.get("created_at"),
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
    except Exception as _exc:
        _log.debug("Falha tratada em _is_app_online: %r", _exc)
        _log.debug("Detalhe da falha em _is_app_online", exc_info=True)
        return False


def _smoke_test_http(project: str) -> tuple[bool, str]:
    """Valida com requisição HTTP real se o app respondeu após o restart."""
    cfg = PROJECT_APP_CONFIG.get(project)
    if not cfg:
        return True, ""
    host = cfg.get("local_host", "127.0.0.1")
    port = int(cfg.get("local_port", 0))
    if not port:
        return True, ""
    import urllib.request
    url = f"http://{host}:{port}/"
    for _ in range(3):
        try:
            with urllib.request.urlopen(url, timeout=2.5) as resp:
                code = getattr(resp, "status", 200)
                if 200 <= code < 400:
                    return True, f"HTTP {code} OK"
        except Exception as _exc:
            _log.debug("Falha tratada em _smoke_test_http: %r", _exc)
            _log.debug("Detalhe da falha em _smoke_test_http", exc_info=True)
            time.sleep(0.8)
    return False, "sem resposta HTTP após reinício"


def _auto_restart_project_service(project: str) -> str:
    """Reinicia automaticamente o serviço do app e valida com smoke test HTTP real."""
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
                time.sleep(1.2)
                ok_http, det = _smoke_test_http(project)
                if ok_http:
                    return f"\n\n⚡ **Serviço atualizado e validado:** `{svc}` no ar ({det or 'OK'})."
                return f"\n\n⚠️ `{svc}` reiniciado, mas smoke test falhou ({det})."
            return f"\n\n⚠️ Não consegui reiniciar `{svc}`: {(r.stderr or '').strip()[:120]}"
        except Exception as exc:
            _log.warning("Falha tratada em _auto_restart_project_service: %r", exc)
            _log.debug("Detalhe da falha em _auto_restart_project_service", exc_info=True)
            return f"\n\n⚠️ Falha ao reiniciar `{svc}`: {str(exc)[:120]}"
    elif project == "Assessor-Studio":
        try:
            subprocess.Popen(
                ["bash", "-c", "sleep 2 && sudo systemctl restart assessor-studio.service"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return "\n\n⚡ **Reinício seguro agendado:** `assessor-studio` será atualizado automaticamente em 2s após esta entrega."
        except Exception:
            _log.warning("Falha ignorada em _auto_restart_project_service", exc_info=True)
    elif project == "pixcard":
        try:
            r = subprocess.run(["docker", "restart", "pixcard-web-1"], capture_output=True, text=True, timeout=15)
            if r.returncode == 0:
                time.sleep(1.2)
                ok_http, det = _smoke_test_http(project)
                if ok_http:
                    return f"\n\n⚡ **Contêiner atualizado e validado:** `pixcard-web-1` no ar ({det or 'OK'})."
                return f"\n\n⚠️ `pixcard-web-1` reiniciado, mas smoke test falhou ({det})."
        except Exception:
            _log.warning("Falha ignorada em _auto_restart_project_service", exc_info=True)
    return ""


_score_to_level = evolution.score_to_level


def _agents_dir() -> Path:
    d = Path(__file__).resolve().parent.parent / "agents"
    d.mkdir(parents=True, exist_ok=True)
    return d


app.include_router(create_evolution_router(get_current_user, _agents_dir, JOBS_DB_PATH))

APPROVALS = approvals.ApprovalStore(JOBS_DB_PATH)


def _approval_follow_up(user_id: str, project: str, message: str, approval_id: str) -> tuple[str, str, int]:
    """Inicia a tarefa de continuação depois que o pastor aprova um cartão (libera só aquele comando, uma vez)."""
    req = ChatReq(message=message, project=project, async_mode=True, approval_id=approval_id)
    detected = _auto_detect_project(message, USERS[user_id]["workspace"], project)
    return _start_async_chat_job(req, user_id, detected, message)


app.include_router(create_approvals_router(get_current_user, APPROVALS, _approval_follow_up))


def _hr_memory_path() -> Path:
    return _agents_dir() / "hr_memory.json"


def _load_hr_memory(user_id: str) -> list[dict[str, Any]]:
    fp = _hr_memory_path()
    if not fp.is_file():
        return []
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
        items = data.get(user_id, []) if isinstance(data, dict) else []
        return items if isinstance(items, list) else []
    except Exception as _exc:
        _log.warning("Falha tratada em _load_hr_memory: %r", _exc)
        _log.debug("Detalhe da falha em _load_hr_memory", exc_info=True)
        return []


def _append_hr_memory(user_id: str, note: str, tag: str = "conversa") -> None:
    fp = _hr_memory_path()
    data: dict[str, Any] = {}
    if fp.is_file():
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except Exception as _exc:
            _log.warning("Falha tratada em _append_hr_memory: %r", _exc)
            _log.debug("Detalhe da falha em _append_hr_memory", exc_info=True)
            data = {}
    items = data.get(user_id, [])
    if not isinstance(items, list):
        items = []
    nota = note.strip()[:260]
    if any(i.get("tag") == tag and i.get("note") == nota for i in items):
        return  # mesma anotação já registrada: não duplicar
    items.append(
        {
            "ts": time.strftime("%d/%m %H:%M UTC", time.gmtime()),
            "tag": tag,
            "note": nota,
        }
    )
    data[user_id] = items[-30:]
    fp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@app.post("/api/agents/hr/chat")
async def agents_hr_chat(req: dict[str, Any], user_id: str = Depends(get_current_user)) -> dict:
    """Chat consultivo com o Head de RH & Talentos IA para refinar ideias e desenhar/contratar novos agentes."""
    msg = str(req.get("message") or "").strip()
    attachments = req.get("attachments") if isinstance(req.get("attachments"), list) else []
    if not msg and not attachments:
        raise HTTPException(status_code=400, detail="Mensagem vazia")
    if not msg:
        msg = "Analise os arquivos/mídias anexados como referência visual e funcional."
    history = req.get("history") if isinstance(req.get("history"), list) else []

    reg_path = _agents_dir() / "registry.json"
    agents: list[dict[str, Any]] = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.is_file() else []
    roster_lines = [
        f"- {a.get('name')} ({a.get('role')} | Área: {a.get('area')} | Nível: {a.get('level')} | Skills: {', '.join(a.get('skills') or [])})"
        for a in agents
    ]
    hist_lines = [
        f"{'Usuário' if h.get('who') == 'user' else 'RH de Agentes'}: {str(h.get('text') or '')[:500]}"
        for h in history[-8:]
    ]

    # Visão global da empresa: lê fluxo recente de tarefas e alertas QA em todos os projetos
    company_flow_lines: list[str] = []
    try:
        with _jobs_db_conn() as conn:
            rows = conn.execute(
                "SELECT project, status, message FROM chat_jobs ORDER BY updated_at DESC LIMIT 12"
            ).fetchall()
            for r in rows:
                p_lbl = r["project"] or "Geral"
                company_flow_lines.append(f"- [{p_lbl}] ({r['status']}): {str(r['message'] or '')[:110]}")
    except Exception:
        _log.warning("Falha ignorada em agents_hr_chat", exc_info=True)
    company_flow_txt = (
        "[FLUXO RECENTE DA EMPRESA — VISÃO GLOBAL RH + GUARDIÃO QA]\n"
        + "\n".join(company_flow_lines)
        + "\n\n"
        if company_flow_lines
        else ""
    )

    hr_mem = _load_hr_memory(user_id)
    hr_mem_txt = (
        "[CÉREBRO / MEMÓRIA PERMANENTE DO RH — PRESERVADA MESMO APÓS LIMPAR O CHAT]\n"
        + "\n".join(f"- ({m.get('ts')}) [{m.get('tag')}]: {m.get('note')}" for m in hr_mem[-15:])
        + "\n\n"
        if hr_mem
        else ""
    )

    hr_prompt = (
        "[HEAD DE RH & TALENTOS IA — CONNECT / DIREÇÃO GERAL + PARCERIA GUARDIÃO QA]\n"
        "Você é o Head de RH especialista em criar, planejar e contratar agentes de IA de nível Big Tech.\n"
        "Você faz parte da Direção Geral e trabalha junto com o Guardião QA (Controle de Qualidade) observando o fluxo diário de TODAS as áreas e projetos da empresa.\n"
        "SEU PAPEL:\n"
        "1. Analise o time atual e o fluxo recente da empresa abaixo para identificar gargalos, necessidades transversais ou se JÁ EXISTE um agente capaz de atender a ideia.\n"
        "2. Ajude o usuário a refinar a ideia com precisão (estilo visual, cores, ícones, animações interativas, arquitetura, automações, nome e cargo).\n"
        "3. Seja objetivo, estruturado em bullets curtos (estilo Telegram/mobile) e faça no máximo 2 perguntas cirúrgicas se faltar algum detalhe de gosto pessoal.\n"
        "4. Sempre que já houver clareza suficiente para propor um novo agente, inclua ao final EXATAMENTE um bloco:\n"
        "```agent_blueprint\n"
        "{\"id\":\"slug-unico\",\"name\":\"Nome do Agente\",\"role\":\"Cargo curto\",\"area\":\"Direção Geral ou nome-do-projeto\","
        "\"level\":\"Pleno ou Sênior\",\"level_score\":86,\"avatar_bg\":\"linear-gradient(135deg,#0284c7,#0f172a)\","
        "\"avatar_initials\":\"NA\",\"summary\":\"Resumo objetivo em 1-2 frases\","
        "\"skills\":[\"Skill 1\",\"Skill 2\",\"Skill 3\"],\"tools_models\":[\"Ferramenta/Modelo 1\",\"Ferramenta 2\"],"
        "\"projects\":[\"Projeto 1\"]}\n"
        "```\n"
        "NUNCA crie timers nem aguarde notificações. Responda de forma síncrona.\n\n"
        f"[TIME ATUAL ({len(agents)} agentes)]\n" + "\n".join(roster_lines) + "\n\n"
        + company_flow_txt
        + hr_mem_txt
        + ("[HISTÓRICO RECENTE DO RH]\n" + "\n".join(hist_lines) + "\n\n" if hist_lines else "")
        + f"[IDEIA / PEDIDO DO USUÁRIO]\n{msg}"
    )

    ws_root = USERS[user_id]["workspace"]
    raw_reply, used_model = "", ""

    # Via expressa HTTP (~1-2s) para conversa fluida com o RH de Agentes (suporta visão de fotos e keyframes de vídeos)
    if OPENAI_API_KEY:
        def _run_hr_fast_http() -> tuple[str, str]:
            try:
                import base64
                from openai import OpenAI

                client = OpenAI(api_key=OPENAI_API_KEY, timeout=30.0)
                user_content: list[dict[str, Any]] = [{"type": "text", "text": msg}]
                extra_notes: list[str] = []

                for raw_p in attachments[:4]:
                    p = Path(str(raw_p))
                    if not p.is_file():
                        continue
                    ext = p.suffix.lower()
                    mb = round(p.stat().st_size / (1024 * 1024), 2)
                    if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"} and p.stat().st_size <= 15 * 1024 * 1024:
                        mime = "image/jpeg" if ext in {".jpg", ".jpeg"} else f"image/{ext.lstrip('.')}"
                        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                        user_content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": "low"}})
                        extra_notes.append(f"Imagem anexada: {p.name} ({mb} MB)")
                    elif ext in {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}:
                        extra_notes.append(f"Vídeo de referência anexado: {p.name} ({mb} MB)")
                        tmp_frame = Path(tempfile.gettempdir()) / f"hr_frame_{int(time.time()*1000)}.jpg"
                        try:
                            r_ff = subprocess.run(
                                ["ffmpeg", "-y", "-ss", "00:00:01", "-i", str(p), "-vframes", "1", "-vf", "scale=720:-1", str(tmp_frame)],
                                capture_output=True,
                                timeout=12,
                            )
                            if r_ff.returncode == 0 and tmp_frame.is_file() and tmp_frame.stat().st_size > 0:
                                b64 = base64.b64encode(tmp_frame.read_bytes()).decode("ascii")
                                user_content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "low"}})
                        except Exception:
                            _log.warning("Falha ignorada em _run_hr_fast_http", exc_info=True)
                        finally:
                            tmp_frame.unlink(missing_ok=True)
                    else:
                        snippet = ""
                        if ext in {".txt", ".md", ".json", ".py", ".js", ".ts", ".html", ".css", ".csv"}:
                            try:
                                snippet = p.read_text(encoding="utf-8", errors="ignore")[:800]
                            except Exception as _exc:
                                _log.warning("Falha tratada em _run_hr_fast_http: %r", _exc)
                                _log.debug("Detalhe da falha em _run_hr_fast_http", exc_info=True)
                                snippet = ""
                        extra_notes.append(f"Arquivo anexado: {p.name} ({mb} MB)" + (f"\nTrecho:\n{snippet}" if snippet else ""))

                if extra_notes:
                    user_content[0]["text"] = msg + "\n\n[ANEXOS ENVIADOS]\n" + "\n".join(extra_notes)

                c = client.chat.completions.create(
                    model="gpt-4o-mini",
                    max_tokens=750,
                    temperature=0.35,
                    messages=[
                        {"role": "system", "content": hr_prompt},
                        {"role": "user", "content": user_content},
                    ],
                )
                txt = (c.choices[0].message.content or "").strip()
                if txt:
                    return txt, "gpt-4o-mini-hr"
            except Exception:
                _log.warning("Falha ignorada em _run_hr_fast_http", exc_info=True)
            return "", ""

        raw_reply, used_model = await asyncio.to_thread(_run_hr_fast_http)

    if not raw_reply:
        raw_reply, used_model = await asyncio.to_thread(_invoke_llm_sync, hr_prompt, ws_root, "auto", "orientar", "neon")

    blueprint: dict[str, Any] | None = None
    clean_reply = raw_reply or ""
    m = re.search(r"```agent_blueprint\s*(\{.*?\})\s*```", clean_reply, flags=re.DOTALL)
    if m:
        try:
            parsed = json.loads(m.group(1))
            if isinstance(parsed, dict) and parsed.get("name"):
                blueprint = parsed
                clean_reply = (clean_reply[: m.start()] + clean_reply[m.end() :]).strip()
        except Exception as _exc:
            _log.warning("Falha tratada em _run_hr_fast_http: %r", _exc)
            _log.debug("Detalhe da falha em _run_hr_fast_http", exc_info=True)
            blueprint = None

    _append_hr_memory(
        user_id,
        f"Pedido: {msg[:140]}" + (f" → Proposta: {blueprint.get('name')} ({blueprint.get('role')})" if blueprint else ""),
        tag="proposta" if blueprint else "ideia",
    )
    return {"ok": True, "reply": clean_reply or "Proposta pronta para revisão.", "blueprint": blueprint, "model": used_model}


@app.post("/api/agents/create")
async def create_agent_in_registry(req: dict[str, Any], user_id: str = Depends(get_current_user)) -> dict:
    """Contrata/cria um novo agente no catálogo oficial agents/registry.json."""
    name = str(req.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Nome do agente é obrigatório")

    raw_id = str(req.get("id") or name).strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw_id).strip("-") or f"agente-{int(time.time())}"
    score = max(50, min(100, int(req.get("level_score") or 82)))
    initials = str(req.get("avatar_initials") or "").strip().upper()[:2]
    if not initials:
        initials = "".join(w[0] for w in name.split()[:2]).upper() or "AG"

    new_agent = {
        "id": slug,
        "name": name,
        "role": str(req.get("role") or "Especialista IA").strip(),
        "area": str(req.get("area") or "Direção Geral").strip(),
        "level": str(req.get("level") or _score_to_level(score)).strip(),
        "level_score": score,
        "avatar_bg": str(req.get("avatar_bg") or "linear-gradient(135deg,#9333ea,#3b0764)").strip(),
        "avatar_initials": initials,
        "summary": str(req.get("summary") or f"Agente especialista {name} criado via Head de RH.").strip(),
        "skills": [str(s).strip() for s in (req.get("skills") or ["Execução Especializada"]) if str(s).strip()][:8],
        "tools_models": [str(t).strip() for t in (req.get("tools_models") or ["Claude / Gemini"]) if str(t).strip()][:6],
        "projects": [str(p).strip() for p in (req.get("projects") or ["Direção Geral"]) if str(p).strip()][:6],
        "status": "ativo",
    }

    reg_path = _agents_dir() / "registry.json"
    agents: list[dict[str, Any]] = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.is_file() else []
    existing_idx = next((i for i, a in enumerate(agents) if str(a.get("id")) == slug), None)
    if existing_idx is not None:
        agents[existing_idx] = new_agent
    else:
        agents.append(new_agent)

    reg_path.write_text(json.dumps(agents, ensure_ascii=False, indent=2), encoding="utf-8")
    _append_hr_memory(user_id, f"Agente contratado: {new_agent['name']} ({new_agent['role']}) para {new_agent['area']}", tag="contratado")
    return {"ok": True, "agent": new_agent, "count": len(agents)}


@app.get("/api/agents/registry")
async def get_agents_registry(user_id: str = Depends(get_current_user)) -> dict:
    """Retorna o catálogo oficial de todos os agentes (Direção Geral + Projetos) a partir de agents/registry.json."""
    reg_path = Path(__file__).resolve().parent.parent / "agents" / "registry.json"
    agents: list[dict[str, Any]] = []
    if reg_path.is_file():
        try:
            agents = json.loads(reg_path.read_text(encoding="utf-8"))
        except Exception as _exc:
            _log.warning("Falha tratada em get_agents_registry: %r", _exc)
            _log.debug("Detalhe da falha em get_agents_registry", exc_info=True)
            agents = []

    known_ids = {str(a.get("id", "")).lower() for a in agents}
    ws = USERS[user_id]["workspace"]
    if ws.is_dir():
        for pdir in sorted(ws.iterdir()):
            if not pdir.is_dir() or pdir.name.startswith("."):
                continue
            for sub in ("agentes", "agents", "src/agents", "src/agentes"):
                sdir = pdir / sub
                if not sdir.is_dir():
                    continue
                for f in sorted(sdir.iterdir()):
                    if not f.is_file() or f.suffix not in {".py", ".ts", ".mjs", ".js"} or f.stem.startswith("_") or f.stem == "index":
                        continue
                    aid = f"{pdir.name.lower()}-{f.stem.lower()}"
                    if aid in known_ids:
                        continue
                    known_ids.add(aid)
                    label = f.stem.replace("_", " ").replace("-", " ").title()
                    initials = "".join(w[0] for w in label.split()[:2]).upper() or "AG"
                    agents.append(
                        {
                            "id": aid,
                            "name": label,
                            "role": f"Especialista ({pdir.name})",
                            "area": pdir.name,
                            "level": "Pleno",
                            "level_score": 78,
                            "avatar_bg": "linear-gradient(135deg,#334155,#0f172a)",
                            "avatar_initials": initials,
                            "summary": f"Agente especialista detectado automaticamente no repositório {pdir.name} ({sub}/{f.name}).",
                            "skills": ["Execução Especializada", f"Domínio {pdir.name}"],
                            "tools_models": ["Workspace Local", f.name],
                            "projects": [pdir.name],
                            "status": "ativo",
                        }
                    )
                break

    return {"ok": True, "count": len(agents), "registry_path": str(reg_path), "agents": agents}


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
    except Exception as _exc:
        _log.warning("Falha tratada em _get_github_token: %r", _exc)
        _log.debug("Detalhe da falha em _get_github_token", exc_info=True)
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
            _log.warning("Falha ignorada em list_git_repos", exc_info=True)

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


@app.post("/api/chat/route-project")
async def route_project_folder(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    """Agente Organizador de Pastas: identifica a pasta ideal do prompt e lista todas as opções Git."""
    body = await request.json()
    texto = str(body.get("text") or "").lower()
    ws = USERS[user_id]["workspace"]
    repos: list[str] = []
    for base in (ws, ws / "maquina-edicao-ia"):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if d.is_dir() and not d.name.startswith(".") and (d / ".git").exists():
                    if d.name not in repos:
                        repos.append(d.name)

    hints = {
        "studio-visual-pro": ("svp", "studio visual", "/kit", "fatia 9", "fatia 10", "fatia 11", "teaser", "impressos", "catálogo", "website", "telão"),
        "Assessor-Studio": ("assessor studio", "assessor-studio", "qg", "worktree", "site-builder", "iphone/bridge", "atalhos", "header"),
        "connect-site-piloto": ("connect-site-piloto", "4190", "8790", "piloto connect", "eduardo-criador"),
        "Pastor-One": ("pastor one", "pastor-one", "pastoreio"),
        "Agiliza-AI": ("agiliza", "agiliza ai"),
        "pixcard": ("pixcard", "pix card"),
        "meu-assessor": ("meu assessor", "meu-assessor"),
    }
    detected = ""
    for proj, keys in hints.items():
        if proj in repos and (proj.lower() in texto or any(k in texto for k in keys)):
            detected = proj
            break
    if not detected:
        for proj in repos:
            if proj.lower() in texto:
                detected = proj
                break
    return {"ok": True, "detected": detected or (repos[0] if repos else ""), "confidence": "alta" if detected else "media", "options": repos}


@app.post("/api/git/push")
async def git_push_repo(req: GitPushReq, user_id: str = Depends(get_current_user)) -> dict:
    if not req.project:
        raise HTTPException(status_code=400, detail="Projeto não informado")
    ws = USERS[user_id]["workspace"]
    pdir = ws / req.project
    if not (pdir / ".git").exists() and (ws / "maquina-edicao-ia" / req.project / ".git").exists():
        pdir = ws / "maquina-edicao-ia" / req.project
    if not (pdir / ".git").exists():
        raise HTTPException(status_code=400, detail="Repositório não encontrado")
    # Agente de Commit & Git: se houver alterações locais pendentes, faz commit seguro antes do push
    st = subprocess.run(["git", "-C", str(pdir), "status", "--porcelain"], capture_output=True, text=True, timeout=5)
    committed = False
    if st.returncode == 0 and st.stdout.strip():
        subprocess.run(["git", "-C", str(pdir), "add", "-A", "--", ":!.env", ":!.env.*"], capture_output=True, text=True, timeout=10)
        cm = subprocess.run(["git", "-C", str(pdir), "commit", "-m", "chore(sync): atualização automática via Assessor Studio"], capture_output=True, text=True, timeout=15)
        committed = cm.returncode == 0
    br = subprocess.run(["git", "-C", str(pdir), "branch", "--show-current"], capture_output=True, text=True, timeout=3).stdout.strip() or "main"
    r = subprocess.run(["git", "-C", str(pdir), "push", "origin", br], capture_output=True, text=True, timeout=25)
    out = (r.stdout or r.stderr or "").strip()
    if r.returncode != 0:
        raise HTTPException(status_code=400, detail=out[:300] or "Falha no git push")
    return {"ok": True, "project": req.project, "branch": br, "committed": committed, "output": out[:300]}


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
        _log.warning("Falha tratada em git_set_visibility: %r", e)
        _log.debug("Detalhe da falha em git_set_visibility", exc_info=True)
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
    except Exception as _exc:
        _log.warning("Falha tratada em _capture_screenshot_sync: %r", _exc)
        _log.debug("Detalhe da falha em _capture_screenshot_sync", exc_info=True)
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


app.include_router(create_mcp_router(get_current_user, JOBS_DB_PATH))


@app.post("/api/decisao")
async def registrar_decisao(req: DecisaoReq, user_id: str = Depends(get_current_user)) -> dict:
    did = mentalista.registrar_decisao(req.project, req.title, req.summary, req.impact)
    return {"ok": True, "id": did}


@app.get("/api/decisoes")
async def listar_decisoes(project: str = "", user_id: str = Depends(get_current_user)) -> dict:
    decs = mentalista.obter_decisoes_projeto(project, limite=15)
    return {"project": project, "decisoes": decs}


@app.get("/api/site-builder/presets")
async def site_builder_presets(user_id: str = Depends(get_current_user)) -> dict:
    from site_builder.engine import SCROLL_PRESETS, DEFAULT_MODULES, TEMPLATES
    return {"presets": SCROLL_PRESETS, "modulos": DEFAULT_MODULES, "modelos": TEMPLATES}


@app.post("/api/site-builder/ai-copy")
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


@app.post("/api/site-builder/upload")
async def site_builder_upload(file: UploadFile = File(...), user_id: str = Depends(get_current_user)) -> dict:
    up_dir = STUDIO_ROOT / "data/site_uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(c for c in (file.filename or "asset.jpg") if c.isalnum() or c in (".", "-", "_")) or "asset.jpg"
    dest = up_dir / f"{int(time.time())}_{safe_name}"
    dest.write_bytes(await file.read())
    return {"ok": True, "path": str(dest), "filename": dest.name}


@app.post("/api/site-builder/build")
async def site_builder_build(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    from site_builder.engine import SiteBriefing, build_site
    body = await request.json()
    briefing = SiteBriefing.from_dict(body if isinstance(body, dict) else {})
    safe_slug = "".join(c for c in briefing.slug if c.isalnum() or c in ("-", "_")) or "site-gerado"
    out_dir = PROJECTS_ROOT / f"site-{safe_slug}"
    return await asyncio.to_thread(build_site, briefing, out_dir)


@app.get("/site-builder")
async def site_builder_ui() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "site-builder.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/api/site-builder/preview/{slug}/{filepath:path}")
async def site_builder_preview(slug: str, filepath: str = "index.html") -> FileResponse:
    safe_slug = "".join(c for c in slug if c.isalnum() or c in ("-", "_")) or "connect-oficial"
    base = (PROJECTS_ROOT / f"site-{safe_slug}").resolve()
    target = (base / (filepath or "index.html")).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado")
    return FileResponse(target, headers={"Cache-Control": "no-store"})


@app.post("/api/iphone/bridge")
async def iphone_bridge(request: Request) -> dict:
    """Recebe prints, links ou comandos do app Atalhos (iOS Shortcuts via Tailnet)."""
    expected_tok = os.getenv("IPHONE_BRIDGE_TOKEN", "").strip()
    if expected_tok:
        got = (request.headers.get("X-Bridge-Token") or "").strip()
        if got != expected_tok:
            raise HTTPException(status_code=401, detail="Token inválido")
    user_id = "iphone-tailnet"
    inbox_dir = STUDIO_ROOT / "data/iphone_inbox"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    ts = int(time.time())
    ctype = (request.headers.get("content-type") or "").lower()
    saved_file = ""
    url_val = ""
    text_val = ""
    action_val = "capture"

    if "multipart/form-data" in ctype:
        form = await request.form()
        url_val = str(form.get("url") or "").strip()
        text_val = str(form.get("text") or form.get("note") or "").strip()
        action_val = str(form.get("action") or "capture").strip()
        up = form.get("file") or form.get("image") or form.get("screenshot")
        if up is not None and hasattr(up, "read"):
            raw_name = getattr(up, "filename", "") or "iphone.png"
            safe_name = "".join(c for c in raw_name if c.isalnum() or c in (".", "-", "_")) or "iphone.png"
            dest = inbox_dir / f"{ts}_{safe_name}"
            dest.write_bytes(await up.read())
            saved_file = str(dest)
    else:
        try:
            body = await request.json()
        except Exception as _exc:
            _log.warning("Falha tratada em iphone_bridge: %r", _exc)
            _log.debug("Detalhe da falha em iphone_bridge", exc_info=True)
            body = {}
        if isinstance(body, dict):
            url_val = str(body.get("url") or "").strip()
            text_val = str(body.get("text") or body.get("note") or "").strip()
            action_val = str(body.get("action") or "capture").strip()

    entry = {
        "ts": ts,
        "user": user_id,
        "action": action_val,
        "url": url_val,
        "text": text_val,
        "file": saved_file,
    }
    with (inbox_dir / "inbox.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # Conecta direto na Sala do CEO Executivo para análise imediata
    resumo_parts = []
    if saved_file:
        resumo_parts.append(f"📸 Print recebido do iPhone ({Path(saved_file).name})")
    if url_val:
        resumo_parts.append(f"🔗 Link: {url_val}")
    if text_val:
        resumo_parts.append(f"📝 Nota: {text_val}")
    if resumo_parts:
        img_url = f"/api/iphone/file/{Path(saved_file).name}" if saved_file else ""
        _append_ceo_hist("user", " | ".join(resumo_parts), {"image_url": img_url, "file": saved_file})
        _append_ceo_hist(
            "assistant",
            "Recebi sua captura do iPhone direto aqui na Sala do CEO! Toque na foto para ampliar ou clique abaixo para o Engenheiro Reverso dissecar a imagem/link e gerar os Design Tokens.",
            {"reverse_file": saved_file} if saved_file else None,
        )

    return {"ok": True, "mensagem": "Recebido na Sala do CEO!", "item": entry}


@app.get("/api/iphone/file/{filename}")
async def iphone_inbox_file(filename: str) -> FileResponse:
    safe = "".join(c for c in filename if c.isalnum() or c in (".", "-", "_"))
    base = STUDIO_ROOT / "data/iphone_inbox".resolve()
    target = (base / safe).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado")
    return FileResponse(target, headers={"Cache-Control": "no-store"})


@app.get("/api/iphone/inbox")
async def iphone_inbox(limit: int = 20, user_id: str = Depends(get_current_user)) -> dict:
    log_path = STUDIO_ROOT / "data/iphone_inbox/inbox.jsonl"
    if not log_path.is_file():
        return {"ok": True, "items": []}
    lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    items = [json.loads(ln) for ln in lines[-max(1, min(limit, 100)):]]
    return {"ok": True, "items": list(reversed(items))}


@app.post("/api/reverse/analyze")
async def reverse_analyze(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    """Agente Engenheiro Reverso Digital: disseca URLs, imagens ou vídeos."""
    from app.reverse_engineer import analyze_url, analyze_media_file
    ctype = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in ctype:
        form = await request.form()
        up = form.get("file")
        if up is None or not hasattr(up, "read"):
            raise HTTPException(status_code=400, detail="Envie um arquivo em 'file' ou uma 'url' em JSON")
        up_dir = STUDIO_ROOT / "data/reverse_uploads"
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


@app.post("/api/backoffice/contrato")
async def backoffice_contrato(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    from app.backoffice import gerar_contrato
    return await asyncio.to_thread(gerar_contrato, await request.json())


@app.post("/api/backoffice/nfe")
async def backoffice_nfe(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    from app.backoffice import emitir_nfe
    return await asyncio.to_thread(emitir_nfe, await request.json())


@app.post("/api/backoffice/disparo")
async def backoffice_disparo(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    from app.backoffice import agendar_disparo
    return await asyncio.to_thread(agendar_disparo, await request.json())


@app.get("/api/system/can-restart")
async def system_can_restart() -> dict:
    """Trava de Restart Seguro (Graceful Drain): informa se há jobs ativos antes de reiniciar."""
    running_mem = [jid for jid, j in CHAT_JOBS.items() if j.get("status") == "running"]
    return {"can_restart": len(running_mem) == 0, "running_jobs": len(running_mem), "job_ids": running_mem}


@app.post("/api/missions/plan")
async def create_mission_plan(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    """Agente Gerente de Missões & Produto (PM IA): gera plano completo de missão com squad, custo e blocos."""
    from app.missions import plan_mission
    return await asyncio.to_thread(plan_mission, await request.json())


CEO_HIST_FILE = STUDIO_ROOT / "data/ceo_history.json"
CEO_MEM_FILE = STUDIO_ROOT / "data/ceo_memory.json"


def _load_ceo_mem() -> list[str]:
    if not CEO_MEM_FILE.is_file():
        return [
            "Fundador: Eduardo Extraordinário (Connect — Soluções Tecnológicas).",
            "Regra de ouro: Evolução aditiva (nunca quebrar o que já funciona).",
            "Produtos Connect: Studio Visual Pro, Agiliza AI, PixCard, Assessor Studio MCP, Pastor One.",
        ]
    try:
        d = json.loads(CEO_MEM_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception as _exc:
        _log.warning("Falha tratada em _load_ceo_mem: %r", _exc)
        _log.debug("Detalhe da falha em _load_ceo_mem", exc_info=True)
        return []


def _add_ceo_mem(note: str) -> None:
    clean = (note or "").strip()
    if not clean:
        return
    mems = _load_ceo_mem()
    if clean not in mems:
        mems.append(clean)
        CEO_MEM_FILE.parent.mkdir(parents=True, exist_ok=True)
        CEO_MEM_FILE.write_text(json.dumps(mems[-40:], ensure_ascii=False, indent=2), encoding="utf-8")


def _load_ceo_hist() -> list[dict]:
    if not CEO_HIST_FILE.is_file():
        return []
    try:
        d = json.loads(CEO_HIST_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception as _exc:
        _log.warning("Falha tratada em _load_ceo_hist: %r", _exc)
        _log.debug("Detalhe da falha em _load_ceo_hist", exc_info=True)
        return []


def _append_ceo_hist(role: str, content: str, dispatch: dict | None = None) -> None:
    items = _load_ceo_hist()
    items.append({"role": role, "content": content, "dispatch": dispatch, "ts": time.time()})
    CEO_HIST_FILE.parent.mkdir(parents=True, exist_ok=True)
    CEO_HIST_FILE.write_text(json.dumps(items[-60:], ensure_ascii=False, indent=2), encoding="utf-8")


@app.get("/api/ceo/history")
async def ceo_history(user_id: str = Depends(get_current_user)) -> dict:
    return {"ok": True, "messages": _load_ceo_hist()}


@app.post("/api/ceo/clear")
async def ceo_clear_history(user_id: str = Depends(get_current_user)) -> dict:
    """Limpa apenas a tela de mensagens do CEO; mantém data/ceo_memory.json 100% intacta."""
    if CEO_HIST_FILE.is_file():
        CEO_HIST_FILE.write_text("[]", encoding="utf-8")
    return {"ok": True, "memoria_preservada": len(_load_ceo_mem())}


@app.post("/api/ceo/chat")
async def ceo_executive_chat(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    """Chat conversacional econômico com o CEO Executivo da Connect (separa estratégia da fila de código)."""
    body = await request.json()
    msg = str(body.get("message") or "").strip()
    hist = body.get("history") or _load_ceo_hist()
    if not msg:
        raise HTTPException(status_code=400, detail="Mensagem vazia")
    _append_ceo_hist("user", msg)

    reg_path = STUDIO_ROOT / "agents/registry.json"
    agents = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.is_file() else []
    mems = _load_ceo_mem()
    mem_txt = "\n".join(f"- {m}" for m in mems[-15:])
    from app import ceo_brain
    try:
        brain_ctx = await asyncio.to_thread(ceo_brain.build_ceo_brain_context, jobs_db_path=JOBS_DB_PATH)
        brain_block = brain_ctx.get("prompt_block") or ""
    except Exception as _exc:
        _log.warning("Falha tratada em ceo_executive_chat: %r", _exc)
        _log.debug("Detalhe da falha em ceo_executive_chat", exc_info=True)
        brain_block = ""
    brain_section = f"\n\n{brain_block}\n" if brain_block else "\n"
    sys_prompt = (
        f"Você é o **CEO / Assessor Executivo Pessoal da Connect — Soluções Tecnológicas**, respondendo diretamente ao fundador Eduardo Extraordinário (que gerencia pelo celular sem tempo para textões).\n"
        f"Você lidera {len(agents)} agentes especialistas (incluindo Engenharia e Segurança) que JÁ analisam e escolhem a melhor e mais segura decisão antes de falar com o fundador.\n"
        f"MEMÓRIA PERMANENTE DA EMPRESA:\n{mem_txt}"
        f"{brain_section}\n"
        f"REGRAS INEGOCIÁVEIS DO CHAT EXECUTIVO:\n"
        f"1. **ZERO textões, ZERO código, ZERO IPs, ZERO credenciais/tokens, ZERO jargão técnico.** Resposta ULTRA-CURTA (máximo 5 a 6 linhas no total), escaneável em 2 segundos no celular.\n"
        f"2. **PROIBIDO listar 'Opção 1', 'Opção 2' ou pedir para o fundador escolher entre alternativas.** Traga SEMPRE a decisão pronta, mais segura e recomendada pelo time.\n"
        f"3. **Formato obrigatório (exatamente 2 blocos curtos):**\n"
        f"   📌 **DECISÃO PRONTA**\n"
        f"   1 ou 2 frases curtas em português simples (sem termos técnicos, sem IPs, sem credenciais, sem código).\n\n"
        f"   ✅ **EXECUÇÃO DO TIME**\n"
        f"   • <1 bullet curto do que o time vai fazer>\n"
        f"   • <opcional: 2º bullet curto, máximo 2 bullets>\n\n"
        f"4. **PROIBIDO devolver JSON cru (`{{\"reply\": ...}}`) no texto.**\n"
        f"5. **Aprovação (1 único botão) × Execução Direta:**\n"
        f"   - Se precisar de aprovação do fundador antes de agir, adicione na ÚLTIMA LINHA (sozinha): `---DECISION---{{\"title\": \"Aprovação Executiva\", \"options\": [\"✅ Aprovar e Executar\"]}}` (SEMPRE 1 único botão).\n"
        f"   - Se o fundador JÁ ordenou ou aprovou a ação, despache direto na ÚLTIMA LINHA (sozinha): `---DISPATCH---{{\"project\": \"<Assessor-Studio|studio-visual-pro|Studio-Real-Face|connect-site-piloto|agiliza-ai|pixcard|pastor-one>\", \"prompt\": \"<ordem técnica completa para a Sala de Programação>\"}}`"
    )
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        # Fallback direto para o motor unificado já autenticado (Gemini/Claude/GPT/Ollama) — zero chave extra!
        try:
            recent_lines = []
            for h in (hist or [])[-12:]:
                if isinstance(h, dict) and h.get("content"):
                    who = "Fundador" if h.get("role") == "user" else "CEO"
                    recent_lines.append(f"{who}: {str(h['content'])[:1200]}")
            hist_block = ("\n\n[HISTÓRICO RECENTE DESTA CONVERSA]\n" + "\n".join(recent_lines)) if recent_lines else ""
            full_prompt = (
                f"{sys_prompt}{hist_block}\n\n"
                f"[MENSAGEM ATUAL DO FUNDADOR]\n{msg[:3000]}\n\n"
                f"Responda em no máximo 5–6 linhas totais usando APENAS os 2 blocos `📌 **DECISÃO PRONTA**` e `✅ **EXECUÇÃO DO TIME**` (sem código, sem IPs, sem jargão, sem Opção 1/Opção 2, sem JSON cru). "
                f"Se precisar de aprovação, finalize com `---DECISION---{{\"title\": \"Aprovação Executiva\", \"options\": [\"✅ Aprovar e Executar\"]}}`. "
                f"Se o fundador já ordenou/aprovou, finalize com `---DISPATCH---{{\"project\": \"...\", \"prompt\": \"...\"}}`."
            )
            rep_txt, used_m = await asyncio.to_thread(
                _invoke_llm_sync, full_prompt, PROJECTS_ROOT, "auto", "orientar", "rapida"
            )
            if used_m == "erro" or not rep_txt:
                rep_txt = "Estou online, Eduardo! O motor principal oscilou agora — tente reenviar em 5 segundos."
            disp = None
            dcard = None
            # Blindagem anti-JSON-cru: se o modelo responder {"reply": "..."}, extrai limpo automaticamente
            raw_clean = rep_txt.strip()
            if raw_clean.startswith("```"):
                raw_clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_clean, flags=re.I).strip()
            if raw_clean.startswith("{") and '"reply"' in raw_clean:
                try:
                    parsed_fb = json.loads(raw_clean)
                    if isinstance(parsed_fb, dict) and parsed_fb.get("reply"):
                        rep_txt = str(parsed_fb.get("reply"))
                        if isinstance(parsed_fb.get("dispatch"), dict) and parsed_fb["dispatch"].get("prompt"):
                            disp = parsed_fb["dispatch"]
                        if isinstance(parsed_fb.get("decision_card"), dict):
                            dcard = parsed_fb["decision_card"]
                        if parsed_fb.get("learn_note"):
                            _add_ceo_mem(str(parsed_fb["learn_note"]))
                except Exception:
                    _log.warning("Falha ignorada em ceo_executive_chat", exc_info=True)
            rep_txt = rep_txt.replace("\\n", "\n")
            m_dec = re.search(r"---DECISION---\s*(\{[\s\S]*?\})\s*$", rep_txt)
            if m_dec:
                try:
                    cand_d = json.loads(m_dec.group(1))
                    if isinstance(cand_d, dict):
                        opts_d = cand_d.get("options") if isinstance(cand_d.get("options"), list) else ["✅ Aprovar e Executar"]
                        dcard = {
                            "title": str(cand_d.get("title") or "Aprovação Executiva").strip(),
                            "options": [str(opts_d[0]).strip()] if opts_d else ["✅ Aprovar e Executar"],
                        }
                except Exception:
                    _log.warning("Falha ignorada em ceo_executive_chat", exc_info=True)
                rep_txt = rep_txt[:m_dec.start()].strip()
            m_disp = re.search(r"---DISPATCH---\s*(\{[\s\S]*?\})\s*$", rep_txt)
            if m_disp:
                try:
                    cand = json.loads(m_disp.group(1))
                    if isinstance(cand, dict) and cand.get("prompt"):
                        disp = {
                            "project": str(cand.get("project") or "Assessor-Studio").strip(),
                            "prompt": str(cand.get("prompt") or "").strip(),
                        }
                except Exception:
                    _log.warning("Falha ignorada em ceo_executive_chat", exc_info=True)
                rep_txt = rep_txt[:m_disp.start()].strip()
            if isinstance(dcard, dict) and isinstance(dcard.get("options"), list) and len(dcard["options"]) > 1:
                dcard["options"] = dcard["options"][:1]
            # Fallback garantido: se o CEO disse que acionou/enviou ordem ao time mas omitiu ---DISPATCH---, cria automaticamente
            if not disp:
                low_rep = rep_txt.lower()
                low_msg = msg.lower()
                ceo_triggered = any(k in low_rep for k in ("time acionado", "ordem de execução", "acionei", "disparei", "enviei ao time", "mandei os agentes", "mandei o time"))
                user_ordered = any(k in low_msg for k in ("pode", "faça", "faca", "execute", "dispare", "acione", "mande", "opção", "opcao", "autorizo", "crie", "corrija", "publique", "suba", "contrate"))
                if ceo_triggered and user_ordered:
                    combo = f"{low_msg} {low_rep}"
                    proj_guess = "Assessor-Studio"
                    for pname, keys in (
                        ("agiliza-ai", ("agiliza",)),
                        ("pixcard", ("pixcard", "asaas", "celcoin")),
                        ("studio-visual-pro", ("studio visual", "studio-visual-pro", "svp")),
                        ("Studio-Real-Face", ("real face", "studio-real-face", "studio real face")),
                        ("pastor-one", ("pastor one", "pastor-one")),
                        ("connect-site-piloto", ("connect-site", "site da connect", "site piloto")),
                    ):
                        if any(k in combo for k in keys):
                            proj_guess = pname
                            break
                    disp = {
                        "project": proj_guess,
                        "prompt": f"[Ordem do CEO Executivo] Pedido do fundador: {msg[:600]}\nDiretriz do CEO: {rep_txt[:900]}",
                    }
            rep_txt = ceo_brain.sanitize_ceo_text(rep_txt)
            rep_txt = _ceo_apply_qa_guard(rep_txt)
            _append_ceo_hist("assistant", rep_txt, disp)
            return {"ok": True, "reply": rep_txt, "dispatch": disp, "decision_card": dcard, "model": used_m}
        except Exception as exc:
            _log.warning("Falha tratada em ceo_executive_chat: %r", exc)
            _log.debug("Detalhe da falha em ceo_executive_chat", exc_info=True)
            return {"ok": False, "reply": f"Falha temporária no motor do CEO: {exc}", "dispatch": None}
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key, timeout=25)
        messages = [{"role": "system", "content": sys_prompt}]
        for h in hist[-8:]:
            if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                messages.append({"role": h["role"], "content": str(h["content"])[:1200]})
        messages.append({"role": "user", "content": msg[:3000]})
        resp = await asyncio.to_thread(
            lambda: client.chat.completions.create(
                model="gpt-4o-mini",
                temperature=0.35,
                max_tokens=700,
                response_format={"type": "json_object"},
                messages=messages,
            )
        )
        parsed = json.loads((resp.choices[0].message.content or "{}").strip())
        rep_txt = _ceo_apply_qa_guard(ceo_brain.sanitize_ceo_text(str(parsed.get("reply") or "Entendido!")))
        disp = parsed.get("dispatch") if isinstance(parsed.get("dispatch"), dict) else None
        dcard = parsed.get("decision_card") if isinstance(parsed.get("decision_card"), dict) else None
        if isinstance(dcard, dict) and isinstance(dcard.get("options"), list) and len(dcard["options"]) > 1:
            dcard["options"] = dcard["options"][:1]
        if parsed.get("learn_note"):
            _add_ceo_mem(str(parsed.get("learn_note")))
        _append_ceo_hist("assistant", rep_txt, disp)
        return {"ok": True, "reply": rep_txt, "dispatch": disp, "decision_card": dcard}
    except Exception as exc:
        _log.warning("Falha tratada em ceo_executive_chat: %r", exc)
        _log.debug("Detalhe da falha em ceo_executive_chat", exc_info=True)
        return {"ok": False, "reply": f"Falha temporária no CEO Executivo: {exc}", "dispatch": None}


def _ceo_apply_qa_guard(text: str) -> str:
    try:
        from app import ceo_brain
        qa = ceo_brain.collect_observability_and_qa(jobs_db_path=JOBS_DB_PATH)["qa_by_project"]
        return ceo_brain.qa_guard_reply(text, qa)
    except Exception as _exc:
        _log.warning("Falha tratada em _ceo_apply_qa_guard: %r", _exc)
        _log.debug("Detalhe da falha em _ceo_apply_qa_guard", exc_info=True)
        return text


@app.post("/api/qa/revalidate")
async def qa_revalidate(payload: dict, user_id: str = Depends(get_current_user)) -> dict:
    """Reexecuta o teste real do projeto e registra o Selo de QA no job mais recente dele."""
    from app import qa_seal
    project = str((payload or {}).get("project") or "").strip()
    if not project:
        raise HTTPException(status_code=400, detail="project obrigatório")
    with _jobs_db_conn() as conn:
        row = conn.execute(
            "SELECT job_id FROM chat_jobs WHERE lower(project)=lower(?) AND status!='running' "
            "ORDER BY updated_at DESC LIMIT 1", (project,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="nenhum job encontrado para o projeto")
    status, detail = await asyncio.to_thread(qa_seal.run_and_record, row["job_id"], project, JOBS_DB_PATH)
    return {"ok": status == "QA_OK", "project": project, "qa_status": status, "detail": detail}


@app.get("/api/ceo/brain")
async def ceo_brain_status(user_id: str = Depends(get_current_user)) -> dict:
    """Retorna o estado consolidado das 5 conexões do cérebro do CEO (somente leitura)."""
    from app import ceo_brain
    ctx = await asyncio.to_thread(ceo_brain.build_ceo_brain_context, jobs_db_path=JOBS_DB_PATH)
    return {"ok": True, **ctx}


@app.post("/api/agents/chat")
async def agent_direct_chat(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    """Chat 100% isolado com um agente individual do QG (não interfere no Chat de Programação).
    Quando o agente propõe uma melhoria/ajuste prático, devolve `escalate` para o fundador aprovar o envio ao Superior / Programação Sênior."""
    body = await request.json()
    ag_name = str(body.get("agent_name") or "Agente Connect").strip()
    ag_dept = str(body.get("department") or "Operações").strip()
    ag_sec = str(body.get("section") or "").strip()
    ag_bio = str(body.get("bio") or "").strip()
    msg = str(body.get("message") or "").strip()
    hist = body.get("history") or []
    if not msg:
        raise HTTPException(status_code=400, detail="Mensagem vazia")
    recent = []
    for h in hist[-8:]:
        if isinstance(h, dict) and h.get("content"):
            who = "Fundador" if h.get("role") == "user" else ag_name
            recent.append(f"{who}: {str(h['content'])[:800]}")
    hist_txt = ("\n[HISTÓRICO DESTA CONVERSA]\n" + "\n".join(recent)) if recent else ""
    prompt = (
        f"Você é **{ag_name}** ({ag_dept}{(' / ' + ag_sec) if ag_sec else ''}) da Connect — Soluções Tecnológicas.\n"
        f"Sua função: {ag_bio}\n"
        f"REGRAS DO SEU CHAT INDIVIDUAL:\n"
        f"1. Você está conversando diretamente com o fundador Eduardo dentro da sua base isolada (NÃO executa código aqui e NÃO interfere nas missões do Chat de Programação).\n"
        f"2. Seja didático, objetivo e use blocos curtos com `📌 **DIAGNÓSTICO**`, `✅ **PROPOSTA DE MELHORIA**` (se houver) e `➡️ **ENCAMINHAMENTO**`.\n"
        f"3. Se você propuser uma melhoria, ajuste ou correção prática que precise ser programada/executada, adicione na ÚLTIMA LINHA (sozinha):\n"
        f"   ---ESCALATE---{{\"superior\": \"Arquiteto & Programação Sênior\", \"project\": \"<Assessor-Studio|studio-visual-pro|agiliza-ai|pixcard|pastor-one|connect-site-piloto>\", \"prompt\": \"<proposta técnica clara enviada por {ag_name} para o time correto executar>\"}}\n"
        f"4. NUNCA retorne JSON cru no texto.\n"
        f"{hist_txt}\n\n[MENSAGEM DO FUNDADOR]\n{msg[:2000]}"
    )
    try:
        rep_txt, used_m = await asyncio.to_thread(
            _invoke_llm_sync, prompt, PROJECTS_ROOT, "auto", "orientar", "rapida"
        )
        if used_m == "erro" or not rep_txt:
            rep_txt = f"Estou online na minha base, Eduardo! Tive uma oscilação rápida — pode repetir em 5 segundos."
        rep_txt = rep_txt.replace("\\n", "\n").strip()
        escalate = None
        m_esc = re.search(r"---ESCALATE---\s*(\{[\s\S]*?\})\s*$", rep_txt)
        if m_esc:
            try:
                cand = json.loads(m_esc.group(1))
                if isinstance(cand, dict) and cand.get("prompt"):
                    escalate = {
                        "superior": str(cand.get("superior") or "Arquiteto & Programação Sênior").strip(),
                        "project": str(cand.get("project") or "Assessor-Studio").strip(),
                        "prompt": str(cand.get("prompt") or "").strip(),
                    }
            except Exception as _exc:
                _log.warning("Falha tratada em agent_direct_chat: %r", _exc)
                _log.debug("Detalhe da falha em agent_direct_chat", exc_info=True)
                escalate = None
            rep_txt = rep_txt[:m_esc.start()].strip()
        return {"ok": True, "reply": rep_txt, "escalate": escalate, "model": used_m}
    except Exception as exc:
        _log.warning("Falha tratada em agent_direct_chat: %r", exc)
        _log.debug("Detalhe da falha em agent_direct_chat", exc_info=True)
        return {"ok": False, "reply": f"Falha temporária no chat de {ag_name}: {exc}", "escalate": None}


@app.get("/ceo")
async def ceo_dashboard_ui() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "ceo.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/api/ceo/summary")
async def ceo_summary(user_id: str = Depends(get_current_user)) -> dict:
    """Missão 2 — Resumo Executivo para o CEO Dashboard."""
    reg_path = STUDIO_ROOT / "agents/registry.json"
    agents = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.is_file() else []
    depts: dict[str, int] = {}
    for a in agents:
        d = a.get("department") or a.get("area") or "Operações & Produtos Connect"
        depts[d] = depts.get(d, 0) + 1
    base_data = STUDIO_ROOT / "data"
    missions = list((base_data / "missions").glob("*.json")) if (base_data / "missions").is_dir() else []
    contratos = list((base_data / "backoffice" / "contratos").glob("*.html")) if (base_data / "backoffice" / "contratos").is_dir() else []
    nfes = list((base_data / "backoffice" / "nfe").glob("*.json")) if (base_data / "backoffice" / "nfe").is_dir() else []
    from app.night_factory import list_night_queue
    nq = list_night_queue()
    return {
        "ok": True,
        "total_agents": len(agents),
        "departments": depts,
        "total_missions": len(missions),
        "total_contratos": len(contratos),
        "total_nfe": len(nfes),
        "night_queue_total": nq["total"],
    }


@app.post("/api/night-factory/enqueue")
async def night_factory_enqueue(request: Request, user_id: str = Depends(get_current_user)) -> dict:
    from app.night_factory import enqueue_night_mission
    body = await request.json()
    return await asyncio.to_thread(
        enqueue_night_mission,
        str(body.get("project") or "studio-visual-pro"),
        str(body.get("title") or "Missão Noturna"),
        str(body.get("prompt") or ""),
    )


@app.get("/api/night-factory/queue")
async def night_factory_queue(user_id: str = Depends(get_current_user)) -> dict:
    from app.night_factory import list_night_queue
    return await asyncio.to_thread(list_night_queue)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )
