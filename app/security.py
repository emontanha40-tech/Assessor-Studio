"""Segurança do login: sessão com validade, limite de tentativas e checagem de PIN fraco."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time

SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 dias
MAX_FAILURES = 5
WINDOW_SECONDS = 5 * 60
LOCK_SECONDS = 5 * 60

WEAK_PINS = {"2026", "2027", "0000", "1111", "1234", "123456", "000000", "111111"}


def is_weak_pin(pin: str) -> bool:
    pin = (pin or "").strip()
    return len(pin) < 6 or pin in WEAK_PINS or len(set(pin)) == 1


def generate_pin() -> str:
    """PIN numérico aleatório de 6 dígitos."""
    return f"{secrets.randbelow(1_000_000):06d}"


# ---------- sessão assinada com data de emissão ----------

def _sig(secret: str, user_id: str, issued: int) -> str:
    return hmac.new(secret.encode(), f"{user_id}.{issued}".encode(), hashlib.sha256).hexdigest()


def sign_session(secret: str, user_id: str, now: float | None = None) -> str:
    issued = int(now if now is not None else time.time())
    return f"{user_id}.{issued}.{_sig(secret, user_id, issued)}"


def verify_session(secret: str, token: str | None, valid_users: set[str], now: float | None = None) -> str | None:
    """Devolve o usuário se o token for autêntico e não tiver expirado."""
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    user_id, issued_raw, sig = parts
    if user_id not in valid_users or not issued_raw.isdigit():
        return None
    issued = int(issued_raw)
    current = now if now is not None else time.time()
    if issued > current + 60 or current - issued > SESSION_MAX_AGE:
        return None
    return user_id if hmac.compare_digest(sig, _sig(secret, user_id, issued)) else None


# ---------- limite de tentativas de login ----------

class LoginLimiter:
    """Bloqueia por um tempo quem erra o PIN muitas vezes (chave: IP + usuário)."""

    def __init__(self, max_failures: int = MAX_FAILURES, window: int = WINDOW_SECONDS, lock: int = LOCK_SECONDS) -> None:
        self.max_failures = max_failures
        self.window = window
        self.lock = lock
        self._fails: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._mutex = threading.Lock()

    def retry_after(self, key: str, now: float | None = None) -> int:
        """Segundos restantes de bloqueio (0 = liberado)."""
        t = now if now is not None else time.time()
        with self._mutex:
            until = self._locked_until.get(key, 0.0)
            if until > t:
                return int(until - t) + 1
            self._locked_until.pop(key, None)
            return 0

    def register_failure(self, key: str, now: float | None = None) -> bool:
        """Registra erro. Devolve True se esta falha ativou o bloqueio."""
        t = now if now is not None else time.time()
        with self._mutex:
            recent = [x for x in self._fails.get(key, []) if t - x < self.window]
            recent.append(t)
            self._fails[key] = recent
            if len(recent) >= self.max_failures:
                self._locked_until[key] = t + self.lock
                self._fails.pop(key, None)
                return True
            return False

    def register_success(self, key: str) -> None:
        with self._mutex:
            self._fails.pop(key, None)
            self._locked_until.pop(key, None)
