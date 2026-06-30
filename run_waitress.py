import logging
import threading

from waitress import serve

from app import app
from app_core.alert_engine import alert_engine_loop
from app_core.config import APP_HOST, APP_PORT, APP_TITLE, PUBLIC_SERVER_HOST, WAITRESS_THREADS, env_int
from app_core.database import init_db
from app_core.logging_config import setup_logging
from app_core.inventory_automation import start_inventory_scheduler_thread
from app_core.monitoring import monitor_loop, ping_history_loop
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


def main() -> int:
    setup_logging(app)
    logger = logging.getLogger("monitoramento.waitress")
    instance_lock = ServerInstanceLock()

    try:
        instance_lock.acquire()
    except ServerAlreadyRunningError as exc:
        logger.error("Inicialização cancelada: %s", exc)
        print(f"ERRO: {exc}")
        return 2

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

        waitress_threads = WAITRESS_THREADS
        waitress_connection_limit = env_int("WAITRESS_CONNECTION_LIMIT", 200)
        waitress_channel_timeout = env_int("WAITRESS_CHANNEL_TIMEOUT", 120)

        print(f"{APP_TITLE} iniciado com Waitress em http://{PUBLIC_SERVER_HOST}:{APP_PORT}")
        print(f"Host interno: {APP_HOST}:{APP_PORT}")
        print(f"Threads Waitress: {waitress_threads}")
        print(f"Saúde: http://127.0.0.1:{APP_PORT}/health/ready")

        logger.info(
            "Servidor Waitress inicializado em http://%s:%s com %s threads",
            PUBLIC_SERVER_HOST,
            APP_PORT,
            waitress_threads,
        )

        serve(
            app,
            host=APP_HOST,
            port=APP_PORT,
            threads=waitress_threads,
            connection_limit=waitress_connection_limit,
            channel_timeout=waitress_channel_timeout,
        )
        return 0
    except KeyboardInterrupt:
        logger.info("Encerramento solicitado pelo operador.")
        return 0
    except Exception:
        logger.exception("Falha crítica durante a execução do servidor Waitress.")
        return 1
    finally:
        try:
            released_tabs = stop_all_wallboard_sessions()
            stopped_proxies = stop_all_websockify_processes()
            logger.info(
                "Encerramento concluído: %s sessão(ões) do Wallboard e %s proxy(ies) Websockify liberados.",
                released_tabs,
                stopped_proxies,
            )
        except Exception:
            logger.exception("Falha durante a limpeza final dos recursos do servidor.")
        instance_lock.release()


if __name__ == "__main__":
    raise SystemExit(main())