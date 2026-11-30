"""Observabilidade operacional (somente leitura) dos projetos e serviços Connect."""

from __future__ import annotations

from app.logging_setup import get_logger
_log = get_logger(__name__)

import socket
import time
import urllib.error
import urllib.request
from typing import Any

PROJECT_APP_CONFIG: dict[str, dict[str, Any]] = {
    "pixcard": {
        "url": "https://connect-projetos.tail9dcf54.ts.net:10000/",
        "local_host": "127.0.0.1",
        "local_port": 3101,
        "health_paths": ["/api/saude", "/api/health", "/"],
        "label": "PixCard Web & Painel",
        "service": "docker:pixcard-web-1",
    },
    "Pulpito-IASD": {
        "url": "https://connect-projetos.tail9dcf54.ts.net:8443/pulpito",
        "local_host": "100.82.176.70",
        "local_port": 4185,
        "health_paths": ["/api/saude", "/api/health", "/"],
        "label": "Púlpito Pro IASD",
        "service": "pulpito-iasd",
    },
    "Agiliza-AI": {
        "url": "https://connect-projetos.tail9dcf54.ts.net:8444/",
        "local_host": "100.82.176.70",
        "local_port": 4180,
        "health_paths": ["/api/saude", "/api/health", "/"],
        "label": "Agiliza AI",
        "service": "agiliza-ai",
    },
    "studio-visual-pro": {
        "url": "http://100.82.176.70:4173/showcase",
        "local_host": "127.0.0.1",
        "local_port": 4173,
        "health_paths": ["/api/saude", "/api/health", "/showcase", "/"],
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
        "health_paths": ["/api/health", "/api/saude", "/"],
        "label": "Assessor Studio",
        "service": "assessor-studio",
    },
}

_EXCLUDED_HEALTH_PROJECTS = {"Pastor-One"}
_ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "100.82.176.70"}


def _is_app_online(cfg: dict[str, Any]) -> bool:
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


def check_project_health(project: str, cfg: dict[str, Any], timeout: float = 1.5) -> dict[str, Any]:
    """Checagem HTTP somente leitura em endpoints locais (/api/saude, /api/health, /)."""
    host = str(cfg.get("local_host") or "127.0.0.1")
    port = int(cfg.get("local_port") or 0)
    if host not in _ALLOWED_LOCAL_HOSTS or not port:
        return {
            "projeto": project,
            "label": cfg.get("label", project),
            "service": cfg.get("service", ""),
            "online": False,
            "http_status": None,
            "endpoint": None,
            "latency_ms": None,
            "erro": "Host/porta local não configurado ou não permitido.",
        }

    paths = list(cfg.get("health_paths") or ["/api/saude", "/api/health", "/"])
    t0 = time.monotonic()
    last_err = ""
    for path in paths:
        url = f"http://{host}:{port}{path}"
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Assessor-Studio-MCP/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = int(getattr(resp, "status", 200))
                latency_ms = round((time.monotonic() - t0) * 1000, 1)
                if 200 <= code < 400:
                    return {
                        "projeto": project,
                        "label": cfg.get("label", project),
                        "service": cfg.get("service", ""),
                        "online": True,
                        "http_status": code,
                        "endpoint": path,
                        "latency_ms": latency_ms,
                    }
        except urllib.error.HTTPError as exc:
            last_err = f"HTTP {exc.code} em {path}"
            if exc.code in (401, 403):
                # Endpoint respondeu (protegido por auth), logo o serviço está de pé.
                latency_ms = round((time.monotonic() - t0) * 1000, 1)
                return {
                    "projeto": project,
                    "label": cfg.get("label", project),
                    "service": cfg.get("service", ""),
                    "online": True,
                    "http_status": int(exc.code),
                    "endpoint": path,
                    "latency_ms": latency_ms,
                }
        except Exception as exc:
            _log.debug("Falha tratada em check_project_health: %r", exc)
            _log.debug("Detalhe da falha em check_project_health", exc_info=True)
            last_err = str(exc)[:120]
            if not _is_app_online(cfg):
                break

    return {
        "projeto": project,
        "label": cfg.get("label", project),
        "service": cfg.get("service", ""),
        "online": False,
        "http_status": None,
        "endpoint": paths[0] if paths else "/",
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        "erro": last_err or "sem resposta",
    }


def check_all_projects_health(projeto: str | None = None, timeout: float = 1.5) -> dict[str, Any]:
    """Executa checagem de saúde local dos projetos Connect (sem tocar em pastoreio.app.br)."""
    eligible = {k: v for k, v in PROJECT_APP_CONFIG.items() if k not in _EXCLUDED_HEALTH_PROJECTS}
    if projeto:
        alvo = projeto.strip()
        matched_key = next((k for k in eligible if k.lower() == alvo.lower()), None)
        if not matched_key:
            return {
                "ok": False,
                "erro": f"Projeto não encontrado ou fora do escopo local. Disponíveis: {sorted(eligible)}",
            }
        res = check_project_health(matched_key, eligible[matched_key], timeout=timeout)
        return {"ok": True, "total": 1, "online": 1 if res["online"] else 0, "projetos": [res]}

    results = [check_project_health(name, cfg, timeout=timeout) for name, cfg in eligible.items()]
    online_count = sum(1 for r in results if r["online"])
    return {
        "ok": True,
        "total": len(results),
        "online": online_count,
        "offline": len(results) - online_count,
        "projetos": results,
    }
