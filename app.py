import threading

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from app_core.alert_engine import alert_engine_loop
from app_core.auth import current_user, register_auth_hooks, user_is_admin
from app_core.config import (
    APP_HOST,
    APP_PORT,
    APP_TITLE,
    ORG_LABEL,
    PREFERRED_URL_SCHEME,
    PROXY_FIX_X_FOR,
    PROXY_FIX_X_HOST,
    PROXY_FIX_X_PORT,
    PROXY_FIX_X_PROTO,
    PUBLIC_SERVER_HOST,
    SECRET_KEY,
    SESSION_COOKIE_HTTPONLY,
    SESSION_COOKIE_SAMESITE,
    SESSION_COOKIE_SECURE,
    USE_PROXY_FIX,
)
from app_core.database import init_db, register_database_hooks
from app_core.logging_config import setup_logging
from app_core.inventory_automation import start_inventory_scheduler_thread
from app_core.monitoring import access_mode_label, monitor_loop, ping_history_loop, target_address
from app_core.routes import register_routes
from app_core.security import register_security_hooks
from app_core.server_lock import ServerAlreadyRunningError, ServerInstanceLock
from app_core.wallboard_sessions import (
    start_wallboard_session_cleanup_thread,
    stop_all_wallboard_sessions,
)
from app_core.vnc_service import (
    cleanup_stale_websockify_processes,
    start_websockify_cleanup_thread,
    stop_all_websockify_processes,
)


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = SECRET_KEY
    app.config["SESSION_COOKIE_HTTPONLY"] = SESSION_COOKIE_HTTPONLY
    app.config["SESSION_COOKIE_SAMESITE"] = SESSION_COOKIE_SAMESITE
    app.config["SESSION_COOKIE_SECURE"] = SESSION_COOKIE_SECURE
    app.config["PREFERRED_URL_SCHEME"] = PREFERRED_URL_SCHEME

    if USE_PROXY_FIX:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=PROXY_FIX_X_FOR,
            x_proto=PROXY_FIX_X_PROTO,
            x_host=PROXY_FIX_X_HOST,
            x_port=PROXY_FIX_X_PORT,
        )

    setup_logging(app)

    register_auth_hooks(app)
    register_database_hooks(app)
    register_security_hooks(app)
    register_template_globals(app)
    register_routes(app)

    return app


def register_template_globals(app: Flask) -> None:
    @app.context_processor
    def template_globals():
        return {
            "app_title": APP_TITLE,
            "org_label": ORG_LABEL,
            "current_user": current_user(),
            "is_admin": user_is_admin(),
            "access_mode_label": access_mode_label,
            "target_address": target_address,
        }


setup_logging()
app = create_app()


if __name__ == "__main__":
    instance_lock = ServerInstanceLock()
    try:
        instance_lock.acquire()
    except ServerAlreadyRunningError as exc:
        raise SystemExit(str(exc)) from exc

    try:
        init_db()
        start_inventory_scheduler_thread()
        cleanup_stale_websockify_processes()
        start_websockify_cleanup_thread()
        start_wallboard_session_cleanup_thread()
        monitor_thread = threading.Thread(
            target=monitor_loop,
            name="monitor-loop",
            daemon=True,
        )
        monitor_thread.start()
        ping_history_thread = threading.Thread(
            target=ping_history_loop,
            name="ping-history-loop",
            daemon=True,
        )
        ping_history_thread.start()
        alert_engine_thread = threading.Thread(
            target=alert_engine_loop,
            name="alert-engine-loop",
            daemon=True,
        )
        alert_engine_thread.start()
        app.logger.info("Aplicação iniciada em modo Flask dev em http://%s:%s", PUBLIC_SERVER_HOST, APP_PORT)
        print(f"{APP_TITLE} iniciado em http://{PUBLIC_SERVER_HOST}:{APP_PORT}")
        app.run(host=APP_HOST, port=APP_PORT, debug=False)
    finally:
        stop_all_wallboard_sessions()
        stop_all_websockify_processes()
        instance_lock.release()