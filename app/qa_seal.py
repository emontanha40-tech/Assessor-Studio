"""Selo de Qualidade automático da Sala de Programação.

Ao final de cada job roda um teste REAL (compilação + suíte de testes) do projeto e
registra o resultado em `qa_seals` (data/jobs.db). QA_OK só existe se o teste passou de verdade.

Status: QA_OK | QA_ALERTA (teste/sintaxe falhou) | QA_PENDENTE_OU_ERRO (sem teste, timeout ou erro).
Estritamente aditivo: tabela própria, nunca altera `chat_jobs`.
"""
from __future__ import annotations

from app.config import PROJECTS_ROOT
from app.logging_setup import get_logger
_log = get_logger(__name__)

import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

WORKSPACE_ROOT = PROJECTS_ROOT
DEFAULT_JOBS_DB = Path(__file__).resolve().parent.parent / "data" / "jobs.db"
QA_TIMEOUT_S = 240

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS qa_seals ("
    "job_id TEXT PRIMARY KEY, project TEXT, status TEXT NOT NULL, detail TEXT, created_at REAL NOT NULL)"
)


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def resolve_project_dir(project: str, workspace_root: Path | None = None) -> Path | None:
    root = workspace_root or WORKSPACE_ROOT
    key = _norm(project)
    if not key or not root.is_dir():
        return None
    for d in sorted(root.iterdir()):
        if d.is_dir() and _norm(d.name) == key:
            return d
    return None


def run_real_qa(project_dir: Path | None, timeout: int = QA_TIMEOUT_S) -> tuple[str, str]:
    """Executa teste real. Retorna (status, detalhe curto)."""
    if project_dir is None or not project_dir.is_dir():
        return "QA_PENDENTE_OU_ERRO", "pasta do projeto não encontrada"
    py_files = [str(p) for p in project_dir.glob("app/*.py")]
    if py_files:
        try:
            c = subprocess.run([sys.executable, "-m", "py_compile", *py_files],
                               capture_output=True, text=True, timeout=60, cwd=str(project_dir))
        except Exception as exc:
            _log.warning("Falha tratada em run_real_qa: %r", exc)
            _log.debug("Detalhe da falha em run_real_qa", exc_info=True)
            return "QA_PENDENTE_OU_ERRO", f"falha ao compilar: {str(exc)[:120]}"
        if c.returncode != 0:
            return "QA_ALERTA", "erro de sintaxe: " + (c.stderr or "")[-160:].strip()
    tests_dir = project_dir / "tests"
    if not tests_dir.is_dir() or not any(tests_dir.glob("test_*.py")):
        return "QA_PENDENTE_OU_ERRO", "projeto sem testes automatizados"
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
                           capture_output=True, text=True, timeout=timeout, cwd=str(project_dir))
    except subprocess.TimeoutExpired:
        return "QA_PENDENTE_OU_ERRO", f"teste excedeu {timeout}s"
    except Exception as exc:
        _log.warning("Falha tratada em run_real_qa: %r", exc)
        _log.debug("Detalhe da falha em run_real_qa", exc_info=True)
        return "QA_PENDENTE_OU_ERRO", f"falha ao rodar testes: {str(exc)[:120]}"
    # unittest (stdlib, sempre disponível) escreve o resumo em stderr: "Ran N tests" + "OK"/"FAILED"
    out = ((r.stderr or "") + (r.stdout or "")).strip().splitlines()
    m = re.search(r"Ran (\d+) tests?", "\n".join(out))
    n = int(m.group(1)) if m else 0
    if n == 0:
        return "QA_PENDENTE_OU_ERRO", "nenhum teste coletado"
    last = out[-1] if out else ""
    if r.returncode == 0 and last.startswith("OK"):
        return "QA_OK", f"{n} testes passaram"
    return "QA_ALERTA", f"testes falharam: {last}"[:200]


def record_seal(job_id: str, project: str, status: str, detail: str, db_path: Path | None = None) -> None:
    try:
        with sqlite3.connect(str(db_path or DEFAULT_JOBS_DB), timeout=5) as conn:
            conn.execute(_SCHEMA)
            conn.execute(
                "INSERT OR REPLACE INTO qa_seals (job_id, project, status, detail, created_at) VALUES (?,?,?,?,?)",
                (job_id, project, status, detail[:300], time.time()),
            )
    except Exception:
        _log.warning("Falha ignorada em record_seal", exc_info=True)


def get_seal(job_id: str, db_path: Path | None = None) -> dict | None:
    try:
        with sqlite3.connect(str(db_path or DEFAULT_JOBS_DB), timeout=3) as conn:
            conn.execute(_SCHEMA)
            row = conn.execute("SELECT status, detail FROM qa_seals WHERE job_id=?", (job_id,)).fetchone()
        return {"status": row[0], "detail": row[1]} if row else None
    except Exception as _exc:
        _log.warning("Falha tratada em get_seal: %r", _exc)
        _log.debug("Detalhe da falha em get_seal", exc_info=True)
        return None


def run_and_record(job_id: str, project: str, db_path: Path | None = None,
                   workspace_root: Path | None = None) -> tuple[str, str]:
    status, detail = run_real_qa(resolve_project_dir(project, workspace_root))
    record_seal(job_id, project, status, detail, db_path)
    return status, detail
