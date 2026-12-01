"""Etapa 1 da "dinâmica de conversa": sessão contínua, estilo e progresso real.

Roda o Claude Code CLI em modo conversa:
- **Memória:** guarda o `session_id` por usuário + projeto + pasta e retoma (`--resume`) na mensagem seguinte.
- **Estilo:** envia o estilo de conversa (`ESTILO`) como instrução de sistema.
- **Progresso real:** lê o fluxo `stream-json` e avisa cada passo ("Lendo arquivo X", "Editando Y"...).

Desligado por padrão: ative com `STUDIO_SESSION_MODE=1`. Se algo falhar (CLI ausente, sem login,
cota), o chamador usa o caminho antigo. O módulo não depende do FastAPI (fácil de testar).
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from app import permissions
from app.config import STUDIO_ROOT
from app.logging_setup import get_logger, redact

_log = get_logger(__name__)

DEFAULT_DB = STUDIO_ROOT / "data" / "jobs.db"
SESSION_TTL_H = float(os.getenv("STUDIO_SESSION_TTL_H", "24"))
SESSION_MAX_TURNS = int(os.getenv("STUDIO_SESSION_MAX_TURNS", "60"))
PROGRESS_MIN_GAP_S = 0.5   # mesma cadência de resposta do chat: avisa logo que algo acontece
# Vigilância "ainda anda": só para se ficar parado (sem nenhuma saída) ou passar do limite total.
IDLE_MIN_S = int(os.getenv("STUDIO_SESSION_IDLE_S", "300"))        # sem atividade por tanto tempo = travou
MAX_TOTAL_S = int(os.getenv("STUDIO_SESSION_MAX_TOTAL_S", "3600"))  # teto de segurança de uma execução

ESTILO = (
    "ESTILO DE CONVERSA (obrigatório):\n"
    "- Escreva sempre em português do Brasil, simples e direto, para quem não é programador. Evite jargão.\n"
    "- Antes de agir, diga em uma frase curta o que vai fazer; ao terminar cada etapa, diga o que fez.\n"
    "- Trabalhe em fatias pequenas e confira cada uma (sintaxe, testes) antes de seguir.\n"
    "- Relate com honestidade: se um teste falhou, diga com o resultado real; se algo não foi verificado, diga.\n"
    "- Nunca esconda erro nem diga 'pronto' sem ter conferido.\n"
    "- Peça confirmação ao pastor ANTES de ações com efeito fora da pasta do projeto: enviar ao GitHub, juntar "
    "Pull Request, publicar/reiniciar em produção, apagar dados, enviar mensagens a terceiros. "
    "Pare e pergunte; a resposta dele chegará na próxima mensagem.\n"
    "- Se um comando for NEGADO por falta de permissão, NÃO tente contornar (outro comando, outro caminho): explique em uma frase "
    "o que queria fazer e pare. O sistema mostra ao pastor um botão de aprovação; se ele aprovar, você receberá a ordem.\n"
    "- Nunca mostre senhas, tokens ou chaves.\n"
    "- Não use emojis nem símbolos decorativos: a interface usa ícones próprios. Texto simples, com negrito só quando ajudar.\n"
    "- Ao final, resuma em poucas linhas: o que mudou, como foi conferido e o próximo passo."
)

# Contexto da requisição atual (copiado automaticamente para as threads do asyncio.to_thread)
SESSION_OWNER: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar("studio_session_owner", default=None)
PROGRESS_CB: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar("studio_progress_cb", default=None)
# Liberações aprovadas pelo pastor para ESTA execução (uma vez, comando exato) e lista onde caem os pedidos negados
ALLOWED_EXTRA: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("studio_allowed_extra", default=None)
DENIALS: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar("studio_denials", default=None)
# Recebe o texto que o Claude está escrevendo (acumulado), para a tela mostrar a resposta ao vivo
TEXT_CB: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar("studio_text_cb", default=None)
TEXT_MIN_GAP_S = 0.15
# Pastas com o Python do projeto (venv), postas na frente do PATH do agente
PATH_EXTRA: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("studio_path_extra", default=None)


def enabled() -> bool:
    return os.getenv("STUDIO_SESSION_MODE") == "1"


def wants(provider: str, tier: str | None) -> bool:
    """Com a sessão ligada, o CEO conversa direto com o Claude (como no Claude Code), sem passar antes pela IA local/Gemini.

    `STUDIO_SESSION_TIERS=claude` volta ao desenho antigo: só a camada "claude" usa a sessão e as demais seguem o roteador de custo
    (que tenta primeiro a IA local e outras, e pode levar minutos até chegar a uma resposta).
    """
    pref = (provider or "auto").strip().lower()
    if pref == "claude":
        return True
    if pref != "auto":
        return False
    if tier == "claude":
        return True
    return os.getenv("STUDIO_SESSION_TIERS", "todos").strip().lower() in ("todos", "all", "tudo")


# ---------- armazenamento da sessão ----------

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS cli_sessions ("
    "key TEXT PRIMARY KEY, session_id TEXT NOT NULL, updated_at REAL NOT NULL, turns INTEGER NOT NULL DEFAULT 0)"
)


class SessionStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or DEFAULT_DB)

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5)
        conn.execute(_SCHEMA)
        return conn

    @staticmethod
    def make_key(user_id: str, project: str, cwd: str | Path) -> str:
        h = hashlib.sha256(str(cwd).encode("utf-8")).hexdigest()[:10]
        return f"{user_id}|{project or '_geral'}|{h}"

    def get(self, key: str, now: float | None = None) -> str | None:
        t = now if now is not None else time.time()
        with self._conn() as conn:
            row = conn.execute("SELECT session_id, updated_at, turns FROM cli_sessions WHERE key=?", (key,)).fetchone()
            if row is None:
                return None
            if t - row[1] > SESSION_TTL_H * 3600 or row[2] >= SESSION_MAX_TURNS:
                conn.execute("DELETE FROM cli_sessions WHERE key=?", (key,))
                return None
            return row[0]

    def save(self, key: str, session_id: str, now: float | None = None) -> None:
        t = now if now is not None else time.time()
        with self._conn() as conn:
            row = conn.execute("SELECT session_id, turns FROM cli_sessions WHERE key=?", (key,)).fetchone()
            turns = (row[1] + 1) if row and row[0] == session_id else 1
            conn.execute(
                "INSERT INTO cli_sessions (key, session_id, updated_at, turns) VALUES (?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET session_id=excluded.session_id, updated_at=excluded.updated_at, turns=excluded.turns",
                (key, session_id, t, turns),
            )

    def forget(self, key: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM cli_sessions WHERE key=?", (key,))

    def forget_project(self, user_id: str, project: str) -> int:
        """Esquece todas as sessões de um usuário/projeto (botão 'Limpar contexto')."""
        with self._conn() as conn:
            return conn.execute("DELETE FROM cli_sessions WHERE key LIKE ?", (f"{user_id}|{project or '_geral'}|%",)).rowcount


# ---------- tradução do progresso ----------

def _short(path: Any) -> str:
    p = str(path or "")
    return p if len(p) <= 48 else "…" + p[-47:]


_EN = {"the", "and", "let", "i'll", "i", "will", "to", "this", "that", "now", "with", "for", "is", "are", "first", "next", "going", "need", "let's"}
_PT = {"o", "a", "os", "as", "de", "do", "da", "que", "para", "vou", "uma", "um", "em", "com", "não", "agora", "primeiro", "depois", "preciso", "e", "no", "na", "se", "foi", "está"}


def parece_portugues(texto: str) -> bool:
    """O acompanhamento é só em português: falas do agente em inglês não aparecem."""
    palavras = [w.strip(".,:;!?()[]\"'`*").lower() for w in (texto or "").split()]
    if any(ch in (texto or "") for ch in "ãõáéíóúâêôç"):
        return True
    en = sum(1 for w in palavras if w in _EN)
    pt = sum(1 for w in palavras if w in _PT)
    return pt >= en


_CD_INICIAL = re.compile(r"^\s*cd\s+[^;&|]+(?:&&|;)\s*")
_TRADUCOES = (
    (r"\b(unittest|pytest|npm\s+(run\s+)?test|npm\s+t|go\s+test|cargo\s+test)\b", "Rodando os testes"),
    (r"\b(py_compile|node\s+--check|tsc\b|npm\s+run\s+check|flake8|ruff|mypy)\b", "Conferindo a sintaxe"),
    (r"^npm\s+run\s+build\b", "Montando o projeto"),
    (r"^git\s+(status|diff|log|show|rev-parse|ls-files|branch)\b", "Conferindo as mudanças"),
    (r"^git\s+add\b", "Preparando as mudanças"),
    (r"^git\s+commit\b", "Salvando um ponto no histórico"),
    (r"^git\s+push\b", "Enviando ao GitHub"),
    (r"^git\s+(pull|fetch|checkout|switch|merge|rebase)\b", "Atualizando o projeto no Git"),
    (r"^(ls|pwd|cat|head|tail|wc|grep|rg|find|sed|awk|tree|stat|file|du)\b", "Lendo o projeto"),
    (r"^mkdir\b", "Criando uma pasta"),
    (r"^(touch|tee)\b", "Criando um arquivo"),
    (r"^(cp|rsync)\b", "Copiando arquivos"),
    (r"^mv\b", "Movendo arquivos"),
    (r"^rm\b", "Apagando arquivos"),
    (r"^(curl|wget|http)\b", "Acessando a internet"),
    (r"^(pip3?|npm|yarn|pnpm|apt|apt-get)\s+(install|add|i|remove|update|upgrade)\b", "Instalando pacotes"),
    (r"^(sudo\s+)?(systemctl|service|docker)\b", "Mexendo em um serviço"),
    (r"^(python3?|node|bash|sh)\b", "Rodando um programa"),
)


def traduzir_comando(cmd: str) -> str:
    """Frase curta em português para um comando de terminal (nunca o comando cru, que é técnico e pode ter caminhos longos)."""
    texto = _CD_INICIAL.sub("", (cmd or "").strip().splitlines()[0] if (cmd or "").strip() else "")
    texto = re.sub(r"\bgit\s+-C\s+\S+", "git", texto)        # "git -C pasta status" conta como "git status"
    if not texto.strip():
        return "Rodando um comando"
    for rx, frase in _TRADUCOES:
        if re.search(rx, texto, re.IGNORECASE):
            return frase
    return "Rodando um comando"


def describe_event(ev: dict[str, Any]) -> list[str]:
    """Frases curtas, em português, para o que o agente está fazendo (a partir de um evento do stream-json)."""
    out: list[str] = []
    if ev.get("type") != "assistant":
        return out
    for block in (ev.get("message") or {}).get("content") or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            first = (block.get("text") or "").strip().splitlines()
            if first and first[0].strip() and parece_portugues(first[0]):
                out.append(redact(first[0].strip())[:90])
        elif block.get("type") == "tool_use":
            name, inp = block.get("name", ""), block.get("input") or {}
            f = _short(inp.get("file_path") or inp.get("path") or inp.get("notebook_path"))
            if name == "Read":
                out.append(f"Lendo {f}")
            elif name in ("Edit", "MultiEdit", "NotebookEdit"):
                out.append(f"Editando {f}")
            elif name == "Write":
                out.append(f"Criando {f}")
            elif name == "Bash":
                out.append(traduzir_comando(redact(str(inp.get("command") or ""))))
            elif name in ("Grep", "Glob", "LS"):
                out.append("Procurando no projeto")
            elif name in ("WebSearch", "WebFetch"):
                out.append("Pesquisando na internet")
            elif name in ("Task", "Agent"):
                out.append("Chamando um ajudante")
            elif name == "TodoWrite":
                out.append("Organizando as tarefas")
            elif name.startswith("mcp__"):
                out.append("Consultando uma ferramenta externa")
            elif name:
                out.append("Usando uma ferramenta")
    return out


# ---------- execução ----------

@dataclass
class SessionResult:
    ok: bool
    text: str = ""
    error_type: str = ""  # not_installed | auth | quota | timeout | error
    error_detail: str = ""
    session_id: str = ""
    duration_s: float = 0.0
    cost_usd: float | None = None
    resumed: bool = False
    denials: list[dict[str, Any]] | None = None


def _binary() -> str | None:
    forced = os.getenv("STUDIO_CLAUDE_BIN", "").strip()
    if forced:
        return forced if Path(forced).exists() else None
    try:
        from assessor import provedores

        return provedores._resolver_binario("claude")
    except Exception:
        _log.warning("Não foi possível localizar o CLI do Claude", exc_info=True)
        return None


_CAPS: dict[str, bool] = {}


def _suporta_prompts_none(binary: str) -> bool:
    """O CLI tem `--permission-prompts`? (versões antigas não têm; nelas o modo não interativo já nega o que pediria permissão)"""
    forced = os.getenv("STUDIO_PERMISSION_PROMPTS", "").strip().lower()
    if forced in ("none", "on"):
        return True
    if forced in ("off", "no"):
        return False
    if binary in _CAPS:
        return _CAPS[binary]
    ok = False
    try:
        r = subprocess.run([binary, "--help"], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
        ok = "--permission-prompts" in (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        _log.warning("Não foi possível ler a ajuda do CLI do Claude; seguindo sem --permission-prompts.", exc_info=True)
    _CAPS[binary] = ok
    return ok


def _suporta_texto_parcial(binary: str) -> bool:
    """O CLI tem `--include-partial-messages` (texto aos poucos)? `STUDIO_STREAM_TEXTO=0` desliga."""
    if os.getenv("STUDIO_STREAM_TEXTO", "1").strip().lower() in ("0", "off", "no", "nao", "não"):
        return False
    chave = binary + "|parcial"
    if chave in _CAPS:
        return _CAPS[chave]
    ok = False
    try:
        r = subprocess.run([binary, "--help"], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
        ok = "--include-partial-messages" in (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        _log.warning("Não foi possível ler a ajuda do CLI do Claude; seguindo sem texto ao vivo.", exc_info=True)
    _CAPS[chave] = ok
    return ok


def _classify(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("login", "auth", "unauthenticated", "sign in", "credential")):
        return "auth"
    if any(k in low for k in ("quota", "rate limit", "usage limit", "429", "overloaded")):
        return "quota"
    return "error"


def _run_once(binary: str, prompt: str, cwd: Path, resume_id: str | None, timeout: int,
              progress: Callable[[str], None] | None, perm_flags: list[str] | None = None,
              max_total: int | None = None) -> SessionResult:
    """`timeout` é o limite SEM ATIVIDADE (idle); `max_total` é o teto de segurança da execução inteira."""
    flags = perm_flags if perm_flags is not None else permissions.flags_cli("executar", None, _suporta_prompts_none(binary))
    cmd = [binary, *flags, "-p", "--output-format", "stream-json", "--verbose", "--append-system-prompt", ESTILO]
    texto_cb = TEXT_CB.get()
    if texto_cb is not None and _suporta_texto_parcial(binary):
        cmd += ["--include-partial-messages"]
    else:
        texto_cb = None
    if resume_id:
        cmd += ["--resume", resume_id]
    env = permissions.ambiente_do_agente(path_extra=PATH_EXTRA.get())   # só o necessário: chaves e senhas do servidor não chegam ao agente
    t0 = time.time()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, cwd=str(cwd), env=env, bufsize=1)
    except OSError as exc:
        return SessionResult(False, error_type="not_installed", error_detail=str(exc)[:200])

    idle_s = max(int(timeout), IDLE_MIN_S)
    total_s = int(max_total if max_total is not None else MAX_TOTAL_S)
    ultima = [time.time()]            # última vez que o agente "mexeu" (qualquer linha de saída)
    parou = {"motivo": ""}
    fim = threading.Event()

    def _vigia() -> None:
        while not fim.wait(0.5):
            agora = time.time()
            if agora - t0 > total_s:
                parou["motivo"] = f"Passou do limite total de {total_s}s"
            elif agora - ultima[0] > idle_s:
                parou["motivo"] = f"Sem atividade por {idle_s}s"
            if parou["motivo"]:
                try:
                    proc.kill()
                except OSError:
                    pass
                return

    vigia = threading.Thread(target=_vigia, daemon=True)
    vigia.start()
    result_ev: dict[str, Any] | None = None
    session_id = resume_id or ""
    texts: list[str] = []
    noise: list[str] = []
    last_emit, last_label = 0.0, ""
    ao_vivo, ao_vivo_t = "", 0.0       # texto da mensagem atual e quando foi enviado à tela
    try:
        try:
            proc.stdin.write(prompt)
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        for raw in proc.stdout:  # type: ignore[union-attr]
            ultima[0] = time.time()
            line = raw.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                noise.append(line[:200])
                continue
            if not isinstance(ev, dict):
                continue
            session_id = ev.get("session_id") or session_id
            if ev.get("type") == "stream_event":
                if texto_cb is None:
                    continue
                e = ev.get("event") or {}
                if not isinstance(e, dict):
                    continue
                if e.get("type") == "message_start":
                    ao_vivo = ""
                elif e.get("type") == "content_block_delta":
                    d = e.get("delta") or {}
                    if isinstance(d, dict) and d.get("type") == "text_delta" and d.get("text"):
                        ao_vivo += str(d["text"])
                        agora = time.time()
                        if agora - ao_vivo_t >= TEXT_MIN_GAP_S:
                            ao_vivo_t = agora
                            try:
                                texto_cb(redact(ao_vivo))
                            except Exception:
                                _log.warning("Falha ao enviar o texto ao vivo", exc_info=True)
                elif e.get("type") == "message_stop" and ao_vivo:
                    try:
                        texto_cb(redact(ao_vivo))      # entrega o final da mensagem, sem esperar o intervalo
                    except Exception:
                        _log.warning("Falha ao enviar o texto ao vivo", exc_info=True)
                continue
            if ev.get("type") == "result":
                result_ev = ev
            elif ev.get("type") == "assistant":
                for block in (ev.get("message") or {}).get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                        texts.append(block["text"])
                if progress:
                    for label in describe_event(ev):
                        now = time.time()
                        if label != last_label and now - last_emit >= PROGRESS_MIN_GAP_S:
                            try:
                                progress(label)
                            except Exception:
                                _log.warning("Falha ao enviar progresso", exc_info=True)
                            last_emit, last_label = now, label
        proc.wait()
    finally:
        fim.set()
        try:
            proc.stdout.close()  # type: ignore[union-attr]
        except (OSError, ValueError):
            pass  # já estava fechada: nada a fazer
    dur = round(time.time() - t0, 2)
    if parou["motivo"]:
        return SessionResult(False, error_type="timeout", error_detail=parou["motivo"], session_id=session_id, duration_s=dur)
    text = ""
    is_error = proc.returncode != 0
    if result_ev is not None:
        text = str(result_ev.get("result") or "").strip()
        is_error = is_error or bool(result_ev.get("is_error"))
    if not text:
        text = "\n".join(texts).strip()
    if is_error or not text:
        detail = (text or " ".join(noise) or f"código de saída {proc.returncode}")[:240]
        return SessionResult(False, error_type=_classify(detail), error_detail=redact(detail), session_id=session_id, duration_s=dur,
                             denials=[d for d in ((result_ev or {}).get("permission_denials") or []) if isinstance(d, dict)] or None)
    cost = result_ev.get("total_cost_usd") if result_ev else None
    negadas = [d for d in ((result_ev or {}).get("permission_denials") or []) if isinstance(d, dict)]
    return SessionResult(True, text=text, session_id=session_id, duration_s=dur,
                         cost_usd=cost if isinstance(cost, (int, float)) else None, resumed=bool(resume_id),
                         denials=negadas or None)


def run(prompt: str, cwd: Path, user_id: str, project: str, timeout: int,
        progress: Callable[[str], None] | None = None, store: SessionStore | None = None,
        mode: str = "executar", max_total: int | None = None) -> SessionResult:
    """Executa o pedido em sessão contínua. Se a retomada falhar, tenta de novo uma vez com sessão nova."""
    binary = _binary()
    if not binary:
        return SessionResult(False, error_type="not_installed", error_detail="CLI do Claude não encontrado")
    st = store or SessionStore()
    key = st.make_key(user_id, project, cwd)
    try:
        resume = st.get(key)
    except sqlite3.Error:
        _log.warning("Banco de sessões indisponível; seguindo sem memória.", exc_info=True)
        resume = None
    perm = permissions.flags_cli(mode, ALLOWED_EXTRA.get(), _suporta_prompts_none(binary))
    res = _run_once(binary, prompt, Path(cwd), resume, timeout, progress, perm, max_total)
    if not res.ok and resume and res.error_type in ("error",):
        _log.warning("Retomada da sessão falhou (%s); recomeçando com sessão nova.", res.error_detail[:120])
        try:
            st.forget(key)
        except sqlite3.Error:
            pass
        res = _run_once(binary, prompt, Path(cwd), None, timeout, progress, perm, max_total)
    if res.denials:
        sink = DENIALS.get()
        if sink is not None:
            sink.extend(res.denials)
        _log.warning("Permissão negada a %d ação(ões): %s", len(res.denials), ", ".join(str(d.get("tool_name")) for d in res.denials))
    if res.ok and res.session_id:
        try:
            st.save(key, res.session_id)
        except sqlite3.Error:
            _log.warning("Não foi possível salvar a sessão.", exc_info=True)
    _log.info("Sessão CLI: ok=%s retomada=%s duração=%.1fs custo=%s erro=%s", res.ok, res.resumed, res.duration_s, res.cost_usd, res.error_type or "-")
    return res
