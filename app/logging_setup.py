"""Registro de logs do Assessor-Studio.

Grava em console e em arquivo rotativo (``data/logs/studio.log``, 1 MB x 5 arquivos).
Nível ajustável por ``STUDIO_LOG_LEVEL`` (padrão INFO). Segredos são ocultados antes de gravar.
"""

from __future__ import annotations

import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_DIR = Path(os.getenv("STUDIO_LOG_DIR", str(Path(__file__).resolve().parent.parent / "data" / "logs")))
_ROOT_NAME = "studio"
_configured = False

_SECRET_RE = re.compile(
    r"(?i)((?:api[_-]?key|token|secret|password|passwd|pin)\s*[=:]\s*)([^\s,;\"']+)"
    r"|(bearer\s+)[A-Za-z0-9._\-+/=]{8,}"
    r"|\b(sk-[A-Za-z0-9_\-]{12,}|ghp_[A-Za-z0-9]{16,}|gho_[A-Za-z0-9]{16,})\b"
)


def redact(text: str) -> str:
    """Oculta senhas, tokens e chaves de API em um texto."""

    def _sub(m: re.Match) -> str:
        if m.group(1):
            return f"{m.group(1)}[OCULTO]"
        if m.group(3):
            return f"{m.group(3)}[OCULTO]"
        return "[OCULTO]"

    return _SECRET_RE.sub(_sub, text)


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging() -> None:
    global _configured
    if _configured:
        return
    level = getattr(logging, os.getenv("STUDIO_LOG_LEVEL", "INFO").upper(), logging.INFO)
    root = logging.getLogger(_ROOT_NAME)
    root.setLevel(level)
    root.propagate = False
    fmt = _RedactingFormatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(LOG_DIR / "studio.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError as exc:  # sem permissão de escrita: segue só com o console
        root.warning("Não foi possível gravar log em arquivo (%s); usando só o console.", exc)
    _configured = True


def get_logger(name: str) -> logging.Logger:
    """Devolve um logger filho de ``studio`` já configurado."""
    setup_logging()
    short = name.split(".", 1)[-1] if name.startswith("app.") else name
    return logging.getLogger(f"{_ROOT_NAME}.{short}")
