from __future__ import annotations

import logging
from dataclasses import dataclass

from app_core import config as env_config
from app_core.database import get_db
from app_core.operational_settings import get_operational_values

logger = logging.getLogger("monitoramento.vnc_capacity")

_CAPACITY_KEYS = (
    "WALLBOARD_MAX_LIVE_TABS_PER_USER",
    "VNC_MAX_CLIENTS_PER_USER",
    "VNC_MAX_CLIENTS_PER_PC",
    "VNC_GLOBAL_MAX_CLIENTS",
    "WEBSOCKIFY_MAX_ACTIVE_PROXIES",
    "WEBSOCKIFY_MAX_CONCURRENT_STARTS",
    "WEBSOCKIFY_START_QUEUE_SIZE",
    "WEBSOCKIFY_START_QUEUE_TIMEOUT_SECONDS",
)


@dataclass(frozen=True)
class VncCapacityLimits:
    max_live_tabs_per_user: int
    max_clients_per_user: int
    max_clients_per_pc: int
    global_max_clients: int
    max_active_proxies: int
    max_concurrent_starts: int
    start_queue_size: int
    start_queue_timeout_seconds: float
    waitress_threads: int
    reserved_http_threads: int

    def as_dict(self) -> dict[str, int | float]:
        return {
            "max_live_tabs_per_user": self.max_live_tabs_per_user,
            "max_clients_per_user": self.max_clients_per_user,
            "max_clients_per_pc": self.max_clients_per_pc,
            "global_max_clients": self.global_max_clients,
            "max_active_proxies": self.max_active_proxies,
            "max_concurrent_starts": self.max_concurrent_starts,
            "start_queue_size": self.start_queue_size,
            "start_queue_timeout_seconds": self.start_queue_timeout_seconds,
            "waitress_threads": self.waitress_threads,
            "reserved_http_threads": self.reserved_http_threads,
        }


def _environment_values() -> dict[str, int | float]:
    return {
        "WALLBOARD_MAX_LIVE_TABS_PER_USER": env_config.WALLBOARD_MAX_LIVE_TABS_PER_USER,
        "VNC_MAX_CLIENTS_PER_USER": env_config.VNC_MAX_CLIENTS_PER_USER,
        "VNC_MAX_CLIENTS_PER_PC": env_config.VNC_MAX_CLIENTS_PER_PC,
        "VNC_GLOBAL_MAX_CLIENTS": env_config.VNC_GLOBAL_MAX_CLIENTS,
        "WEBSOCKIFY_MAX_ACTIVE_PROXIES": env_config.WEBSOCKIFY_MAX_ACTIVE_PROXIES,
        "WEBSOCKIFY_MAX_CONCURRENT_STARTS": env_config.WEBSOCKIFY_MAX_CONCURRENT_STARTS,
        "WEBSOCKIFY_START_QUEUE_SIZE": env_config.WEBSOCKIFY_START_QUEUE_SIZE,
        "WEBSOCKIFY_START_QUEUE_TIMEOUT_SECONDS": env_config.WEBSOCKIFY_START_QUEUE_TIMEOUT_SECONDS,
    }


def get_vnc_capacity_limits() -> VncCapacityLimits:
    """Lê os limites atuais, priorizando as configurações editáveis do SQLite.

    Em uma falha transitória de banco, mantém os valores do ``.env`` para não
    derrubar o acesso VNC nem remover as proteções de capacidade.
    """
    values = _environment_values()
    try:
        with get_db() as conn:
            values.update(get_operational_values(conn, _CAPACITY_KEYS))
    except Exception:
        logger.exception("Falha ao ler limites VNC personalizados; usando valores do .env.")

    port_capacity = max(1, int(env_config.WEBSOCKIFY_PORT_RANGE_SIZE))
    global_clients = max(1, int(values["VNC_GLOBAL_MAX_CLIENTS"]))
    active_proxies = min(
        port_capacity,
        max(1, int(values["WEBSOCKIFY_MAX_ACTIVE_PROXIES"])),
    )
    waitress_threads = max(4, int(env_config.WAITRESS_THREADS))
    reserved_http_threads = max(2, min(4, waitress_threads // 3))
    maximum_start_threads = max(1, waitress_threads - reserved_http_threads)
    concurrent_starts = min(
        active_proxies,
        maximum_start_threads,
        max(1, int(values["WEBSOCKIFY_MAX_CONCURRENT_STARTS"])),
    )
    maximum_waiting_requests = max(0, waitress_threads - reserved_http_threads - concurrent_starts)
    queue_size = min(
        maximum_waiting_requests,
        max(0, int(values["WEBSOCKIFY_START_QUEUE_SIZE"])),
    )

    return VncCapacityLimits(
        max_live_tabs_per_user=max(1, int(values["WALLBOARD_MAX_LIVE_TABS_PER_USER"])),
        max_clients_per_user=min(
            global_clients,
            max(1, int(values["VNC_MAX_CLIENTS_PER_USER"])),
        ),
        max_clients_per_pc=min(
            global_clients,
            max(1, int(values["VNC_MAX_CLIENTS_PER_PC"])),
        ),
        global_max_clients=global_clients,
        max_active_proxies=active_proxies,
        max_concurrent_starts=concurrent_starts,
        start_queue_size=queue_size,
        start_queue_timeout_seconds=max(
            1.0,
            float(values["WEBSOCKIFY_START_QUEUE_TIMEOUT_SECONDS"]),
        ),
        waitress_threads=waitress_threads,
        reserved_http_threads=reserved_http_threads,
    )