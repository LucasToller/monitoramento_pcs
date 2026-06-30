import atexit
import json
import logging
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Dict, Optional

from app_core.config import (
    BASE_DIR,
    LOG_DIR,
    ULTRAVNC_AUTO_PASSWORDS_ENABLED,
    ULTRAVNC_KNOWN_SLOT_MAX_AUTH_FAILURES,
    ULTRAVNC_SAFE_AUTO_DISCOVERY_ENABLED,
    WEBSOCKIFY_BASE_PORT,
    WEBSOCKIFY_CLEANUP_INTERVAL_SECONDS,
    WEBSOCKIFY_DISABLE_NUMPY,
    WEBSOCKIFY_HEARTBEAT_SECONDS,
    WEBSOCKIFY_IDLE_TIMEOUT_SECONDS,
    WEBSOCKIFY_PORT_RANGE_SIZE,
    WEBSOCKIFY_RELEASE_GRACE_SECONDS,
    WEBSOCKIFY_START_TIMEOUT_SECONDS,
    WEBSOCKIFY_TERMINATE_TIMEOUT_SECONDS,
    ultravnc_passwords,
)
from app_core.database import get_db
from app_core.events import log_file
from app_core.monitoring import target_address
from app_core.utils import now_str
from app_core.vnc_capacity import VncCapacityLimits, get_vnc_capacity_limits

logger = logging.getLogger("monitoramento.vnc")


@dataclass
class VncClient:
    user_id: int
    source: str
    tab_id: str
    connected_at: float
    last_seen: float


@dataclass
class WebsockifyProcess:
    process: subprocess.Popen
    port: int
    target: str
    started_at: float
    last_seen: float
    clients: Dict[str, VncClient]


@dataclass(frozen=True)
class WebsockifyStartResult:
    ok: bool
    port: Optional[int] = None
    reason: str = ""
    message: str = ""
    detail: str = ""
    retry_after_seconds: int = 10

    @property
    def capacity_limited(self) -> bool:
        return self.reason in {
            "user_client_limit",
            "pc_client_limit",
            "global_client_limit",
            "proxy_limit",
            "start_queue_full",
            "start_queue_timeout",
        }


@dataclass(frozen=True)
class StartGateAcquireResult:
    acquired: bool
    reason: str = ""
    wait_seconds: float = 0.0


class WebsockifyStartGate:
    """Fila limitada para inicializações, com limite ajustável em execução."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._active = 0
        self._waiting = 0

    def acquire(self, *, max_active: int, max_queue: int, timeout_seconds: float) -> StartGateAcquireResult:
        max_active = max(1, int(max_active))
        max_queue = max(0, int(max_queue))
        timeout_seconds = max(1.0, float(timeout_seconds))
        started_at = time.monotonic()

        with self._condition:
            if self._active < max_active:
                self._active += 1
                return StartGateAcquireResult(True, wait_seconds=0.0)

            if self._waiting >= max_queue:
                return StartGateAcquireResult(False, reason="start_queue_full")

            self._waiting += 1
            try:
                deadline = started_at + timeout_seconds
                while self._active >= max_active:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return StartGateAcquireResult(
                            False,
                            reason="start_queue_timeout",
                            wait_seconds=time.monotonic() - started_at,
                        )
                    self._condition.wait(remaining)
                self._active += 1
                return StartGateAcquireResult(
                    True,
                    wait_seconds=time.monotonic() - started_at,
                )
            finally:
                self._waiting -= 1

    def release(self) -> None:
        with self._condition:
            if self._active > 0:
                self._active -= 1
            self._condition.notify_all()

    def snapshot(self) -> dict[str, int]:
        with self._condition:
            return {"active": self._active, "waiting": self._waiting}


vnc_processes: Dict[int, WebsockifyProcess] = {}
vnc_process_lock = threading.RLock()
vnc_port_lock = threading.Lock()
vnc_start_locks: Dict[int, threading.Lock] = {}
vnc_start_locks_guard = threading.Lock()
reserved_ports: set[int] = set()
_pending_clients: dict[str, tuple[int, VncClient]] = {}
_pending_proxy_pcs: set[int] = set()
websockify_start_gate = WebsockifyStartGate()
cleanup_stop_event = threading.Event()
cleanup_thread_lock = threading.Lock()
cleanup_thread_started = False

_vnc_metrics_lock = threading.RLock()
_vnc_metrics: dict[str, object] = {
    "start_requests_total": 0,
    "start_success_total": 0,
    "start_reused_total": 0,
    "start_failed_total": 0,
    "capacity_denied_total": 0,
    "unexpected_exits_total": 0,
    "idle_stops_total": 0,
    "last_success_at": "",
    "last_failure_at": "",
    "last_failure_reason": "",
    "last_failure_message": "",
}
_recent_vnc_failures: deque[dict[str, object]] = deque(maxlen=50)


def _metric_timestamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _record_vnc_start_request() -> None:
    with _vnc_metrics_lock:
        _vnc_metrics["start_requests_total"] = int(_vnc_metrics["start_requests_total"]) + 1


def _record_vnc_start_success(*, reused: bool) -> None:
    with _vnc_metrics_lock:
        _vnc_metrics["start_success_total"] = int(_vnc_metrics["start_success_total"]) + 1
        if reused:
            _vnc_metrics["start_reused_total"] = int(_vnc_metrics["start_reused_total"]) + 1
        _vnc_metrics["last_success_at"] = _metric_timestamp()


def _record_vnc_start_failure(
    reason: str,
    message: str,
    *,
    pc_id: int | None = None,
    capacity_limited: bool = False,
) -> None:
    occurred_at = _metric_timestamp()
    item = {
        "occurred_at": occurred_at,
        "pc_id": int(pc_id or 0),
        "reason": str(reason or "failure")[:80],
        "message": str(message or "Falha na abertura VNC")[:180],
        "capacity_limited": bool(capacity_limited),
    }
    with _vnc_metrics_lock:
        _vnc_metrics["start_failed_total"] = int(_vnc_metrics["start_failed_total"]) + 1
        if capacity_limited:
            _vnc_metrics["capacity_denied_total"] = int(_vnc_metrics["capacity_denied_total"]) + 1
        _vnc_metrics["last_failure_at"] = occurred_at
        _vnc_metrics["last_failure_reason"] = item["reason"]
        _vnc_metrics["last_failure_message"] = item["message"]
        _recent_vnc_failures.appendleft(item)


def get_vnc_runtime_metrics() -> dict[str, object]:
    with _vnc_metrics_lock:
        snapshot = dict(_vnc_metrics)
        snapshot["recent_failures"] = list(_recent_vnc_failures)
    return snapshot


def _pc_start_lock(pc_id: int) -> threading.Lock:
    with vnc_start_locks_guard:
        return vnc_start_locks.setdefault(pc_id, threading.Lock())


def is_process_alive(proc: subprocess.Popen) -> bool:
    return proc.poll() is None


def is_port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_port(
    host: str,
    port: int,
    timeout_seconds: float = WEBSOCKIFY_START_TIMEOUT_SECONDS,
    process: Optional[subprocess.Popen] = None,
) -> bool:
    deadline = time.monotonic() + max(0.5, timeout_seconds)
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            return False
        if is_port_open(host, port):
            return True
        time.sleep(0.15)
    return False


def _wait_for_websockify_start(pc_id: int, process: subprocess.Popen, port: int) -> bool:
    """Aguarda a porta com uma tolerância extra apenas para processo ainda vivo."""
    if wait_for_port(
        "127.0.0.1",
        port,
        WEBSOCKIFY_START_TIMEOUT_SECONDS,
        process=process,
    ):
        return True

    if process.poll() is not None:
        return False

    # O primeiro Python/Websockify pode demorar mais no Windows por antivírus,
    # unidade de rede e importação dos módulos. Não encerra um processo saudável
    # exatamente no primeiro limite: concede uma única tolerância controlada.
    grace_seconds = min(8.0, max(3.0, WEBSOCKIFY_START_TIMEOUT_SECONDS))
    logger.warning(
        "Inicialização lenta do Websockify para PC %s na porta %s; aguardando mais %.1fs.",
        pc_id,
        port,
        grace_seconds,
    )
    return wait_for_port(
        "127.0.0.1",
        port,
        grace_seconds,
        process=process,
    )


def _clear_saved_port(conn: sqlite3.Connection, pc_id: int, expected_port: Optional[int] = None) -> None:
    if expected_port is None:
        conn.execute(
            "UPDATE computadores SET websockify_port = NULL, atualizado_em = ? WHERE id = ?",
            (now_str(), pc_id),
        )
    else:
        conn.execute(
            """
            UPDATE computadores
               SET websockify_port = NULL, atualizado_em = ?
             WHERE id = ? AND websockify_port = ?
            """,
            (now_str(), pc_id, expected_port),
        )
    conn.commit()


def _release_reserved_port(port: Optional[int]) -> None:
    if not port:
        return
    with vnc_port_lock:
        reserved_ports.discard(int(port))


def _terminate_process(record: WebsockifyProcess) -> None:
    """Encerra o proxy e toda a árvore de processos criada por ele.

    No Windows, finalizar apenas o processo pai pode deixar processos filhos do
    Websockify vivos e mantendo a porta ocupada. Por isso, a árvore é encerrada
    diretamente com ``taskkill /T`` antes de qualquer fallback.
    """
    proc = record.process
    if not is_process_alive(proc):
        return

    timeout = max(0.5, WEBSOCKIFY_TERMINATE_TIMEOUT_SECONDS)

    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=max(5.0, timeout + 2.0),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            logger.debug("Falha ao encerrar a árvore Websockify PID %s com taskkill.", proc.pid, exc_info=True)
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                proc.terminate()
            except OSError:
                pass

    try:
        proc.wait(timeout=timeout)
        return
    except (subprocess.TimeoutExpired, OSError):
        pass

    if os.name == "nt":
        try:
            proc.kill()
        except OSError:
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except OSError:
                pass

    try:
        proc.wait(timeout=2)
    except (subprocess.TimeoutExpired, OSError):
        pass


def _cleanup_dead_processes() -> None:
    dead: list[tuple[int, WebsockifyProcess, Optional[int]]] = []

    with vnc_process_lock:
        for pc_id, record in list(vnc_processes.items()):
            return_code = record.process.poll()
            if return_code is not None:
                vnc_processes.pop(pc_id, None)
                dead.append((pc_id, record, return_code))

    if not dead:
        return

    with _vnc_metrics_lock:
        _vnc_metrics["unexpected_exits_total"] = int(_vnc_metrics["unexpected_exits_total"]) + len(dead)

    with get_db() as conn:
        for pc_id, record, return_code in dead:
            _release_reserved_port(record.port)
            _clear_saved_port(conn, pc_id, record.port)
            logger.warning(
                "Websockify do PC %s encerrou inesperadamente. porta=%s returncode=%s",
                pc_id,
                record.port,
                return_code,
            )


def active_websockify_ports() -> set[int]:
    _cleanup_dead_processes()
    with vnc_process_lock:
        return {
            record.port
            for record in vnc_processes.values()
            if is_process_alive(record.process)
        }


def _reserve_websockify_port(pc_id: int) -> Optional[int]:
    """Reserva uma porta única por vez, evitando corrida entre requests simultâneas."""
    with vnc_port_lock:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT id, websockify_port FROM computadores WHERE websockify_port IS NOT NULL"
            ).fetchall()

            saved_port = None
            used_by_other_pcs: set[int] = set()
            for row in rows:
                port = int(row["websockify_port"])
                if int(row["id"]) == pc_id:
                    saved_port = port
                else:
                    used_by_other_pcs.add(port)

            with vnc_process_lock:
                active_ports = {
                    record.port
                    for record in vnc_processes.values()
                    if is_process_alive(record.process)
                }

            unavailable = used_by_other_pcs | active_ports | reserved_ports
            port_limit = WEBSOCKIFY_BASE_PORT + max(1, WEBSOCKIFY_PORT_RANGE_SIZE)

            if (
                saved_port is not None
                and WEBSOCKIFY_BASE_PORT <= saved_port < port_limit
                and saved_port not in unavailable
                and not is_port_open("127.0.0.1", saved_port)
            ):
                selected_port = saved_port
            else:
                selected_port = None
                for candidate in range(WEBSOCKIFY_BASE_PORT, port_limit):
                    if candidate in unavailable:
                        continue
                    if is_port_open("127.0.0.1", candidate):
                        continue
                    selected_port = candidate
                    break

            if selected_port is None:
                logger.error(
                    "Nenhuma porta Websockify livre na faixa %s-%s para o PC %s.",
                    WEBSOCKIFY_BASE_PORT,
                    port_limit - 1,
                    pc_id,
                )
                return None

            reserved_ports.add(selected_port)
            conn.execute(
                "UPDATE computadores SET websockify_port = ?, atualizado_em = ? WHERE id = ?",
                (selected_port, now_str(), pc_id),
            )
            conn.commit()
            return selected_port


def _websockify_env() -> dict:
    env = os.environ.copy()

    # O websockify usa numpy apenas como aceleração opcional. Em Windows, cada
    # conexão pode abrir processos extras e aumentar muito o consumo de memória.
    if WEBSOCKIFY_DISABLE_NUMPY:
        fake_numpy_dir = str(BASE_DIR / "app_core" / "no_numpy")
        current_pythonpath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            fake_numpy_dir
            if not current_pythonpath
            else fake_numpy_dir + os.pathsep + current_pythonpath
        )
        env["OPENBLAS_NUM_THREADS"] = "1"
        env["OMP_NUM_THREADS"] = "1"
        env["MKL_NUM_THREADS"] = "1"
        env["NUMEXPR_NUM_THREADS"] = "1"

    return env


def _websockify_command(ws_port: int, target: str, vnc_port: int) -> list[str]:
    return [
        sys.executable,
        "-m",
        "websockify",
        "--verbose",
        f"0.0.0.0:{ws_port}",
        f"{target}:{vnc_port}",
    ]


def _client_capacity_message(reason: str, limits: VncCapacityLimits) -> tuple[str, str]:
    if reason == "user_client_limit":
        return (
            "Limite de telas ao vivo deste usuário atingido.",
            f"Feche outra tela VNC ou aguarde a liberação. Limite atual: {limits.max_clients_per_user} cliente(s) por usuário.",
        )
    if reason == "pc_client_limit":
        return (
            "Este computador já possui o número máximo de visualizadores.",
            f"O status continua sendo atualizado. Limite atual: {limits.max_clients_per_pc} cliente(s) simultâneo(s) por computador.",
        )
    if reason == "global_client_limit":
        return (
            "Capacidade global de telas ao vivo temporariamente atingida.",
            f"O monitoramento de status continua ativo. Limite atual do servidor: {limits.global_max_clients} cliente(s) VNC.",
        )
    if reason == "proxy_limit":
        return (
            "Capacidade de proxies Websockify temporariamente atingida.",
            f"O monitoramento de status continua ativo. Limite atual: {limits.max_active_proxies} proxy(ies) ativo(s).",
        )
    if reason == "start_queue_full":
        return (
            "Fila de abertura das telas ao vivo está cheia.",
            "Aguarde alguns segundos e tente novamente. Nenhum novo processo foi iniciado para esta solicitação.",
        )
    if reason == "start_queue_timeout":
        return (
            "A abertura da tela ao vivo excedeu o tempo máximo de espera.",
            f"A solicitação saiu da fila após {limits.start_queue_timeout_seconds:g}s para evitar sobrecarga no servidor.",
        )
    return (
        "Não foi possível iniciar o proxy Websockify.",
        "Verifique os logs do servidor e tente novamente.",
    )


def _failure_result(
    reason: str,
    limits: VncCapacityLimits,
    *,
    pc_id: int | None = None,
    retry_after: int = 10,
) -> WebsockifyStartResult:
    message, detail = _client_capacity_message(reason, limits)
    result = WebsockifyStartResult(
        ok=False,
        reason=reason,
        message=message,
        detail=detail,
        retry_after_seconds=max(1, int(retry_after)),
    )
    _record_vnc_start_failure(
        reason,
        message,
        pc_id=pc_id,
        capacity_limited=result.capacity_limited,
    )
    return result


def _technical_failure_result(
    reason: str,
    message: str,
    detail: str,
    *,
    pc_id: int | None = None,
) -> WebsockifyStartResult:
    result = WebsockifyStartResult(
        ok=False,
        reason=reason,
        message=message,
        detail=detail,
    )
    _record_vnc_start_failure(reason, message, pc_id=pc_id, capacity_limited=False)
    return result


def _client_counts_locked(pc_id: int, user_id: int) -> tuple[int, int, int]:
    global_count = len(_pending_clients)
    user_count = sum(1 for _pc_id, client in _pending_clients.values() if client.user_id == int(user_id))
    pc_count = sum(1 for pending_pc_id, _client in _pending_clients.values() if pending_pc_id == int(pc_id))

    for current_pc_id, record in vnc_processes.items():
        if not is_process_alive(record.process):
            continue
        global_count += len(record.clients)
        if int(current_pc_id) == int(pc_id):
            pc_count += len(record.clients)
        user_count += sum(1 for client in record.clients.values() if client.user_id == int(user_id))
    return global_count, user_count, pc_count


def _find_client_locked(client_token: str) -> tuple[int, VncClient] | None:
    pending = _pending_clients.get(client_token)
    if pending:
        return pending
    for pc_id, record in vnc_processes.items():
        client = record.clients.get(client_token)
        if client:
            return int(pc_id), client
    return None


def _check_client_capacity_locked(
    *,
    pc_id: int,
    client_token: str,
    user_id: int,
    limits: VncCapacityLimits,
) -> str:
    existing = _find_client_locked(client_token)
    if existing:
        return "" if existing[0] == int(pc_id) else "global_client_limit"

    global_count, user_count, pc_count = _client_counts_locked(pc_id, user_id)
    if global_count >= limits.global_max_clients:
        return "global_client_limit"
    if user_count >= limits.max_clients_per_user:
        return "user_client_limit"
    if pc_count >= limits.max_clients_per_pc:
        return "pc_client_limit"
    return ""


def _reserve_pending_capacity_locked(
    *,
    pc_id: int,
    client_token: Optional[str],
    user_id: int,
    source: str,
    tab_id: str,
    limits: VncCapacityLimits,
) -> str:
    active_proxy_count = sum(
        1 for record in vnc_processes.values() if is_process_alive(record.process)
    )
    if active_proxy_count + len(_pending_proxy_pcs) >= limits.max_active_proxies:
        return "proxy_limit"

    client: VncClient | None = None
    if client_token:
        denied = _check_client_capacity_locked(
            pc_id=pc_id,
            client_token=client_token,
            user_id=user_id,
            limits=limits,
        )
        if denied:
            return denied
        now = time.monotonic()
        client = VncClient(
            user_id=int(user_id),
            source=str(source or "direct")[:24],
            tab_id=str(tab_id or "")[:128],
            connected_at=now,
            last_seen=now,
        )

    _pending_proxy_pcs.add(int(pc_id))
    if client_token and client:
        _pending_clients[client_token] = (int(pc_id), client)
    return ""


def _release_pending_capacity_locked(pc_id: int, client_token: Optional[str]) -> None:
    _pending_proxy_pcs.discard(int(pc_id))
    if client_token:
        _pending_clients.pop(client_token, None)


def _add_client_to_existing_locked(
    *,
    record: WebsockifyProcess,
    pc_id: int,
    client_token: Optional[str],
    user_id: int,
    source: str,
    tab_id: str,
    limits: VncCapacityLimits,
) -> str:
    if not client_token:
        return ""
    denied = _check_client_capacity_locked(
        pc_id=pc_id,
        client_token=client_token,
        user_id=user_id,
        limits=limits,
    )
    if denied:
        return denied
    now = time.monotonic()
    record.clients[client_token] = VncClient(
        user_id=int(user_id),
        source=str(source or "direct")[:24],
        tab_id=str(tab_id or "")[:128],
        connected_at=now,
        last_seen=now,
    )
    record.last_seen = now
    return ""


def vnc_capacity_snapshot() -> dict[str, object]:
    _cleanup_dead_processes()
    limits = get_vnc_capacity_limits()
    gate = websockify_start_gate.snapshot()
    with vnc_process_lock:
        active_records = {
            pc_id: record
            for pc_id, record in vnc_processes.items()
            if is_process_alive(record.process)
        }
        clients = [client for record in active_records.values() for client in record.clients.values()]
        per_pc = {
            int(pc_id): len(record.clients)
            for pc_id, record in active_records.items()
            if record.clients
        }
        per_user: dict[int, int] = {}
        for client in clients:
            per_user[client.user_id] = per_user.get(client.user_id, 0) + 1
        return {
            "active_clients": len(clients),
            "pending_clients": len(_pending_clients),
            "active_proxies": len(active_records),
            "pending_proxies": len(_pending_proxy_pcs),
            "starts_active": gate["active"],
            "starts_waiting": gate["waiting"],
            "clients_per_pc": per_pc,
            "clients_per_user": per_user,
            "proxy_processes": [
                {
                    "pc_id": int(pc_id),
                    "pid": int(record.process.pid or 0),
                    "clients": len(record.clients),
                    "age_seconds": max(0, int(time.monotonic() - record.started_at)),
                }
                for pc_id, record in active_records.items()
            ],
            "limits": limits.as_dict(),
        }


def touch_websockify_for_pc(pc_id: int, client_token: str) -> bool:
    """Atualiza o heartbeat de uma tela noVNC já autorizada."""
    if not client_token:
        return False

    _cleanup_dead_processes()
    with vnc_process_lock:
        record = vnc_processes.get(pc_id)
        if not record or not is_process_alive(record.process):
            return False
        client = record.clients.get(client_token)
        if not client:
            return False
        now = time.monotonic()
        client.last_seen = now
        record.last_seen = now
        return True


def release_websockify_client(pc_id: int, client_token: str) -> bool:
    """Remove uma tela cliente sem encerrar sessões ainda utilizadas em outra aba."""
    if not client_token:
        return False

    with vnc_process_lock:
        pending = _pending_clients.pop(client_token, None)
        if pending:
            if pending[0] == int(pc_id):
                return True
            _pending_clients[client_token] = pending

        record = vnc_processes.get(pc_id)
        if not record:
            return False
        removed = record.clients.pop(client_token, None) is not None
        if removed and not record.clients:
            record.last_seen = time.monotonic()
        return removed


def start_websockify_for_pc(
    pc_id: int,
    client_token: Optional[str] = None,
    *,
    user_id: int | None = None,
    source: str = "system",
    tab_id: str = "",
) -> WebsockifyStartResult:
    """Inicia ou reutiliza um proxy aplicando limites globais no backend."""
    _record_vnc_start_request()
    normalized_user_id = int(user_id or 0)
    limits = get_vnc_capacity_limits()

    with _pc_start_lock(pc_id):
        _cleanup_dead_processes()

        with vnc_process_lock:
            existing = vnc_processes.get(pc_id)
            if existing and is_process_alive(existing.process):
                if is_port_open("127.0.0.1", existing.port):
                    denied = _add_client_to_existing_locked(
                        record=existing,
                        pc_id=pc_id,
                        client_token=client_token,
                        user_id=normalized_user_id,
                        source=source,
                        tab_id=tab_id,
                        limits=limits,
                    )
                    if denied:
                        return _failure_result(denied, limits, pc_id=pc_id)
                    existing.last_seen = time.monotonic()
                    _record_vnc_start_success(reused=True)
                    return WebsockifyStartResult(ok=True, port=existing.port)
                vnc_processes.pop(pc_id, None)
            else:
                existing = None

        if existing:
            _terminate_process(existing)
            _release_reserved_port(existing.port)
            with get_db() as conn:
                _clear_saved_port(conn, pc_id, existing.port)

        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
            if not pc:
                return _technical_failure_result(
                    "computer_not_found",
                    "Computador não encontrado.",
                    "Atualize a página e tente novamente.",
                    pc_id=pc_id,
                )
            target = target_address(pc)
            vnc_port = int(pc["porta_vnc"] or 5900)

        if not target:
            logger.error("Destino vazio para o Websockify do PC %s.", pc_id)
            log_file(f"ERRO WEBSOCKIFY PC {pc_id}: destino vazio.", "websockify_errors.log")
            return _technical_failure_result(
                "empty_target",
                "O computador não possui um destino VNC válido.",
                "Revise o Host/IP e o método de acesso cadastrados.",
                pc_id=pc_id,
            )

        gate_result = websockify_start_gate.acquire(
            max_active=limits.max_concurrent_starts,
            max_queue=limits.start_queue_size,
            timeout_seconds=limits.start_queue_timeout_seconds,
        )
        if not gate_result.acquired:
            return _failure_result(gate_result.reason, limits, pc_id=pc_id)

        capacity_reserved = False
        ws_port: Optional[int] = None
        try:
            if gate_result.wait_seconds >= 1.0:
                logger.info(
                    "PC %s aguardou %.1fs na fila de inicialização do Websockify.",
                    pc_id,
                    gate_result.wait_seconds,
                )

            with vnc_process_lock:
                denied = _reserve_pending_capacity_locked(
                    pc_id=pc_id,
                    client_token=client_token,
                    user_id=normalized_user_id,
                    source=source,
                    tab_id=tab_id,
                    limits=limits,
                )
                if denied:
                    return _failure_result(denied, limits, pc_id=pc_id)
                capacity_reserved = True

            # A porta só é reservada após obter vaga na fila e na capacidade global.
            ws_port = _reserve_websockify_port(pc_id)
            if ws_port is None:
                return _technical_failure_result(
                    "no_free_port",
                    "Não há uma porta Websockify disponível.",
                    "Revise a faixa de portas configurada e os processos que permanecem ativos.",
                    pc_id=pc_id,
                )

            cmd = _websockify_command(ws_port, target, vnc_port)
            log_path = LOG_DIR / f"websockify_pc_{pc_id}.log"
            creationflags = 0
            if os.name == "nt":
                creationflags = (
                    getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                )
            popen_kwargs = {
                "cwd": str(BASE_DIR),
                "env": _websockify_env(),
                "creationflags": creationflags,
            }
            if os.name != "nt":
                popen_kwargs["start_new_session"] = True

            log_file(
                f"START WEBSOCKIFY PC {pc_id}: porta={ws_port} destino={target}:{vnc_port}",
                "websockify_errors.log",
            )

            try:
                with log_path.open("a", encoding="utf-8") as log_handle:
                    proc = subprocess.Popen(
                        cmd,
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        **popen_kwargs,
                    )
            except Exception as exc:
                _release_reserved_port(ws_port)
                with get_db() as conn:
                    _clear_saved_port(conn, pc_id, ws_port)
                logger.exception("Falha ao iniciar Websockify do PC %s.", pc_id)
                log_file(
                    f"ERRO WEBSOCKIFY PC {pc_id}: falha ao iniciar subprocesso: {exc}",
                    "websockify_errors.log",
                )
                return _technical_failure_result(
                    "process_start_failed",
                    "Não foi possível iniciar o processo Websockify.",
                    "Consulte o log técnico do servidor para identificar a causa.",
                    pc_id=pc_id,
                )

            now = time.monotonic()
            record = WebsockifyProcess(
                process=proc,
                port=ws_port,
                target=f"{target}:{vnc_port}",
                started_at=now,
                last_seen=now,
                clients={},
            )
            with vnc_process_lock:
                if client_token:
                    pending = _pending_clients.pop(client_token, None)
                    if pending and pending[0] == int(pc_id):
                        record.clients[client_token] = pending[1]
                _pending_proxy_pcs.discard(int(pc_id))
                vnc_processes[pc_id] = record
                capacity_reserved = False
            _release_reserved_port(ws_port)

            if _wait_for_websockify_start(pc_id, proc, ws_port):
                logger.info(
                    "Websockify iniciado para PC %s na porta %s -> %s.",
                    pc_id,
                    ws_port,
                    record.target,
                )
                _record_vnc_start_success(reused=False)
                return WebsockifyStartResult(ok=True, port=ws_port)

            with vnc_process_lock:
                current = vnc_processes.get(pc_id)
                if current is record:
                    vnc_processes.pop(pc_id, None)

            return_code = proc.poll()
            _terminate_process(record)
            with get_db() as conn:
                _clear_saved_port(conn, pc_id, ws_port)

            total_wait = WEBSOCKIFY_START_TIMEOUT_SECONDS
            if return_code is None:
                total_wait += min(8.0, max(3.0, WEBSOCKIFY_START_TIMEOUT_SECONDS))

            message = (
                f"ERRO WEBSOCKIFY PC {pc_id}: porta {ws_port} não abriu em "
                f"{total_wait:.1f}s. returncode={return_code}"
            )
            logger.error(message)
            log_file(message, "websockify_errors.log")
            return _technical_failure_result(
                "port_start_timeout",
                "O proxy Websockify não abriu a porta dentro do tempo esperado.",
                "A solicitação foi encerrada para não manter um processo travado no servidor.",
                pc_id=pc_id,
            )
        finally:
            if capacity_reserved:
                with vnc_process_lock:
                    _release_pending_capacity_locked(pc_id, client_token)
            websockify_start_gate.release()


def stop_websockify_for_pc(pc_id: int) -> bool:
    with _pc_start_lock(pc_id):
        with vnc_process_lock:
            record = vnc_processes.pop(pc_id, None)

        if record:
            _terminate_process(record)
            _release_reserved_port(record.port)

        with get_db() as conn:
            _clear_saved_port(conn, pc_id, record.port if record else None)

        if record:
            logger.info("Websockify parado para o PC %s na porta %s.", pc_id, record.port)
        return record is not None


def cleanup_idle_websockify_processes() -> int:
    """Encerra proxies sem clientes ativos e remove heartbeats abandonados."""
    now = time.monotonic()
    to_stop: list[tuple[int, WebsockifyProcess, str]] = []

    with vnc_process_lock:
        for pc_id, record in list(vnc_processes.items()):
            if not is_process_alive(record.process):
                reason = f"encerrado com código {record.process.poll()}"
            else:
                stale_tokens = [
                    token
                    for token, client in record.clients.items()
                    if now - client.last_seen > WEBSOCKIFY_IDLE_TIMEOUT_SECONDS
                ]
                for token in stale_tokens:
                    record.clients.pop(token, None)

                if record.clients:
                    record.last_seen = max(client.last_seen for client in record.clients.values())
                    continue

                if now - record.last_seen <= WEBSOCKIFY_RELEASE_GRACE_SECONDS:
                    continue

                reason = (
                    f"sem clientes por mais de {WEBSOCKIFY_RELEASE_GRACE_SECONDS}s "
                    f"(heartbeat expira em {WEBSOCKIFY_IDLE_TIMEOUT_SECONDS}s)"
                )

            vnc_processes.pop(pc_id, None)
            to_stop.append((pc_id, record, reason))

    if not to_stop:
        return 0

    with get_db() as conn:
        for pc_id, record, reason in to_stop:
            _terminate_process(record)
            _release_reserved_port(record.port)
            _clear_saved_port(conn, pc_id, record.port)
            logger.info(
                "Websockify removido para PC %s, porta %s: %s.",
                pc_id,
                record.port,
                reason,
            )

    idle_stops = sum(1 for _pc_id, _record, reason in to_stop if reason.startswith("sem clientes"))
    if idle_stops:
        with _vnc_metrics_lock:
            _vnc_metrics["idle_stops_total"] = int(_vnc_metrics["idle_stops_total"]) + idle_stops

    return len(to_stop)


def websockify_cleanup_loop() -> None:
    while not cleanup_stop_event.wait(max(5, WEBSOCKIFY_CLEANUP_INTERVAL_SECONDS)):
        try:
            cleanup_idle_websockify_processes()
        except Exception:
            logger.exception("Falha no ciclo de limpeza do Websockify.")


def start_websockify_cleanup_thread() -> None:
    global cleanup_thread_started
    with cleanup_thread_lock:
        if cleanup_thread_started:
            return
        cleanup_thread_started = True
        cleanup_stop_event.clear()
        thread = threading.Thread(
            target=websockify_cleanup_loop,
            name="websockify-cleanup",
            daemon=True,
        )
        thread.start()
        logger.info(
            "Limpeza Websockify iniciada: intervalo=%ss, inatividade=%ss, liberação=%ss, heartbeat=%ss.",
            WEBSOCKIFY_CLEANUP_INTERVAL_SECONDS,
            WEBSOCKIFY_IDLE_TIMEOUT_SECONDS,
            WEBSOCKIFY_RELEASE_GRACE_SECONDS,
            WEBSOCKIFY_HEARTBEAT_SECONDS,
        )


def stop_all_websockify_processes() -> int:
    cleanup_stop_event.set()
    with vnc_process_lock:
        records = list(vnc_processes.items())
        vnc_processes.clear()
        _pending_clients.clear()
        _pending_proxy_pcs.clear()

    if not records:
        return 0

    try:
        with get_db() as conn:
            for pc_id, record in records:
                _terminate_process(record)
                _release_reserved_port(record.port)
                _clear_saved_port(conn, pc_id, record.port)
    except Exception:
        for _pc_id, record in records:
            _terminate_process(record)
            _release_reserved_port(record.port)
        logger.exception("Os processos Websockify foram encerrados, mas não foi possível limpar as portas no banco.")

    logger.info("Todos os %s processos Websockify gerenciados foram encerrados.", len(records))
    return len(records)


@dataclass(frozen=True)
class WebsockifyOrphanCleanupResult:
    status: str
    killed: tuple[tuple[int, int], ...] = ()
    remaining_ports: tuple[int, ...] = ()
    detail: str = ""
    used_fallback: bool = False


@dataclass(frozen=True)
class WebsockifyStartupCleanupResult:
    status: str
    managed_stopped: int
    orphan_killed: int
    remaining_ports: tuple[int, ...]
    message: str


_WINDOWS_STARTUP_CLEANUP_TOTAL_SECONDS = 12.0
_WINDOWS_NETSTAT_TIMEOUT_SECONDS = 3.0
_WINDOWS_POWERSHELL_TIMEOUT_SECONDS = 4.0
_WINDOWS_TASKKILL_TIMEOUT_SECONDS = 3.0


def _cleanup_time_left(deadline: float, maximum: float) -> float:
    return max(0.0, min(maximum, deadline - time.monotonic()))


def _short_command_error(value: object, limit: int = 180) -> str:
    text = " ".join(str(value or "").strip().split())
    if not text:
        return "sem detalhes"
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _extract_windows_listener_port(local_address: str) -> Optional[int]:
    value = (local_address or "").strip()
    if not value or ":" not in value:
        return None
    try:
        return int(value.rsplit(":", 1)[1])
    except (TypeError, ValueError):
        return None


def _parse_windows_netstat_listeners(output: str) -> dict[int, set[int]]:
    """Extrai porta e PID de listeners TCP do ``netstat -ano`` do Windows."""
    listeners: dict[int, set[int]] = {}
    port_max = WEBSOCKIFY_BASE_PORT + max(1, WEBSOCKIFY_PORT_RANGE_SIZE) - 1
    listening_states = {"LISTENING", "OUVINDO", "ESCUTANDO"}

    for raw_line in (output or "").splitlines():
        columns = raw_line.split()
        if len(columns) < 5 or columns[0].upper() != "TCP":
            continue
        if columns[-2].upper() not in listening_states:
            continue
        try:
            pid = int(columns[-1])
        except ValueError:
            continue
        port = _extract_windows_listener_port(columns[1])
        if port is None or not (WEBSOCKIFY_BASE_PORT <= port <= port_max):
            continue
        listeners.setdefault(port, set()).add(pid)

    return listeners


def _list_websockify_range_listeners_netstat(timeout_seconds: float) -> tuple[dict[int, set[int]], str, str]:
    if timeout_seconds <= 0:
        return {}, "timeout", "tempo total da limpeza esgotado antes da consulta de portas"

    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {}, "timeout", "consulta rápida de portas excedeu o tempo limite"
    except OSError as exc:
        return {}, "failure", f"netstat indisponível: {_short_command_error(exc)}"

    if result.returncode not in (0, None):
        return (
            {},
            "failure",
            f"netstat retornou código {result.returncode}: {_short_command_error(result.stderr)}",
        )

    return _parse_windows_netstat_listeners(result.stdout), "success", ""


def _list_websockify_range_listeners_powershell(timeout_seconds: float) -> tuple[dict[int, set[int]], str, str]:
    """Fallback restrito à faixa configurada, usado somente quando o netstat falha."""
    if timeout_seconds <= 0:
        return {}, "timeout", "tempo total da limpeza esgotado antes do método alternativo"

    cleanup_env = os.environ.copy()
    cleanup_env["MONITORAMENTO_WEBSOCKIFY_PORT_MIN"] = str(WEBSOCKIFY_BASE_PORT)
    cleanup_env["MONITORAMENTO_WEBSOCKIFY_PORT_MAX"] = str(
        WEBSOCKIFY_BASE_PORT + max(1, WEBSOCKIFY_PORT_RANGE_SIZE) - 1
    )
    command = r"""
$portMin = [int]$env:MONITORAMENTO_WEBSOCKIFY_PORT_MIN
$portMax = [int]$env:MONITORAMENTO_WEBSOCKIFY_PORT_MAX
Get-NetTCPConnection -State Listen -ErrorAction Stop |
    Where-Object { $_.LocalPort -ge $portMin -and $_.LocalPort -le $portMax } |
    ForEach-Object {
        Write-Output ('LISTENER|' + ([int]$_.LocalPort).ToString() + '|' + ([int]$_.OwningProcess).ToString())
    }
"""

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            env=cleanup_env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {}, "timeout", "método alternativo de consulta de portas excedeu o tempo limite"
    except OSError as exc:
        return {}, "failure", f"PowerShell indisponível: {_short_command_error(exc)}"

    if result.returncode not in (0, None):
        return (
            {},
            "failure",
            f"consulta alternativa retornou código {result.returncode}: {_short_command_error(result.stderr)}",
        )

    listeners: dict[int, set[int]] = {}
    for raw_line in result.stdout.splitlines():
        parts = raw_line.strip().split("|")
        if len(parts) != 3 or parts[0] != "LISTENER":
            continue
        try:
            port = int(parts[1])
            pid = int(parts[2])
        except ValueError:
            continue
        listeners.setdefault(port, set()).add(pid)
    return listeners, "success", ""


def _list_websockify_range_listeners(
    deadline: float,
    *,
    allow_fallback: bool = True,
) -> tuple[dict[int, set[int]], str, str, bool]:
    timeout = _cleanup_time_left(deadline, _WINDOWS_NETSTAT_TIMEOUT_SECONDS)
    listeners, status, detail = _list_websockify_range_listeners_netstat(timeout)
    if status == "success" or not allow_fallback:
        return listeners, status, detail, False

    fallback_timeout = _cleanup_time_left(deadline, _WINDOWS_POWERSHELL_TIMEOUT_SECONDS)
    fallback_listeners, fallback_status, fallback_detail = _list_websockify_range_listeners_powershell(
        fallback_timeout
    )
    if fallback_status == "success":
        recovery_detail = f"método rápido indisponível ({detail}); método alternativo utilizado"
        return fallback_listeners, "success", recovery_detail, True

    combined_status = "timeout" if "timeout" in {status, fallback_status} else "failure"
    combined_detail = f"{detail}; {fallback_detail}"
    return {}, combined_status, combined_detail, True


def _inspect_windows_processes(
    pids: set[int],
    timeout_seconds: float,
) -> tuple[dict[int, dict[str, str]], str, str]:
    if not pids:
        return {}, "success", ""
    if timeout_seconds <= 0:
        return {}, "timeout", "tempo total da limpeza esgotado antes da identificação dos processos"

    cleanup_env = os.environ.copy()
    cleanup_env["MONITORAMENTO_WEBSOCKIFY_PIDS"] = ",".join(str(pid) for pid in sorted(pids))
    command = r"""
$ids = @()
if ($env:MONITORAMENTO_WEBSOCKIFY_PIDS) {
    $ids = $env:MONITORAMENTO_WEBSOCKIFY_PIDS.Split(',') |
        ForEach-Object { [int]$_ }
}
$items = foreach ($pidValue in $ids) {
    $process = Get-CimInstance Win32_Process -Filter ("ProcessId = " + $pidValue) -ErrorAction SilentlyContinue
    if ($null -ne $process) {
        [pscustomobject]@{
            Pid = [int]$process.ProcessId
            ExecutablePath = [string]$process.ExecutablePath
            CommandLine = [string]$process.CommandLine
        }
    }
}
ConvertTo-Json -InputObject @($items) -Compress
"""

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            env=cleanup_env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {}, "timeout", "identificação dos processos ouvindo a faixa excedeu o tempo limite"
    except OSError as exc:
        return {}, "failure", f"não foi possível consultar os processos: {_short_command_error(exc)}"

    if result.returncode not in (0, None):
        return (
            {},
            "failure",
            f"consulta de processos retornou código {result.returncode}: {_short_command_error(result.stderr)}",
        )

    raw_json = (result.stdout or "").strip()
    if not raw_json:
        return {}, "success", ""
    try:
        payload = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        return {}, "failure", f"resposta inválida ao identificar processos: {_short_command_error(exc)}"

    if isinstance(payload, dict):
        payload = [payload]

    process_info: dict[int, dict[str, str]] = {}
    for item in payload if isinstance(payload, list) else []:
        try:
            pid = int(item.get("Pid"))
        except (AttributeError, TypeError, ValueError):
            continue
        process_info[pid] = {
            "executable_path": str(item.get("ExecutablePath") or ""),
            "command_line": str(item.get("CommandLine") or ""),
        }
    return process_info, "success", ""


def _is_expected_websockify_process(process_info: dict[str, str]) -> bool:
    executable_path = (process_info.get("executable_path") or "").strip()
    command_line = (process_info.get("command_line") or "").strip()
    if not command_line:
        return False

    expected_python = os.path.normcase(os.path.realpath(sys.executable))
    actual_python = ""
    if executable_path:
        try:
            actual_python = os.path.normcase(os.path.realpath(executable_path))
        except OSError:
            actual_python = os.path.normcase(executable_path)

    normalized_command = os.path.normcase(command_line)
    same_python = actual_python == expected_python or expected_python in normalized_command
    websockify_signature = bool(
        re.search(r"(?i)(?:^|\s|[\"'])-m\s+websockify(?:\s|$|[\"'])", command_line)
    )
    return same_python and websockify_signature


def _kill_windows_process_tree(pid: int, timeout_seconds: float) -> tuple[bool, str, bool]:
    if timeout_seconds <= 0:
        return False, "tempo total da limpeza esgotado antes de encerrar o processo", True
    try:
        result = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return False, f"encerramento do PID {pid} excedeu o tempo limite", True
    except OSError as exc:
        return False, f"não foi possível encerrar o PID {pid}: {_short_command_error(exc)}", False

    if result.returncode not in (0, None):
        return (
            False,
            f"taskkill retornou código {result.returncode} para o PID {pid}: {_short_command_error(result.stderr)}",
            False,
        )
    return True, "", False


def _cleanup_orphan_websockify_processes_windows() -> WebsockifyOrphanCleanupResult:
    """Limpa somente listeners confirmados como Websockify desta instalação.

    O método rápido consulta primeiro as portas da faixa com ``netstat``. O
    PowerShell é usado apenas como fallback ou para identificar os poucos PIDs
    encontrados, evitando enumerar todos os processos do Windows na inicialização.
    """
    if os.name != "nt":
        return WebsockifyOrphanCleanupResult(status="success")

    deadline = time.monotonic() + _WINDOWS_STARTUP_CLEANUP_TOTAL_SECONDS
    listeners, status, detail, used_fallback = _list_websockify_range_listeners(deadline)
    if status != "success":
        return WebsockifyOrphanCleanupResult(
            status=status,
            remaining_ports=tuple(sorted(listeners)),
            detail=detail,
            used_fallback=used_fallback,
        )
    if not listeners:
        return WebsockifyOrphanCleanupResult(
            status="success",
            detail=detail,
            used_fallback=used_fallback,
        )

    pids = {pid for owners in listeners.values() for pid in owners}
    process_timeout = _cleanup_time_left(deadline, _WINDOWS_POWERSHELL_TIMEOUT_SECONDS)
    process_info, process_status, process_detail = _inspect_windows_processes(pids, process_timeout)
    if process_status != "success":
        return WebsockifyOrphanCleanupResult(
            status=process_status,
            remaining_ports=tuple(sorted(listeners)),
            detail=process_detail,
            used_fallback=used_fallback,
        )

    ports_by_pid: dict[int, list[int]] = {}
    for port, owners in listeners.items():
        for pid in owners:
            ports_by_pid.setdefault(pid, []).append(port)

    killed: list[tuple[int, int]] = []
    timeout_occurred = False
    kill_errors: list[str] = []
    for pid in sorted(pids):
        info = process_info.get(pid)
        if not info or not _is_expected_websockify_process(info):
            continue
        kill_timeout = _cleanup_time_left(deadline, _WINDOWS_TASKKILL_TIMEOUT_SECONDS)
        success, kill_detail, timed_out = _kill_windows_process_tree(pid, kill_timeout)
        timeout_occurred = timeout_occurred or timed_out
        if success:
            killed.append((pid, min(ports_by_pid.get(pid, [0]))))
        elif kill_detail:
            kill_errors.append(kill_detail)

    if killed:
        remaining_sleep = _cleanup_time_left(deadline, 0.35)
        if remaining_sleep > 0:
            time.sleep(remaining_sleep)

    final_listeners, final_status, final_detail, final_fallback = _list_websockify_range_listeners(deadline)
    used_fallback = used_fallback or final_fallback
    if final_status != "success":
        status = "timeout" if timeout_occurred or final_status == "timeout" else "failure"
        details = [item for item in (detail, final_detail, *kill_errors) if item]
        return WebsockifyOrphanCleanupResult(
            status=status,
            killed=tuple(killed),
            remaining_ports=tuple(sorted(listeners)),
            detail="; ".join(details),
            used_fallback=used_fallback,
        )

    remaining_ports = tuple(sorted(final_listeners))
    if timeout_occurred:
        final_status = "timeout"
    elif remaining_ports:
        final_status = "partial"
    elif kill_errors:
        final_status = "success"
    else:
        final_status = "success"

    details = [item for item in (detail, final_detail, *kill_errors) if item]
    return WebsockifyOrphanCleanupResult(
        status=final_status,
        killed=tuple(killed),
        remaining_ports=remaining_ports,
        detail="; ".join(details),
        used_fallback=used_fallback,
    )


def _write_startup_cleanup_log(level: int, message: str) -> None:
    logger.log(level, message)
    try:
        LOG_DIR.mkdir(exist_ok=True)
        with open(LOG_DIR / "websockify_errors.log", "a", encoding="utf-8") as handle:
            handle.write(f"{now_str()} - {message}\n")
    except OSError:
        logger.debug("Não foi possível gravar o resumo da limpeza Websockify no arquivo específico.", exc_info=True)


def _build_startup_cleanup_message(
    status: str,
    managed_stopped: int,
    orphan_result: WebsockifyOrphanCleanupResult,
    extra_errors: list[str],
) -> str:
    port_max = WEBSOCKIFY_BASE_PORT + max(1, WEBSOCKIFY_PORT_RANGE_SIZE) - 1
    base_counts = (
        f"{managed_stopped} processo(s) gerenciado(s) e "
        f"{len(orphan_result.killed)} processo(s) órfão(s) encerrado(s)"
    )
    fallback_note = " Método alternativo de consulta foi utilizado." if orphan_result.used_fallback else ""

    if status == "success":
        return (
            f"Limpeza Websockify concluída: {base_counts}; "
            f"faixa {WEBSOCKIFY_BASE_PORT}-{port_max} verificada sem listeners órfãos."
            + fallback_note
        )
    if status == "partial":
        ports = ", ".join(map(str, orphan_result.remaining_ports)) or "não identificadas"
        return (
            f"Limpeza Websockify parcial: {base_counts}; portas ainda ocupadas: {ports}. "
            "O servidor continuará e essas portas serão ignoradas na próxima reserva."
            + fallback_note
        )
    if status == "timeout":
        detail = _short_command_error(orphan_result.detail)
        return (
            f"A limpeza Websockify excedeu o limite de {_WINDOWS_STARTUP_CLEANUP_TOTAL_SECONDS:g}s "
            f"({detail}). O servidor continuará e evitará portas que permanecerem ocupadas."
            + fallback_note
        )

    error_detail = "; ".join(extra_errors) or orphan_result.detail or "falha não detalhada"
    return (
        f"Falha na limpeza Websockify: {_short_command_error(error_detail)}. "
        "O servidor continuará; a reserva de portas verificará cada porta antes do uso."
        + fallback_note
    )


def cleanup_stale_websockify_processes() -> WebsockifyStartupCleanupResult:
    """Limpa proxies antigos sem impedir a inicialização do servidor."""
    managed_stopped = 0
    extra_errors: list[str] = []

    try:
        managed_stopped = stop_all_websockify_processes()
    except Exception as exc:
        extra_errors.append(f"processos gerenciados: {_short_command_error(exc)}")

    try:
        orphan_result = _cleanup_orphan_websockify_processes_windows()
    except Exception as exc:
        orphan_result = WebsockifyOrphanCleanupResult(
            status="failure",
            detail=f"limpeza de órfãos: {_short_command_error(exc)}",
        )

    try:
        with get_db() as conn:
            conn.execute("UPDATE computadores SET websockify_port = NULL")
            conn.commit()
    except Exception as exc:
        extra_errors.append(f"banco: {_short_command_error(exc)}")

    with vnc_port_lock:
        reserved_ports.clear()

    if extra_errors:
        final_status = "failure"
    elif orphan_result.status in {"partial", "timeout", "failure"}:
        final_status = orphan_result.status
    else:
        final_status = "success"

    message = _build_startup_cleanup_message(
        final_status,
        managed_stopped,
        orphan_result,
        extra_errors,
    )
    level = {
        "success": logging.INFO,
        "partial": logging.WARNING,
        "timeout": logging.WARNING,
        "failure": logging.ERROR,
    }[final_status]
    _write_startup_cleanup_log(level, message)

    return WebsockifyStartupCleanupResult(
        status=final_status,
        managed_stopped=managed_stopped,
        orphan_killed=len(orphan_result.killed),
        remaining_ports=orphan_result.remaining_ports,
        message=message,
    )

def configured_vnc_password_slots() -> list[int]:
    return [item["slot"] for item in ultravnc_passwords()]


def _row_value(row, key: str, default=None):
    try:
        return row[key] if key in row.keys() else default
    except Exception:
        try:
            return row.get(key, default)
        except Exception:
            return default


def persist_validated_vnc_slot(
    conn: sqlite3.Connection,
    pc_id: int,
    slot: int,
) -> dict:
    """Confirma de forma idempotente o slot que autenticou com sucesso.

    A senha real continua exclusivamente no ``.env``. O banco armazena somente
    o número do slot, a última validação e a contagem de falhas consecutivas.
    """
    current = conn.execute(
        """
        SELECT vnc_password_slot, vnc_password_slot_validado_em,
               vnc_password_slot_falhas, vnc_password_slot_ultima_falha,
               vnc_password_slot_ultimo_erro
        FROM computadores
        WHERE id = ?
        """,
        (pc_id,),
    ).fetchone()
    if not current:
        return {"ok": False, "error": "Computador não encontrado."}

    previous_slot = int(_row_value(current, "vnc_password_slot", 0) or 0)
    previous_failures = int(_row_value(current, "vnc_password_slot_falhas", 0) or 0)
    previous_validated_at = _row_value(current, "vnc_password_slot_validado_em")
    validated_at = now_str()

    conn.execute(
        """
        UPDATE computadores
           SET vnc_password_slot = ?,
               vnc_password_slot_validado_em = ?,
               vnc_password_slot_falhas = 0,
               vnc_password_slot_ultima_falha = NULL,
               vnc_password_slot_ultimo_erro = NULL,
               atualizado_em = ?
         WHERE id = ?
        """,
        (slot, validated_at, validated_at, pc_id),
    )

    return {
        "ok": True,
        "slot": slot,
        "validated_at": validated_at,
        "previous_slot": previous_slot,
        "previous_failures": previous_failures,
        "previous_validated_at": previous_validated_at,
        "changed": previous_slot != slot,
        "revalidated": previous_slot == slot and (previous_failures > 0 or not previous_validated_at),
    }


def is_explicit_vnc_auth_failure(reason: str) -> bool:
    text = str(reason or "").strip().casefold()
    markers = (
        "authentication rejected",
        "authentication failure",
        "authentication failed",
        "security failure",
        "senha ultravnc recusada",
        "senha foi recusada",
        "credencial recusada",
    )
    return any(marker in text for marker in markers)


def register_known_slot_auth_failure(
    conn: sqlite3.Connection,
    pc_id: int,
    attempted_slot: int,
    reason: str,
) -> dict:
    """Conta apenas recusas explícitas do slot salvo.

    Timeout, computador offline, proxy indisponível e queda de conexão não
    invalidam o cache. Após o limite configurado, somente a referência ao slot é
    removida para que a descoberta segura possa ser executada novamente.
    """
    if not attempted_slot or not is_explicit_vnc_auth_failure(reason):
        return {"counted": False, "slot_invalidated": False}

    current = conn.execute(
        """
        SELECT vnc_password_slot, vnc_password_slot_falhas
        FROM computadores
        WHERE id = ?
        """,
        (pc_id,),
    ).fetchone()
    if not current:
        return {"counted": False, "slot_invalidated": False}

    saved_slot = int(_row_value(current, "vnc_password_slot", 0) or 0)
    if saved_slot != int(attempted_slot):
        return {"counted": False, "slot_invalidated": False}

    failures = int(_row_value(current, "vnc_password_slot_falhas", 0) or 0) + 1
    failed_at = now_str()
    failure_reason = str(reason or "").strip()[:300]
    invalidated = failures >= ULTRAVNC_KNOWN_SLOT_MAX_AUTH_FAILURES

    if invalidated:
        conn.execute(
            """
            UPDATE computadores
               SET vnc_password_slot = NULL,
                   vnc_password_slot_validado_em = NULL,
                   vnc_password_slot_falhas = ?,
                   vnc_password_slot_ultima_falha = ?,
                   vnc_password_slot_ultimo_erro = ?,
                   atualizado_em = ?
             WHERE id = ?
            """,
            (failures, failed_at, failure_reason, failed_at, pc_id),
        )
    else:
        conn.execute(
            """
            UPDATE computadores
               SET vnc_password_slot_falhas = ?,
                   vnc_password_slot_ultima_falha = ?,
                   vnc_password_slot_ultimo_erro = ?,
                   atualizado_em = ?
             WHERE id = ?
            """,
            (failures, failed_at, failure_reason, failed_at, pc_id),
        )

    return {
        "counted": True,
        "slot_invalidated": invalidated,
        "slot": attempted_slot,
        "failures": failures,
        "max_failures": ULTRAVNC_KNOWN_SLOT_MAX_AUTH_FAILURES,
        "failed_at": failed_at,
        "reason": failure_reason,
    }


def vnc_slot_cache_info(pc) -> dict:
    slot = int(_row_value(pc, "vnc_password_slot", 0) or 0)
    failures = int(_row_value(pc, "vnc_password_slot_falhas", 0) or 0)
    validated_at = _row_value(pc, "vnc_password_slot_validado_em")
    last_failure = _row_value(pc, "vnc_password_slot_ultima_falha")
    last_error = _row_value(pc, "vnc_password_slot_ultimo_erro")

    if slot and validated_at:
        status = "Validada"
        label = f"Senha {slot} validada"
    elif slot:
        status = "Aguardando confirmação"
        label = f"Senha {slot} configurada"
    elif failures:
        status = "Recalibração necessária"
        label = "Não detectada"
    else:
        status = "Não detectada"
        label = "Não detectada"

    return {
        "slot": slot,
        "label": label,
        "status": status,
        "validated_at": validated_at,
        "failures": failures,
        "last_failure": last_failure,
        "last_error": last_error,
        "max_failures": ULTRAVNC_KNOWN_SLOT_MAX_AUTH_FAILURES,
    }


def vnc_password_options_for_pc(pc, embedded: bool = False) -> list[dict]:
    """Ordena os slots sem armazenar a senha real no SQLite.

    Um computador calibrado recebe primeiro — e no Wallboard somente — o slot
    já validado. Para computador sem slot, o Wallboard recebe todos os slots
    apenas quando a descoberta segura estiver habilitada; o JavaScript testa um
    por vez e respeita um cooldown longo após cada falha de autenticação.
    """
    if not ULTRAVNC_AUTO_PASSWORDS_ENABLED:
        return []

    options = ultravnc_passwords()
    if not options:
        return []

    try:
        known_slot = int(pc["vnc_password_slot"] or 0)
    except Exception:
        known_slot = 0

    preferred = [item.copy() for item in options if item["slot"] == known_slot]
    remaining = [item.copy() for item in options if item["slot"] != known_slot]

    if embedded:
        if preferred:
            return preferred
        return [item.copy() for item in options] if ULTRAVNC_SAFE_AUTO_DISCOVERY_ENABLED else []

    return preferred + remaining


def masked_vnc_slot(pc) -> str:
    info = vnc_slot_cache_info(pc)
    return f"{info['label']} (******)" if info["slot"] else info["label"]


atexit.register(stop_all_websockify_processes)