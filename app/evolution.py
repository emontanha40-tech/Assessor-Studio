"""Evolução real dos agentes (Sala de Evolução).

Diferente da versão antiga (4 frases fixas), aqui:
1. As propostas nascem de FATOS lidos de `data/jobs.db` (erros, interrupções, selos de QA), com evidência.
2. Uma proposta aprovada entra em PROVA: a habilidade vale na hora, mas a nota do agente só sobe
   depois que o indicador melhora de fato (`comprovada`). Se piorar ou não mudar, a habilidade é retirada.
3. As lições comprovadas são entregues aos outros agentes (`lessons_digest`), que as recebem no prompt.

Módulo sem dependência de FastAPI (fácil de testar).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any

from app.logging_setup import get_logger

_log = get_logger(__name__)

WINDOW_DAYS = 14
MIN_JOBS_FOR_PROOF = 10
MIN_SEALS_FOR_PROOF = 5
NO_DATA_AFTER_DAYS = 30
INTERRUPTED_LIKE = "Serviço reiniciado%"

STATUS_PENDING = "pendente"
STATUS_TRIAL = "em_prova"
STATUS_PROVEN = "comprovada"
STATUS_NO_EFFECT = "sem_efeito"
STATUS_REVERTED = "revertida"
STATUS_NO_DATA = "sem_dados"


def score_to_level(score: int) -> str:
    if score >= 95:
        return "Principal"
    if score >= 85:
        return "Sênior"
    if score >= 70:
        return "Pleno"
    return "Básico"


def _stamp(ts: float) -> str:
    return time.strftime("%d/%m %H:%M UTC", time.gmtime(ts))


# ---------- arquivos (escrita atômica) ----------

def _read_json(fp: Path, default: Any) -> Any:
    if not fp.is_file():
        return default
    try:
        return json.loads(fp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _log.warning("Arquivo JSON ilegível: %s", fp, exc_info=True)
        return default


def _write_json(fp: Path, data: Any) -> None:
    tmp = fp.with_suffix(fp.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, fp)


def load_log(agents_dir: Path) -> list[dict[str, Any]]:
    data = _read_json(agents_dir / "evolution_log.json", [])
    return data if isinstance(data, list) else []


def save_log(agents_dir: Path, items: list[dict[str, Any]]) -> None:
    _write_json(agents_dir / "evolution_log.json", items)


def load_registry(agents_dir: Path) -> list[dict[str, Any]]:
    data = _read_json(agents_dir / "registry.json", [])
    return data if isinstance(data, list) else []


def save_registry(agents_dir: Path, agents: list[dict[str, Any]]) -> None:
    _write_json(agents_dir / "registry.json", agents)


# ---------- leitura dos fatos reais ----------

def _query(db_path: Path, sql: str, params: tuple = ()) -> list[tuple]:
    try:
        with sqlite3.connect(str(db_path), timeout=3) as conn:
            return conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return []  # tabela ainda não existe (ex.: sem selos de QA): trata como "sem dados"


def collect_signals(db_path: Path, now: float, window_days: int = WINDOW_DAYS) -> dict[str, Any]:
    since = now - window_days * 86400
    jobs = _query(db_path, "SELECT status, COUNT(*) FROM chat_jobs WHERE created_at>=? GROUP BY status", (since,))
    by_status = {s: n for s, n in jobs}
    interrupted = _query(db_path, "SELECT COUNT(*) FROM chat_jobs WHERE created_at>=? AND error LIKE ?", (since, INTERRUPTED_LIKE))
    errs = _query(
        db_path,
        "SELECT error FROM chat_jobs WHERE status='error' AND created_at>=? AND COALESCE(error,'') NOT LIKE ?",
        (since, INTERRUPTED_LIKE),
    )
    norm = Counter(re.sub(r"\d+", "N", (e[0] or "").strip())[:90] for e in errs if e[0])
    qa = _query(db_path, "SELECT project, status, COUNT(*) FROM qa_seals WHERE created_at>=? GROUP BY project, status", (since,))
    qa_alert: dict[str, int] = {}
    qa_pending: dict[str, int] = {}
    for proj, st, n in qa:
        if st == "QA_ALERTA":
            qa_alert[proj or "?"] = n
        elif st == "QA_PENDENTE_OU_ERRO":
            qa_pending[proj or "?"] = n
    total = sum(by_status.values())
    return {
        "total_jobs": total,
        "done_jobs": by_status.get("done", 0),
        "error_jobs": by_status.get("error", 0),
        "interrupted": interrupted[0][0] if interrupted else 0,
        "repeated_errors": [(m, n) for m, n in norm.most_common(3) if n >= 3],
        "qa_alert": qa_alert,
        "qa_pending": qa_pending,
    }


def window_metric(db_path: Path, metric: str, t0: float, t1: float) -> tuple[int, int]:
    """Devolve (ocorrências, total) de um indicador entre t0 e t1."""
    if metric == "qa_alerta":
        rows = _query(db_path, "SELECT SUM(status='QA_ALERTA'), COUNT(*) FROM qa_seals WHERE created_at>=? AND created_at<?", (t0, t1))
    elif metric == "interrupcoes":
        rows = _query(
            db_path,
            "SELECT SUM(COALESCE(error,'') LIKE ?), COUNT(*) FROM chat_jobs WHERE created_at>=? AND created_at<?",
            (INTERRUPTED_LIKE, t0, t1),
        )
    else:  # "erros"
        rows = _query(
            db_path,
            "SELECT SUM(status='error' AND COALESCE(error,'') NOT LIKE ?), COUNT(*) FROM chat_jobs WHERE created_at>=? AND created_at<?",
            (INTERRUPTED_LIKE, t0, t1),
        )
    if not rows:
        return 0, 0
    return int(rows[0][0] or 0), int(rows[0][1] or 0)


# ---------- geração de propostas (cada uma com evidência) ----------

def build_candidates(sig: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    done, err, total = sig["done_jobs"], sig["error_jobs"], sig["total_jobs"]

    if sig["qa_alert"]:
        proj = ", ".join(f"{p} ({n})" for p, n in sorted(sig["qa_alert"].items(), key=lambda x: -x[1])[:3])
        out.append({
            "rule": "qa_alerta", "metric": "qa_alerta", "from_id": "guardiao-qa", "target_id": "assessor-senior",
            "new_skill": "Corrigir falha de QA antes de entregar", "score_delta": 2,
            "insight": "O teste real reprovou entregas recentes. Antes de dizer 'pronto', rodar o teste e corrigir o que falhou.",
            "evidence": [f"QA_ALERTA nos últimos {WINDOW_DAYS} dias em: {proj}"],
        })
    if sig["qa_pending"]:
        proj = ", ".join(f"{p} ({n})" for p, n in sorted(sig["qa_pending"].items(), key=lambda x: -x[1])[:3])
        out.append({
            "rule": "sem_teste", "metric": "qa_alerta", "from_id": "guardiao-qa", "target_id": "assessor-senior",
            "new_skill": "Criar testes mínimos em projetos sem teste", "score_delta": 2,
            "insight": "Há entregas sem teste que as valide. Criar ao menos um teste básico por projeto antes de entregar.",
            "evidence": [f"Selo pendente/sem teste em: {proj}"],
        })
    if sig["interrupted"] >= 2:
        out.append({
            "rule": "interrupcoes", "metric": "interrupcoes", "from_id": "assessor-senior", "target_id": "publicador",
            "new_skill": "Esperar tarefas terminarem antes de reiniciar o serviço", "score_delta": 3,
            "insight": "Reinícios estão derrubando tarefas em andamento. Só reiniciar após o aviso de que não há tarefa rodando.",
            "evidence": [f"{sig['interrupted']} tarefa(s) interrompidas por reinício em {WINDOW_DAYS} dias"],
        })
    if total >= 8 and err / total >= 0.25:
        out.append({
            "rule": "taxa_erro", "metric": "erros", "from_id": "mentalista", "target_id": "seletor-ia",
            "new_skill": "Rever a escolha de modelo quando a tarefa falha", "score_delta": 3,
            "insight": "Muitas tarefas terminam em erro. Cruzar o histórico para escolher um modelo mais forte nos tipos que falham.",
            "evidence": [f"{err} erro(s) em {total} tarefas ({round(100 * err / total)}%)"],
        })
    for msg, n in sig["repeated_errors"]:
        slug = re.sub(r"[^a-z0-9]+", "-", msg.lower()).strip("-")[:30]
        out.append({
            "rule": f"erro_repetido:{slug}", "metric": "erros", "from_id": "guardiao-qa", "target_id": "assessor-senior",
            "new_skill": f"Evitar erro recorrente: {msg[:50]}", "score_delta": 2,
            "insight": "O mesmo erro se repete. Registrar a causa e adicionar uma verificação para ele não voltar.",
            "evidence": [f"'{msg}' apareceu {n} vezes"],
        })
    return out


def run_retrospective(db_path: Path, agents_dir: Path, now: float | None = None) -> dict[str, Any]:
    t = now if now is not None else time.time()
    evaluate_trials(db_path, agents_dir, t)
    sig = collect_signals(db_path, t)
    by_id = {str(a.get("id")): a for a in load_registry(agents_dir)}
    log = load_log(agents_dir)
    known = {(p.get("target_id"), p.get("rule"), p.get("new_skill")) for p in log if p.get("rule")}
    created: list[dict[str, Any]] = []
    for c in build_candidates(sig):
        if c["target_id"] not in by_id or (c["target_id"], c["rule"], c["new_skill"]) in known:
            continue
        prop = {
            "id": f"evo-{int(t * 1000)}-{len(created)}-{c['target_id'][:6]}",
            "created_at": _stamp(t), "created_ts": t,
            "from_id": c["from_id"], "from_name": by_id.get(c["from_id"], {}).get("name", c["from_id"]),
            "target_id": c["target_id"], "target_name": by_id[c["target_id"]].get("name", c["target_id"]),
            "new_skill": c["new_skill"], "insight": c["insight"], "score_delta": c["score_delta"],
            "rule": c["rule"], "metric": c["metric"], "evidence": c["evidence"],
            "status": STATUS_PENDING,
        }
        log.append(prop)
        created.append(prop)
    if created:
        save_log(agents_dir, log)
        _log.info("Retrospectiva: %d proposta(s) nova(s) baseadas em fatos reais.", len(created))
    return {"created": created, "signals": sig, "proposals": list(reversed(log))}


# ---------- aprovação e prova ----------

def approve(prop_id: str, db_path: Path, agents_dir: Path, now: float | None = None) -> dict[str, Any]:
    """Aprova: a habilidade vale já, mas a nota só sobe quando a melhoria for comprovada."""
    t = now if now is not None else time.time()
    log = load_log(agents_dir)
    prop = next((p for p in log if p.get("id") == prop_id), None)
    if prop is None:
        raise KeyError("Proposta não encontrada")
    if prop.get("status") != STATUS_PENDING:
        return {"already": True, "proposal": prop, "agent": None}
    agents = load_registry(agents_dir)
    agent = next((a for a in agents if a.get("id") == prop.get("target_id")), None)
    if agent is None:
        raise LookupError("Agente alvo não encontrado no registry")
    skills = list(agent.get("skills") or [])
    if prop["new_skill"] not in skills:
        skills.append(prop["new_skill"])
    agent["skills"] = skills
    metric = prop.get("metric") or "erros"
    b_count, b_total = window_metric(db_path, metric, t - WINDOW_DAYS * 86400, t)
    prop.update({
        "status": STATUS_TRIAL, "approved_at": _stamp(t), "approved_ts": t,
        "baseline": {"count": b_count, "total": b_total},
    })
    save_registry(agents_dir, agents)
    save_log(agents_dir, log)
    return {"already": False, "proposal": prop, "agent": agent}


def evaluate_trials(db_path: Path, agents_dir: Path, now: float | None = None) -> list[dict[str, Any]]:
    """Fecha as provas que já têm dados suficientes. Devolve as propostas que mudaram de status."""
    t = now if now is not None else time.time()
    log = load_log(agents_dir)
    trials = [p for p in log if p.get("status") == STATUS_TRIAL and p.get("approved_ts")]
    if not trials:
        return []
    agents = load_registry(agents_dir)
    by_id = {a.get("id"): a for a in agents}
    changed: list[dict[str, Any]] = []
    for p in trials:
        metric = p.get("metric") or "erros"
        a_count, a_total = window_metric(db_path, metric, p["approved_ts"], t + 1)
        need = MIN_SEALS_FOR_PROOF if metric == "qa_alerta" else MIN_JOBS_FOR_PROOF
        base = p.get("baseline") or {}
        b_rate = (base.get("count", 0) / base["total"]) if base.get("total") else 0.0
        agent = by_id.get(p.get("target_id"))
        if a_total < need:
            if t - p["approved_ts"] > NO_DATA_AFTER_DAYS * 86400:
                p["status"] = STATUS_NO_DATA
                p["result"] = f"Poucos dados ({a_total}) em {NO_DATA_AFTER_DAYS} dias: habilidade mantida, nota não alterada."
                changed.append(p)
            continue
        a_rate = a_count / a_total
        p["after"] = {"count": a_count, "total": a_total}
        p["closed_at"] = _stamp(t)
        if a_rate < b_rate or (a_count == 0 and b_rate > 0):
            p["status"] = STATUS_PROVEN
            p["result"] = f"Melhorou: {round(100 * b_rate)}% → {round(100 * a_rate)}%."
            if agent is not None:
                score = min(100, int(agent.get("level_score") or 75) + int(p.get("score_delta") or 2))
                agent["level_score"], agent["level"] = score, score_to_level(score)
        else:
            p["status"] = STATUS_REVERTED if a_rate > b_rate else STATUS_NO_EFFECT
            p["result"] = f"Sem melhora: {round(100 * b_rate)}% → {round(100 * a_rate)}%. Habilidade retirada."
            if agent is not None:
                agent["skills"] = [s for s in (agent.get("skills") or []) if s != p.get("new_skill")]
        changed.append(p)
    if changed:
        save_registry(agents_dir, agents)
        save_log(agents_dir, log)
        for p in changed:
            _log.info("Prova de evolução '%s' -> %s (%s)", p.get("new_skill"), p["status"], p.get("result"))
    return changed


# ---------- comunicação entre agentes ----------

def lessons_digest(agents_dir: Path, max_chars: int = 900) -> str:
    """Texto curto com as lições da equipe, para entrar no prompt dos outros agentes."""
    log = load_log(agents_dir)
    proven = [p for p in log if p.get("status") == STATUS_PROVEN][-4:]
    trial = [p for p in log if p.get("status") == STATUS_TRIAL][-3:]
    if not proven and not trial:
        return ""
    lines = ["[LIÇÕES DA EQUIPE — aprendidas com fatos reais]"]
    for p in proven:
        lines.append(f"- (comprovada) {p.get('from_name')} → {p.get('target_name')}: {p.get('new_skill')}. {p.get('result', '')}")
    for p in trial:
        lines.append(f"- (em teste) {p.get('from_name')} → {p.get('target_name')}: {p.get('new_skill')}. {p.get('insight', '')}")
    return "\n".join(lines)[:max_chars]
