from functools import wraps
import secrets
from typing import Optional

import sqlite3
from flask import flash, g, jsonify, redirect, request, session, url_for

from app_core.database import get_db
from app_core.group_access import user_can_access_computer


def current_user():
    return getattr(g, "user", None)


def user_is_admin() -> bool:
    user = current_user()
    return bool(user and user["perfil"] == "admin")


def user_home_url(profile: Optional[str] = None) -> str:
    if profile is None:
        user = current_user()
        profile = user["perfil"] if user else session.get("perfil")
    return url_for("dashboard" if profile == "admin" else "wallboard")


def user_by_id(user_id: int) -> Optional[sqlite3.Row]:
    with get_db() as conn:
        return conn.execute(
            """
            SELECT * FROM usuarios
            WHERE id = ?
              AND ativo = 1
              AND COALESCE(tipo_usuario, 'sistema') = 'sistema'
              AND perfil IN ('admin', 'visualizador')
            """,
            (user_id,),
        ).fetchone()


def current_session_id() -> str:
    value = str(session.get("session_id") or "").strip()
    if not value:
        value = secrets.token_urlsafe(24)
        session["session_id"] = value
    return value


def load_logged_user() -> None:
    user_id = session.get("user_id")
    g.user = user_by_id(user_id) if user_id else None
    if g.user is not None:
        current_session_id()


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped_view(*args, **kwargs):
        if g.user["perfil"] != "admin":
            flash("Acesso restrito a administradores. Seu usuário pode acessar somente o Wallboard.", "error")
            return redirect(url_for("wallboard"))
        return view(*args, **kwargs)

    return wrapped_view


def computer_access_required(*, require_vnc: bool = False):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped_view(*args, **kwargs):
            if g.user["perfil"] == "admin":
                return view(*args, **kwargs)

            pc_id = kwargs.get("pc_id")
            allowed = False
            if pc_id is not None:
                with get_db() as conn:
                    allowed = user_can_access_computer(
                        conn,
                        int(g.user["id"]),
                        int(pc_id),
                        require_vnc=require_vnc,
                    )

            if allowed:
                return view(*args, **kwargs)

            message = (
                "Seu grupo não possui permissão para abrir o modo ao vivo deste computador."
                if require_vnc
                else "Seu grupo não possui acesso a este computador."
            )
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": message}), 403

            flash(message, "error")
            return redirect(url_for("wallboard"))

        return wrapped_view

    return decorator


def safe_next_url(next_url: Optional[str], profile: Optional[str] = None) -> str:
    home_url = user_home_url(profile)
    if not next_url or not next_url.startswith("/") or next_url.startswith("//"):
        return home_url

    if profile == "visualizador":
        allowed_paths = ("/wallboard", "/alterar-senha", "/logout")
        if not any(next_url == path or next_url.startswith(f"{path}?") for path in allowed_paths):
            return home_url

    return next_url


def enforce_viewer_wallboard_scope():
    if g.user is None or g.user["perfil"] != "visualizador":
        return None

    allowed_endpoints = {
        "wallboard",
        "wallboard_preferencias_salvar",
        "wallboard_preferencias_limpar",
        "api_status",
        "alterar_senha",
        "logout",
        "static",
        "vnc",
        "vnc_embed",
        "api_vnc_start",
        "api_vnc_password_slot",
        "api_vnc_auth_event",
        "api_vnc_heartbeat",
        "api_vnc_release",
        "api_wallboard_session_register",
        "api_wallboard_session_heartbeat",
        "api_wallboard_session_close",
        "health_live",
        "health_ready",
    }
    if request.endpoint in allowed_endpoints:
        return None

    flash("Seu usuário visualizador possui acesso somente ao Wallboard.", "error")
    return redirect(url_for("wallboard"))


def register_auth_hooks(app):
    app.before_request(load_logged_user)
    app.before_request(enforce_viewer_wallboard_scope)