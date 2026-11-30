"""Cérebro Executivo do CEO (Connect — Soluções Tecnológicas).

Pluga 5 conexões estritamente aditivas e somente leitura no contexto de decisão do CEO:
1. Memória real dos projetos (STATUS_ATUAL.md / STATUS.md dos 6 projetos Connect).
2. Radar de saúde dos serviços (systemd / portas locais, somente leitura, sem tocar em pastoreio.app.br).
3. Regras de Ouro de Engenharia e Segurança.
4. Observabilidade e cota (uso de agentes, tempo médio de entrega e saúde dos MCPs).
5. Selo de QA / Guardião (só reportar 'pronto' quando teste real da Sala de Programação confirmar OK).
"""

from __future__ import annotations

from app.config import PROJECTS_ROOT, STUDIO_ROOT
from app.logging_setup import get_logger
_log = get_logger(__name__)

import json
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

from app import mcp_observability, observability

WORKSPACE_ROOT = PROJECTS_ROOT
DEFAULT_JOBS_DB = Path(__file__).resolve().parent.parent / "data" / "jobs.db"

CEO_MONITORED_PROJECTS: tuple[tuple[str, str], ...] = (
    ("Agiliza AI", "Agiliza-AI"),
    ("Studio Visual Pro", "studio-visual-pro"),
    ("Studio Real Face", "Studio-Real-Face"),
    ("Pastor One", "Pastor-One"),
    ("PixCard", "pixcard"),
    ("Assessor-Studio", "Assessor-Studio"),
)

_SYSTEM_UNITS: tuple[tuple[str, str], ...] = (
    ("Assessor-Studio", "assessor-studio.service"),
    ("Telegram Bot", "antigravity-telegram-bot.service"),
)
_USER_UNITS: tuple[tuple[str, str], ...] = (
    ("Agiliza AI", "agiliza-ai.service"),
    ("Studio Visual Pro", "studio-visual-pro.service"),
    ("Púlpito IASD", "pulpito-iasd.service"),
)

_IPV4_RE = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?::\d{1,5})?\b"
)
_SECRET_EXTRA_RE = re.compile(
    r"(?i)((?:senha|password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|pin)\s*[=:]\s*)([^\s,;\"']+)"
)
_PASTOREIO_DOMAIN_RE = re.compile(r"(?i)pastoreio\.app\.br")

_QA_FAIL_MARKERS = (
    "rollback",
    "merge bloqueado",
    "bloqueado pelo guardião",
    "erro de sintaxe",
    "falhou",
    "qa falhou",
    "⚠️",
)
_QA_OK_MARKERS = (
    "qa ok",
    "sintaxe e qa ok",
    "aprovado",
    "testes passando",
    "ok",
)

GOLDEN_RULES_TEXT = (
    "REGRAS DE OURO DE ENGENHARIA E SEGURANÇA (OBRIGATÓRIAS NA TOMADA DE DECISÃO):\n"
    "- Evolução estritamente aditiva: nunca quebrar nem remover o que já funciona em produção.\n"
    "- Bloqueio de dados fictícios: usar apenas dados reais; jamais inventar métricas, mocks ou status falsos.\n"
    "- Proteção de credenciais e privacidade: nunca expor senhas, tokens, chaves, segredos ou IPs nas respostas ao fundador.\n"
    "- Proteção de produção: nunca tocar em serviços de produção sensíveis (ex.: pastoreio.app.br) nem autorizar ações destrutivas sem confirmação explícita."
)

QA_SEAL_RULE_TEXT = (
    "SELO DE QA / GUARDIÃO (OBRIGATÓRIO):\n"
    "- Você SÓ pode reportar 'pronto', 'concluído' ou 'entregue' ao fundador quando o teste real da Sala de Programação confirmar OK (status QA_OK).\n"
    "- Se o último job estiver em andamento, com erro, com alerta do Guardião ou sem confirmação de QA, informe claramente que ainda está em validação pelo time."
)


def sanitize_ceo_text(text: str) -> str:
    """Remove segredos, tokens, IPs e referências a produção sensível antes de enviar ao prompt ou ao fundador."""
    if not text:
        return ""
    out = mcp_observability._redact_secrets(str(text))
    out = _SECRET_EXTRA_RE.sub(r"\1[REDACTED]", out)
    out = _IPV4_RE.sub("[oculto]", out)
    out = _PASTOREIO_DOMAIN_RE.sub("[producao-protegida]", out)
    return out


def _compact_markdown(raw: str, max_chars: int = 220) -> str:
    lines: list[str] = []
    for ln in raw.splitlines():
        clean = ln.strip()
        if not clean or clean.startswith("---"):
            continue
        if clean.startswith("#"):
            clean = clean.lstrip("#").strip()
            if not clean:
                continue
        clean = re.sub(r"\s+", " ", clean)
        lines.append(clean)
        if sum(len(x) for x in lines) >= max_chars + 60:
            break
    joined = " | ".join(lines)
    joined = sanitize_ceo_text(joined)
    if len(joined) > max_chars:
        joined = joined[: max_chars - 1].rstrip() + "…"
    return joined


def collect_projects_memory(workspace_root: Path | None = None) -> list[dict[str, str]]:
    """Conexão 1: lê STATUS_ATUAL.md / STATUS.md (somente leitura) dos 6 projetos Connect."""
    root = workspace_root or WORKSPACE_ROOT
    items: list[dict[str, str]] = []
    for label, folder in CEO_MONITORED_PROJECTS:
        pdir = root / folder
        if not pdir.is_dir() and folder == "Assessor-Studio":
            cand_self = Path(__file__).resolve().parent.parent
            if cand_self.is_dir():
                pdir = cand_self
        if not pdir.is_dir() and root.is_dir():
            try:
                for child in root.iterdir():
                    if child.name.lower() == folder.lower() and child.is_dir():
                        pdir = child
                        break
            except Exception:
                _log.warning("Falha ignorada em collect_projects_memory", exc_info=True)
        chosen_file = None
        for fname in ("STATUS_ATUAL.md", "STATUS.md"):
            cand = pdir / fname
            if cand.is_file():
                chosen_file = cand
                break
        if chosen_file is None:
            items.append({"projeto": label, "fonte": "indisponível", "resumo": "Sem arquivo de status registrado."})
            continue
        try:
            raw = chosen_file.read_text(encoding="utf-8", errors="ignore")[:3000]
            resumo = _compact_markdown(raw, max_chars=220) or "Status vazio."
            items.append({"projeto": label, "fonte": chosen_file.name, "resumo": resumo})
        except Exception as _exc:
            _log.warning("Falha tratada em collect_projects_memory: %r", _exc)
            _log.debug("Detalhe da falha em collect_projects_memory", exc_info=True)
            items.append({"projeto": label, "fonte": "erro", "resumo": "Não foi possível ler o status atual."})
    return items


def _check_systemd_unit(unit: str, user_scope: bool = False) -> str:
    """Consulta somente leitura via systemctl is-active (nunca altera estado)."""
    if "pastoreio" in unit.lower():
        return "ignorado"
    cmd = ["systemctl"]
    env = None
    if user_scope:
        cmd.append("--user")
        uid = os.getuid()
        env = {
            **os.environ,
            "XDG_RUNTIME_DIR": f"/run/user/{uid}",
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{uid}/bus",
        }
    cmd.extend(["is-active", unit])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1.5, env=env)
        state = (proc.stdout or proc.stderr or "").strip().splitlines()
        return state[0].strip() if state else ("active" if proc.returncode == 0 else "inactive")
    except Exception as _exc:
        _log.debug("Falha tratada em _check_systemd_unit: %r", _exc)
        _log.debug("Detalhe da falha em _check_systemd_unit", exc_info=True)
        return "indisponivel"


def collect_services_radar(health_timeout: float = 0.6) -> dict[str, Any]:
    """Conexão 2: radar somente leitura de saúde dos serviços (systemd + portas locais), sem pastoreio.app.br."""
    health = observability.check_all_projects_health(timeout=health_timeout)
    apps: list[dict[str, Any]] = []
    for row in health.get("projetos") or []:
        proj = str(row.get("projeto") or "")
        svc = str(row.get("service") or "")
        if "pastoreio" in proj.lower() or "pastoreio" in svc.lower():
            continue
        apps.append(
            {
                "projeto": str(row.get("label") or proj),
                "online": bool(row.get("online")),
                "latency_ms": row.get("latency_ms"),
            }
        )

    systemd_status: list[dict[str, str]] = []
    for label, unit in _SYSTEM_UNITS:
        systemd_status.append({"servico": label, "estado": _check_systemd_unit(unit, user_scope=False)})
    for label, unit in _USER_UNITS:
        systemd_status.append({"servico": label, "estado": _check_systemd_unit(unit, user_scope=True)})

    return {
        "apps_online": sum(1 for a in apps if a["online"]),
        "apps_total": len(apps),
        "apps": apps,
        "systemd": systemd_status,
    }


def _evaluate_job_qa(status: str, step_label: str, result_json: str | None, error: str | None,
                     seal_status: str | None = None) -> str:
    """Classifica o Selo de QA/Guardião de um job da Sala de Programação.

    QA_OK exige selo real registrado por app/qa_seal.py (teste executado e aprovado).
    Job 'done' sem selo (ausência de teste) fica QA_PENDENTE_OU_ERRO.
    """
    st = (status or "").lower().strip()
    if st in ("running", "queued"):
        return "EM_ANDAMENTO"
    if st != "done" or error:
        # job interrompido por reinício de serviço e depois revalidado com teste real
        interrupted = st == "error" and "reiniciado" in (error or "").lower()
        if not (interrupted and seal_status):
            return "QA_PENDENTE_OU_ERRO"
        result_json, step_label = None, ""
    if seal_status not in ("QA_OK", "QA_ALERTA", "QA_PENDENTE_OU_ERRO"):
        return "QA_PENDENTE_OU_ERRO"
    if seal_status != "QA_OK":
        return seal_status
    reply_txt = ""
    if result_json:
        try:
            parsed = json.loads(result_json)
            if isinstance(parsed, dict):
                reply_txt = str(parsed.get("reply") or "")
        except Exception as _exc:
            _log.warning("Falha tratada em _evaluate_job_qa: %r", _exc)
            _log.debug("Detalhe da falha em _evaluate_job_qa", exc_info=True)
            reply_txt = str(result_json)
    combined = f"{step_label or ''} {reply_txt}".lower()
    if any(m in combined for m in _QA_FAIL_MARKERS):
        return "QA_ALERTA"
    return "QA_OK"


def collect_observability_and_qa(jobs_db_path: Path | None = None) -> dict[str, Any]:
    """Conexões 4 e 5: métricas de agentes/cota/MCP e Selo de QA/Guardião por projeto."""
    db_path = jobs_db_path or DEFAULT_JOBS_DB

    # Saúde dos MCPs
    try:
        mcp_tools = mcp_observability.listar_ferramentas()
        mcp_count = len(mcp_tools)
        mcp_ok = mcp_count > 0
    except Exception as _exc:
        _log.warning("Falha tratada em collect_observability_and_qa: %r", _exc)
        _log.debug("Detalhe da falha em collect_observability_and_qa", exc_info=True)
        mcp_count = 0
        mcp_ok = False

    total_recent = 0
    done_count = 0
    running_count = 0
    error_count = 0
    quota_alerts = 0
    durations: list[float] = []
    qa_by_project: dict[str, str] = {}

    if db_path.is_file():
        try:
            with sqlite3.connect(str(db_path), timeout=2) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS qa_seals (job_id TEXT PRIMARY KEY, project TEXT, "
                    "status TEXT NOT NULL, detail TEXT, created_at REAL NOT NULL)"
                )
                rows = conn.execute(
                    "SELECT j.project, j.status, j.step_label, j.result_json, j.error, j.created_at, j.updated_at, "
                    "s.status AS seal_status FROM chat_jobs j LEFT JOIN qa_seals s ON s.job_id = j.job_id "
                    "ORDER BY j.updated_at DESC LIMIT 30"
                ).fetchall()
            total_recent = len(rows)
            for row in rows:
                st = str(row["status"] or "").lower()
                proj = str(row["project"] or "Geral").strip() or "Geral"
                err = str(row["error"] or "")
                if st == "done":
                    done_count += 1
                    try:
                        dur = float(row["updated_at"]) - float(row["created_at"])
                        if 0 <= dur <= 7200:
                            durations.append(dur)
                    except Exception:
                        _log.warning("Falha ignorada em collect_observability_and_qa", exc_info=True)
                elif st in ("running", "queued"):
                    running_count += 1
                else:
                    error_count += 1
                if err and any(k in err.lower() for k in ("quota", "cota", "429", "rate limit", "exhausted")):
                    quota_alerts += 1
                if proj not in qa_by_project:
                    qa_by_project[proj] = _evaluate_job_qa(
                        st,
                        str(row["step_label"] or ""),
                        row["result_json"],
                        err or None,
                        row["seal_status"],
                    )
        except Exception:
            _log.warning("Falha ignorada em collect_observability_and_qa", exc_info=True)

    avg_delivery_s = round(sum(durations) / len(durations), 1) if durations else None
    return {
        "mcp_ok": mcp_ok,
        "mcp_tools_count": mcp_count,
        "jobs_recent_total": total_recent,
        "jobs_done": done_count,
        "jobs_running": running_count,
        "jobs_error": error_count,
        "avg_delivery_s": avg_delivery_s,
        "quota_alerts": quota_alerts,
        "qa_by_project": qa_by_project,
    }


def qa_guard_reply(reply: str, qa_by_project: dict[str, str]) -> str:
    """Se a resposta do CEO declara 'pronto' sem QA_OK no(s) projeto(s) citado(s)/mais recentes, anexa aviso 'em validação'."""
    if not reply or not qa_by_project:
        return reply
    low = reply.lower()
    if not re.search(r"\b(pronto|prontos|conclu[ií]d[oa]s?|entregue|entregues)\b", low) or "em validação" in low:
        return reply
    cited = {p: s for p, s in qa_by_project.items() if p.lower().replace("-", " ") in low.replace("-", " ")}
    scope = cited or qa_by_project
    if all(s == "QA_OK" for s in scope.values()):
        return reply
    return reply + "\n\n⏳ Em validação: o Selo de QA ainda não confirmou teste real OK (QA_OK) — não considere entregue."


def build_ceo_brain_context(
    workspace_root: Path | None = None,
    jobs_db_path: Path | None = None,
    health_timeout: float = 0.6,
) -> dict[str, Any]:
    """Monta o pacote completo das 5 conexões do cérebro do CEO (somente leitura, sanitizado)."""
    projects_mem = collect_projects_memory(workspace_root=workspace_root)
    radar = collect_services_radar(health_timeout=health_timeout)
    obs_qa = collect_observability_and_qa(jobs_db_path=jobs_db_path)

    mem_lines = [f"- {p['projeto']}: {p['resumo']}" for p in projects_mem]
    app_parts = [f"{a['projeto']}={'ONLINE' if a['online'] else 'OFFLINE'}" for a in radar["apps"]]
    svc_parts = [f"{s['servico']}={s['estado']}" for s in radar["systemd"]]
    qa_parts = [f"{proj}:{st}" for proj, st in list(obs_qa["qa_by_project"].items())[:8]]

    avg_txt = f"{obs_qa['avg_delivery_s']}s" if obs_qa["avg_delivery_s"] is not None else "sem histórico"
    quota_txt = "normal" if obs_qa["quota_alerts"] == 0 else f"{obs_qa['quota_alerts']} alerta(s) recente(s)"
    mcp_txt = f"OK ({obs_qa['mcp_tools_count']} ferramentas ativas)" if obs_qa["mcp_ok"] else "indisponível"

    prompt_block = (
        "CONEXÃO 1 — MEMÓRIA REAL DOS PROJETOS CONNECT:\n"
        + "\n".join(mem_lines)
        + "\n\n"
        + "CONEXÃO 2 — RADAR DE SAÚDE DOS SERVIÇOS (SOMENTE LEITURA):\n"
        + f"- Apps ({radar['apps_online']}/{radar['apps_total']} online): "
        + (", ".join(app_parts) if app_parts else "sem leitura")
        + "\n"
        + f"- Serviços systemd: "
        + (", ".join(svc_parts) if svc_parts else "sem leitura")
        + "\n\n"
        + "CONEXÃO 3 — "
        + GOLDEN_RULES_TEXT
        + "\n\n"
        + "CONEXÃO 4 — OBSERVABILIDADE, COTA E MCP:\n"
        + f"- MCP Hub: {mcp_txt}\n"
        + f"- Sala de Programação (recentes): {obs_qa['jobs_done']} concluídos, {obs_qa['jobs_running']} em andamento, {obs_qa['jobs_error']} erro(s) | tempo médio: {avg_txt} | cota: {quota_txt}\n\n"
        + "CONEXÃO 5 — "
        + QA_SEAL_RULE_TEXT
        + "\n"
        + "- Status real do Selo de QA por projeto: "
        + (", ".join(qa_parts) if qa_parts else "nenhum job recente registrado")
    )

    lessons = ""
    try:
        from app import evolution

        lessons = evolution.lessons_digest(STUDIO_ROOT / "agents")
    except Exception:
        _log.warning("Falha ao ler as lições da equipe para o CEO", exc_info=True)
    if lessons:
        prompt_block += "\n\nCONEXÃO 6 — " + lessons.replace("[LIÇÕES DA EQUIPE — aprendidas com fatos reais]", "LIÇÕES DA EQUIPE (aprendidas com fatos reais):", 1)

    prompt_block = sanitize_ceo_text(prompt_block)
    return {
        "projects_memory": projects_mem,
        "services_radar": radar,
        "observability_qa": obs_qa,
        "prompt_block": prompt_block,
        "generated_at": time.time(),
    }
