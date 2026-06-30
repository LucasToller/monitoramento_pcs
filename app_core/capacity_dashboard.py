from __future__ import annotations

import ctypes
import os
import threading
import time
from typing import Any, Iterable

from app_core.database import get_db
from app_core.vnc_service import get_vnc_runtime_metrics, vnc_capacity_snapshot
from app_core.wallboard_sessions import wallboard_session_snapshot
from app_core.wallboard_status import get_wallboard_status_metrics

_STARTED_AT = time.time()


def _format_duration(total_seconds: object) -> str:
    try:
        seconds = max(0, int(float(total_seconds or 0)))
    except (TypeError, ValueError):
        seconds = 0

    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    if days:
        return f"{days}d {hours:02d}h {minutes:02d}min"
    if hours:
        return f"{hours}h {minutes:02d}min"
    if minutes:
        return f"{minutes}min {seconds:02d}s"
    return f"{seconds}s"


def _format_bytes(value: object) -> str:
    try:
        size = max(0, int(value or 0))
    except (TypeError, ValueError):
        size = 0
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def _percentage(current: object, limit: object) -> float:
    try:
        numerator = max(0.0, float(current or 0))
        denominator = max(0.0, float(limit or 0))
    except (TypeError, ValueError):
        return 0.0
    if denominator <= 0:
        return 0.0
    return round(min(100.0, (numerator / denominator) * 100.0), 1)


def _timestamp_label(epoch: object) -> str:
    try:
        value = float(epoch or 0)
    except (TypeError, ValueError):
        return "—"
    if value <= 0:
        return "—"
    return time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(value))


def _process_memory_bytes(pid: int) -> int:
    """Retorna o conjunto residente aproximado sem adicionar dependências.

    No Windows usa a API nativa do sistema. Em Linux, lê ``/proc``. Quando o
    sistema não permite consultar o processo, retorna zero e o painel continua.
    """
    try:
        process_id = int(pid)
    except (TypeError, ValueError):
        return 0
    if process_id <= 0:
        return 0

    if os.name == "nt":
        try:
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                    ("PrivateUsage", ctypes.c_size_t),
                ]

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            PROCESS_VM_READ = 0x0010
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX),
                wintypes.DWORD,
            ]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

            handle = kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ,
                False,
                process_id,
            )
            if not handle:
                return 0
            try:
                counters = PROCESS_MEMORY_COUNTERS_EX()
                counters.cb = ctypes.sizeof(counters)
                if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                    return 0
                return int(counters.WorkingSetSize)
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return 0

    proc_status = f"/proc/{process_id}/status"
    try:
        with open(proc_status, "r", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    return int(parts[1]) * 1024 if len(parts) >= 2 else 0
    except (OSError, ValueError, IndexError):
        return 0
    return 0


def _lookup_names(user_ids: Iterable[int], pc_ids: Iterable[int]) -> tuple[dict[int, str], dict[int, dict[str, str]]]:
    users: dict[int, str] = {}
    computers: dict[int, dict[str, str]] = {}
    clean_user_ids = sorted({int(value) for value in user_ids if int(value) > 0})
    clean_pc_ids = sorted({int(value) for value in pc_ids if int(value) > 0})

    with get_db() as conn:
        if clean_user_ids:
            placeholders = ",".join("?" for _ in clean_user_ids)
            rows = conn.execute(
                f"""
                SELECT id, username, nome
                  FROM usuarios
                 WHERE id IN ({placeholders})
                """,
                clean_user_ids,
            ).fetchall()
            for row in rows:
                display_name = str(row["nome"] or "").strip() or str(row["username"] or "").strip()
                users[int(row["id"])] = display_name or f"Usuário {row['id']}"

        if clean_pc_ids:
            placeholders = ",".join("?" for _ in clean_pc_ids)
            rows = conn.execute(
                f"""
                SELECT id, nome, setor
                  FROM computadores
                 WHERE id IN ({placeholders})
                """,
                clean_pc_ids,
            ).fetchall()
            for row in rows:
                computers[int(row["id"])] = {
                    "name": str(row["nome"] or "").strip() or f"Computador {row['id']}",
                    "sector": str(row["setor"] or "").strip() or "Sem setor",
                }
    return users, computers


def _severity_from_percent(percent: float) -> str:
    if percent >= 90:
        return "danger"
    if percent >= 70:
        return "warning"
    return "ok"


def build_capacity_dashboard() -> dict[str, Any]:
    sessions = wallboard_session_snapshot()
    vnc = vnc_capacity_snapshot()
    api = get_wallboard_status_metrics()
    vnc_runtime = get_vnc_runtime_metrics()

    tabs = list(sessions.get("tabs") or [])
    recent_closed = list(sessions.get("recently_closed") or [])
    clients_per_pc = {int(key): int(value) for key, value in (vnc.get("clients_per_pc") or {}).items()}
    clients_per_user = {int(key): int(value) for key, value in (vnc.get("clients_per_user") or {}).items()}
    proxy_processes = list(vnc.get("proxy_processes") or [])
    recent_vnc_failures = list(vnc_runtime.get("recent_failures") or [])

    user_ids = {int(tab.get("user_id") or 0) for tab in tabs}
    user_ids.update(clients_per_user.keys())
    pc_ids = set(clients_per_pc.keys())
    pc_ids.update(int(item.get("pc_id") or 0) for item in recent_vnc_failures)
    users, computers = _lookup_names(user_ids, pc_ids)

    live_tabs = sum(1 for tab in tabs if tab.get("mode") == "vnc" and not tab.get("paused"))
    compact_tabs = sum(1 for tab in tabs if tab.get("mode") != "vnc")
    paused_tabs = sum(1 for tab in tabs if tab.get("paused"))
    hidden_tabs = sum(1 for tab in tabs if tab.get("visibility") == "hidden")
    visible_tabs = max(0, len(tabs) - hidden_tabs)
    expired_recently = sum(1 for item in recent_closed if "heartbeat" in str(item.get("reason") or "").casefold())

    safe_tabs = []
    for tab in sorted(tabs, key=lambda item: (int(item.get("last_seen_seconds") or 0), str(item.get("username") or ""))):
        user_id = int(tab.get("user_id") or 0)
        state = "Pausada" if tab.get("paused") else ("Oculta" if tab.get("visibility") == "hidden" else "Visível")
        safe_tabs.append(
            {
                "username": users.get(user_id, str(tab.get("username") or f"Usuário {user_id}")),
                "mode": "Ao vivo" if tab.get("mode") == "vnc" else "Compacto",
                "state": state,
                "state_class": "warning" if tab.get("paused") or tab.get("visibility") == "hidden" else "ok",
                "vnc_clients": len(tab.get("live_pc_ids") or []),
                "open_for": _format_duration(tab.get("age_seconds")),
                "last_seen_for": _format_duration(tab.get("last_seen_seconds")),
            }
        )

    safe_recent_closed = []
    for item in recent_closed[:10]:
        reason = str(item.get("reason") or "Encerramento")[:100]
        safe_recent_closed.append(
            {
                "username": str(item.get("username") or "Usuário"),
                "reason": reason,
                "duration": _format_duration(item.get("duration_seconds")),
                "vnc_clients": int(item.get("vnc_clients_released") or 0),
                "closed_at": _timestamp_label(item.get("closed_at_epoch")),
                "expired": "heartbeat" in reason.casefold(),
            }
        )

    top_computers = []
    for pc_id, count in sorted(clients_per_pc.items(), key=lambda item: (-item[1], item[0]))[:10]:
        pc = computers.get(pc_id, {"name": f"Computador {pc_id}", "sector": "Sem setor"})
        top_computers.append({"name": pc["name"], "sector": pc["sector"], "clients": count})

    top_users = []
    for user_id, count in sorted(clients_per_user.items(), key=lambda item: (-item[1], item[0]))[:10]:
        top_users.append({"name": users.get(user_id, f"Usuário {user_id}"), "clients": count})

    limits = dict(vnc.get("limits") or {})
    total_clients = int(vnc.get("active_clients") or 0) + int(vnc.get("pending_clients") or 0)
    total_proxies = int(vnc.get("active_proxies") or 0) + int(vnc.get("pending_proxies") or 0)
    total_queue = int(vnc.get("starts_waiting") or 0)
    client_percent = _percentage(total_clients, limits.get("global_max_clients"))
    proxy_percent = _percentage(total_proxies, limits.get("max_active_proxies"))
    queue_percent = _percentage(total_queue, limits.get("start_queue_size"))

    main_memory = _process_memory_bytes(os.getpid())
    proxy_memory = sum(_process_memory_bytes(int(item.get("pid") or 0)) for item in proxy_processes)

    requests_total = int(api.get("requests_total") or 0)
    cache_hits = int(api.get("cache_hits") or 0)
    cache_misses = int(api.get("cache_misses") or 0)
    cache_attempts = cache_hits + cache_misses
    cache_hit_percent = round((cache_hits / cache_attempts) * 100.0, 1) if cache_attempts else 0.0

    safe_vnc_failures = []
    for item in recent_vnc_failures[:10]:
        pc_id = int(item.get("pc_id") or 0)
        pc = computers.get(pc_id, {"name": f"Computador {pc_id}" if pc_id else "Sistema", "sector": ""})
        safe_vnc_failures.append(
            {
                "computer": pc["name"],
                "reason": str(item.get("reason") or "falha")[:80],
                "message": str(item.get("message") or "Falha na abertura VNC")[:180],
                "occurred_at": str(item.get("occurred_at") or "—"),
                "capacity_limited": bool(item.get("capacity_limited")),
            }
        )

    alerts = []
    for label, percent in (("Clientes VNC", client_percent), ("Proxies Websockify", proxy_percent), ("Fila de abertura", queue_percent)):
        if percent >= 70:
            alerts.append({"label": label, "percent": percent, "severity": _severity_from_percent(percent)})
    if int(api.get("requests_failed") or 0) > 0 and api.get("last_failure_at"):
        alerts.append({"label": "Falhas na API do Wallboard", "percent": None, "severity": "warning"})

    now = time.time()
    return {
        "ok": True,
        "updated_at": _timestamp_label(now),
        "server": {
            "uptime": _format_duration(now - _STARTED_AT),
            "threads_active": threading.active_count(),
            "managed_processes": 1 + int(vnc.get("active_proxies") or 0),
            "main_memory_bytes": main_memory,
            "main_memory": _format_bytes(main_memory),
            "proxy_memory_bytes": proxy_memory,
            "proxy_memory": _format_bytes(proxy_memory),
            "total_memory": _format_bytes(main_memory + proxy_memory),
        },
        "wallboard": {
            "active_tabs": int(sessions.get("active_tabs") or 0),
            "active_users": int(sessions.get("active_users") or 0),
            "live_tabs": live_tabs,
            "compact_tabs": compact_tabs,
            "visible_tabs": visible_tabs,
            "hidden_tabs": hidden_tabs,
            "paused_tabs": paused_tabs,
            "live_clients": int(sessions.get("live_clients") or 0),
            "expired_recently": expired_recently,
            "tabs": safe_tabs,
            "recently_closed": safe_recent_closed,
        },
        "vnc": {
            "active_clients": int(vnc.get("active_clients") or 0),
            "pending_clients": int(vnc.get("pending_clients") or 0),
            "total_clients": total_clients,
            "client_limit": int(limits.get("global_max_clients") or 0),
            "client_percent": client_percent,
            "client_severity": _severity_from_percent(client_percent),
            "active_proxies": int(vnc.get("active_proxies") or 0),
            "pending_proxies": int(vnc.get("pending_proxies") or 0),
            "total_proxies": total_proxies,
            "proxy_limit": int(limits.get("max_active_proxies") or 0),
            "proxy_percent": proxy_percent,
            "proxy_severity": _severity_from_percent(proxy_percent),
            "starts_active": int(vnc.get("starts_active") or 0),
            "start_limit": int(limits.get("max_concurrent_starts") or 0),
            "starts_waiting": total_queue,
            "queue_limit": int(limits.get("start_queue_size") or 0),
            "queue_percent": queue_percent,
            "queue_severity": _severity_from_percent(queue_percent),
            "waitress_threads": int(limits.get("waitress_threads") or 0),
            "reserved_http_threads": int(limits.get("reserved_http_threads") or 0),
            "top_computers": top_computers,
            "top_users": top_users,
        },
        "api": {
            "requests_total": requests_total,
            "requests_active": int(api.get("requests_active") or 0),
            "requests_active_peak": int(api.get("requests_active_peak") or 0),
            "requests_failed": int(api.get("requests_failed") or 0),
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
            "cache_hit_percent": cache_hit_percent,
            "not_modified": int(api.get("not_modified") or 0),
            "slow_requests": int(api.get("slow_requests") or 0),
            "duration_last_ms": float(api.get("duration_last_ms") or 0),
            "duration_average_ms": float(api.get("duration_average_ms") or 0),
            "duration_max_ms": float(api.get("duration_max_ms") or 0),
            "payload_last": _format_bytes(api.get("payload_last_bytes")),
            "payload_max": _format_bytes(api.get("payload_max_bytes")),
            "cache_entries": int(api.get("cache_entries") or 0),
            "last_success_at": str(api.get("last_success_at") or "—"),
            "last_failure_at": str(api.get("last_failure_at") or "—"),
            "last_error": str(api.get("last_error") or "")[:250],
        },
        "vnc_runtime": {
            "start_requests_total": int(vnc_runtime.get("start_requests_total") or 0),
            "start_success_total": int(vnc_runtime.get("start_success_total") or 0),
            "start_reused_total": int(vnc_runtime.get("start_reused_total") or 0),
            "start_failed_total": int(vnc_runtime.get("start_failed_total") or 0),
            "capacity_denied_total": int(vnc_runtime.get("capacity_denied_total") or 0),
            "unexpected_exits_total": int(vnc_runtime.get("unexpected_exits_total") or 0),
            "idle_stops_total": int(vnc_runtime.get("idle_stops_total") or 0),
            "last_success_at": str(vnc_runtime.get("last_success_at") or "—"),
            "last_failure_at": str(vnc_runtime.get("last_failure_at") or "—"),
            "last_failure_reason": str(vnc_runtime.get("last_failure_reason") or "")[:80],
            "recent_failures": safe_vnc_failures,
        },
        "alerts": alerts,
    }