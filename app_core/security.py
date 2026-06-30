import hmac
import secrets
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Iterable

from flask import abort, current_app, flash, request, session

from app_core.config import (
    CSRF_ENABLED,
    LOGIN_BLOCK_SECONDS,
    LOGIN_MAX_ATTEMPTS,
    LOGIN_RATE_LIMIT_ENABLED,
    LOGIN_WINDOW_SECONDS,
    REQUIRE_STRONG_SECRET_KEY,
    SECRET_KEY,
    SECURITY_CSP_ENABLED,
    SECURITY_CSP_REPORT_ONLY,
    SECURITY_CSP_VALUE,
    SECURITY_FRAME_OPTIONS,
    SECURITY_HEADERS_ENABLED,
    SECURITY_HSTS_ENABLED,
    SECURITY_HSTS_INCLUDE_SUBDOMAINS,
    SECURITY_HSTS_MAX_AGE,
    SECURITY_HSTS_PRELOAD,
    SECURITY_PERMISSIONS_POLICY,
    SECURITY_REFERRER_POLICY,
)

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
DEFAULT_SECRET_VALUES = {
    "",
    "troque-esta-chave-em-producao",
    "change-me",
    "changeme",
    "secret",
    "secret-key",
    "dev",
    "development",
}
WEAK_PASSWORDS = {
    "admin",
    "admin123",
    "123456",
    "12345678",
    "password",
    "senha",
    "senha123",
    "visualizador",
    "visualizador123",
    "ti",
    "empresa",
}

_login_attempts: dict[str, deque[float]] = defaultdict(deque)
_login_blocked_until: dict[str, float] = {}
_login_lock = Lock()


def validate_secret_key() -> None:
    """Impede inicialização com SECRET_KEY ausente, padrão ou fraca."""
    if not REQUIRE_STRONG_SECRET_KEY:
        return

    value = (SECRET_KEY or "").strip()
    if value.lower() in DEFAULT_SECRET_VALUES or len(value) < 16:
        raise RuntimeError(
            "SECRET_KEY ausente ou insegura. Gere uma chave forte no .env, por exemplo: "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\""
        )


def password_is_weak(username: str | None, password: str | None) -> bool:
    value = (password or "").strip()
    username_value = (username or "").strip().lower()
    if len(value) < 8:
        return True
    if value.lower() in WEAK_PASSWORDS:
        return True
    if username_value and value.lower() == username_value:
        return True
    if username_value and value.lower() == f"{username_value}123":
        return True
    return False


def validate_initial_credentials(credentials: Iterable[tuple[str, str, str]]) -> None:
    """Valida credenciais iniciais antes de criar usuários em banco vazio."""
    weak_users: list[str] = []
    for username, password, _perfil in credentials:
        if username and password_is_weak(username, password):
            weak_users.append(username)

    if weak_users:
        raise RuntimeError(
            "Credenciais iniciais fracas no .env para: "
            + ", ".join(weak_users)
            + ". Altere INITIAL_ADMIN_PASSWORD/INITIAL_VIEWER_PASSWORD antes do primeiro uso."
        )


def csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def _csrf_token_from_request() -> str:
    return (
        request.form.get("csrf_token")
        or request.headers.get("X-CSRFToken")
        or request.headers.get("X-CSRF-Token")
        or ""
    )


def validate_csrf_request() -> None:
    if not CSRF_ENABLED or request.method not in MUTATING_METHODS:
        return

    expected = session.get("csrf_token")
    received = _csrf_token_from_request()
    if not expected or not received or not hmac.compare_digest(str(expected), str(received)):
        current_app.logger.warning("CSRF inválido em %s %s", request.method, request.path)
        abort(400, description="Token CSRF ausente ou inválido.")


def login_rate_limit_key(username: str) -> str:
    remote_addr = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    return f"{remote_addr}|{(username or '').strip().lower()}"


def login_is_blocked(key: str) -> tuple[bool, int]:
    if not LOGIN_RATE_LIMIT_ENABLED:
        return False, 0

    now = time.time()
    with _login_lock:
        blocked_until = _login_blocked_until.get(key, 0)
        if blocked_until > now:
            return True, int(blocked_until - now)
        if key in _login_blocked_until:
            _login_blocked_until.pop(key, None)
    return False, 0


def register_login_failure(key: str) -> None:
    if not LOGIN_RATE_LIMIT_ENABLED:
        return

    now = time.time()
    with _login_lock:
        attempts = _login_attempts[key]
        while attempts and attempts[0] <= now - LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        attempts.append(now)
        if len(attempts) >= LOGIN_MAX_ATTEMPTS:
            _login_blocked_until[key] = now + LOGIN_BLOCK_SECONDS
            attempts.clear()


def clear_login_failures(key: str) -> None:
    with _login_lock:
        _login_attempts.pop(key, None)
        _login_blocked_until.pop(key, None)


def rate_limit_error_message(seconds: int) -> str:
    seconds = max(1, seconds)
    if seconds < 60:
        return f"Muitas tentativas de login. Tente novamente em {seconds} segundos."
    minutes = max(1, round(seconds / 60))
    return f"Muitas tentativas de login. Tente novamente em aproximadamente {minutes} minuto(s)."



def _hsts_value() -> str:
    parts = [f"max-age={int(SECURITY_HSTS_MAX_AGE)}"]
    if SECURITY_HSTS_INCLUDE_SUBDOMAINS:
        parts.append("includeSubDomains")
    if SECURITY_HSTS_PRELOAD:
        parts.append("preload")
    return "; ".join(parts)


def apply_security_headers(response):
    """Aplica headers HTTP básicos de segurança sem interferir no noVNC."""
    if not SECURITY_HEADERS_ENABLED:
        return response

    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", SECURITY_FRAME_OPTIONS or "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", SECURITY_REFERRER_POLICY or "same-origin")
    response.headers.setdefault("Permissions-Policy", SECURITY_PERMISSIONS_POLICY or "camera=(), microphone=(), geolocation=()")

    if SECURITY_CSP_ENABLED and SECURITY_CSP_VALUE:
        header_name = "Content-Security-Policy-Report-Only" if SECURITY_CSP_REPORT_ONLY else "Content-Security-Policy"
        response.headers.setdefault(header_name, SECURITY_CSP_VALUE)

    if SECURITY_HSTS_ENABLED and request.is_secure:
        response.headers.setdefault("Strict-Transport-Security", _hsts_value())

    return response

def register_security_hooks(app) -> None:
    validate_secret_key()

    @app.before_request
    def csrf_before_request():
        validate_csrf_request()

    @app.after_request
    def security_headers_after_request(response):
        return apply_security_headers(response)

    @app.context_processor
    def inject_security_helpers():
        return {"csrf_token": csrf_token}

    app.config["SESSION_COOKIE_SECURE"] = bool(app.config.get("SESSION_COOKIE_SECURE", False))