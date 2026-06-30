from __future__ import annotations

import importlib.util
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app_core.config import (
    BACKUP_DIR,
    BASE_DIR,
    CHECK_INTERVAL_SECONDS,
    DB_PATH,
    HEALTH_MONITOR_STALE_SECONDS,
    LOG_DIR,
)
from app_core.database import get_db
from app_core.operational_settings import get_operational_values

_PROCESS_STARTED_AT = datetime.now()
_PROCESS_STARTED_MONOTONIC = time.monotonic()
_STATE_LOCK = threading.RLock()
_MONITOR_STATE: dict[str, Any] = {
    "started": False,
    "cycle_running": False,
    "last_cycle_started_at": None,
    "last_cycle_finished_at": None,
    "last_cycle_duration_seconds": None,
    "last_cycle_targets": 0,
    "last_cycle_checked": 0,
    "last_cycle_errors": 0,
    "last_error": None,
    "total_cycles": 0,
}


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def mark_monitor_cycle_started(targets: int = 0) -> None:
    with _STATE_LOCK:
        _MONITOR_STATE.update(
            {
                "started": True,
                "cycle_running": True,
                "last_cycle_started_at": _now_iso(),
                "last_cycle_targets": max(0, int(targets or 0)),
                "last_error": None,
            }
        )


def mark_monitor_cycle_targets(targets: int) -> None:
    with _STATE_LOCK:
        _MONITOR_STATE["last_cycle_targets"] = max(0, int(targets or 0))


def mark_monitor_cycle_finished(
    *,
    duration_seconds: float,
    checked: int,
    errors: int,
    error_message: str | None = None,
) -> None:
    with _STATE_LOCK:
        _MONITOR_STATE.update(
            {
                "started": True,
                "cycle_running": False,
                "last_cycle_finished_at": _now_iso(),
                "last_cycle_duration_seconds": round(max(0.0, float(duration_seconds)), 3),
                "last_cycle_checked": max(0, int(checked or 0)),
                "last_cycle_errors": max(0, int(errors or 0)),
                "last_error": (error_message or "").strip() or None,
                "total_cycles": int(_MONITOR_STATE.get("total_cycles", 0)) + 1,
                "last_cycle_finished_monotonic": time.monotonic(),
            }
        )


def runtime_snapshot() -> dict[str, Any]:
    with _STATE_LOCK:
        monitor = dict(_MONITOR_STATE)

    finished_monotonic = monitor.pop("last_cycle_finished_monotonic", None)
    monitor["seconds_since_last_cycle"] = (
        round(max(0.0, time.monotonic() - float(finished_monotonic)), 1)
        if finished_monotonic is not None
        else None
    )
    return {
        "process_started_at": _PROCESS_STARTED_AT.strftime("%Y-%m-%d %H:%M:%S"),
        "uptime_seconds": round(max(0.0, time.monotonic() - _PROCESS_STARTED_MONOTONIC), 1),
        "monitor": monitor,
    }


def _thread_status() -> dict[str, bool]:
    alive_names = {thread.name for thread in threading.enumerate() if thread.is_alive()}
    return {
        "monitor": "monitor-loop" in alive_names,
        "ping_history": "ping-history-loop" in alive_names,
        "websockify_cleanup": "websockify-cleanup" in alive_names,
        "wallboard_cleanup": "wallboard-session-cleanup" in alive_names,
    }


def _is_network_path(path: Path) -> bool:
    text = str(path)
    if text.startswith("\\"):
        return True
    if os.name != "nt" or not path.drive:
        return False
    try:
        import ctypes

        root = f"{path.drive}\\"
        return int(ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))) == 4
    except (AttributeError, OSError):
        return False


def _disk_free_mb(path: Path) -> int | None:
    if _is_network_path(path):
        return None
    try:
        target = path if path.exists() else path.parent
        return int(shutil.disk_usage(target).free / (1024 * 1024))
    except OSError:
        return None


def build_health_snapshot() -> dict[str, Any]:
    runtime = runtime_snapshot()
    monitor_state = runtime["monitor"]
    components: dict[str, dict[str, Any]] = {}

    current_interval = CHECK_INTERVAL_SECONDS
    active_computers = 0
    database_ok = False
    database_error = None
    try:
        with get_db() as conn:
            conn.execute("SELECT 1").fetchone()
            active_computers = int(
                conn.execute("SELECT COUNT(*) FROM computadores WHERE ativo = 1").fetchone()[0]
            )
            current_interval = int(
                get_operational_values(conn, ["CHECK_INTERVAL_SECONDS"])["CHECK_INTERVAL_SECONDS"]
            )
        database_ok = True
    except Exception as exc:  # pragma: no cover - exercised in production failures
        database_error = type(exc).__name__

    components["database"] = {
        "ok": database_ok,
        "active_computers": active_computers,
        "error": database_error,
    }

    thread_status = _thread_status()
    components["threads"] = {
        "ok": all(thread_status.values()),
        **thread_status,
    }

    monitor_age = monitor_state.get("seconds_since_last_cycle")
    stale_limit = max(
        int(HEALTH_MONITOR_STALE_SECONDS),
        int(current_interval) * 3,
    )
    startup_grace = max(90, int(current_interval) * 2)
    if runtime["uptime_seconds"] <= startup_grace and monitor_age is None:
        monitor_ok = False
        monitor_status = "starting"
    elif monitor_state.get("cycle_running"):
        monitor_ok = bool(thread_status["monitor"])
        monitor_status = "running"
    else:
        monitor_ok = (
            bool(thread_status["monitor"])
            and monitor_age is not None
            and float(monitor_age) <= stale_limit
        )
        monitor_status = "ok" if monitor_ok else "stale"

    components["monitoring"] = {
        "ok": monitor_ok,
        "status": monitor_status,
        "seconds_since_last_cycle": monitor_age,
        "stale_after_seconds": stale_limit,
        "last_cycle_checked": monitor_state.get("last_cycle_checked", 0),
        "last_cycle_errors": monitor_state.get("last_cycle_errors", 0),
        "last_cycle_duration_seconds": monitor_state.get("last_cycle_duration_seconds"),
    }

    novnc_file = BASE_DIR / "static" / "novnc" / "core" / "rfb.js"
    novnc_ok = novnc_file.is_file()
    components["novnc"] = {"ok": novnc_ok}

    websockify_ok = importlib.util.find_spec("websockify") is not None
    components["websockify"] = {"ok": websockify_ok}

    database_free_mb = _disk_free_mb(DB_PATH)
    logs_free_mb = _disk_free_mb(LOG_DIR)
    backup_external = _is_network_path(BACKUP_DIR)
    backups_free_mb = None if backup_external else _disk_free_mb(BACKUP_DIR)
    components["storage"] = {
        "ok": all(
            value is not None and value > 100
            for value in (database_free_mb, logs_free_mb)
        ),
        "database_free_mb": database_free_mb,
        "logs_free_mb": logs_free_mb,
        "backups_free_mb": backups_free_mb,
        "backup_external": backup_external,
    }

    ready = all(
        components[name]["ok"]
        for name in ("database", "threads", "monitoring", "novnc", "websockify", "storage")
    )
    return {
        "ok": ready,
        "status": "ready" if ready else ("starting" if monitor_status == "starting" else "degraded"),
        "checked_at": _now_iso(),
        "uptime_seconds": runtime["uptime_seconds"],
        "components": components,
    }