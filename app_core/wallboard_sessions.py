import atexit
from collections import deque
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from app_core.config import (
    WALLBOARD_SESSION_CLEANUP_INTERVAL_SECONDS,
    WALLBOARD_SESSION_TIMEOUT_SECONDS,
)

logger = logging.getLogger("monitoramento.wallboard_sessions")

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_-]{12,128}$")


@dataclass
class WallboardTabSession:
    tab_id: str
    page_instance_id: str
    user_id: int
    username: str
    login_session_id: str
    opened_at: float
    last_seen: float
    opened_at_epoch: float
    last_seen_epoch: float
    mode: str = "compacto"
    visibility: str = "visible"
    paused: bool = False
    pause_reason: str = ""
    paused_at_epoch: float | None = None
    filters: dict[str, Any] = field(default_factory=dict)
    live_pc_ids: set[int] = field(default_factory=set)
    clients: dict[str, int] = field(default_factory=dict)


_sessions: dict[str, WallboardTabSession] = {}
_client_index: dict[str, tuple[str, str, int, str, int]] = {}
_recently_closed: deque[dict[str, Any]] = deque(maxlen=100)
_lock = threading.RLock()
_cleanup_stop_event = threading.Event()
_cleanup_thread_lock = threading.Lock()
_cleanup_thread_started = False


def valid_wallboard_identifier(value: str) -> bool:
    return bool(value and _IDENTIFIER_RE.fullmatch(str(value)))


def _clean_mode(value: object) -> str:
    mode = str(value or "compacto").strip().lower()
    return mode if mode in {"compacto", "vnc"} else "compacto"


def _clean_visibility(value: object) -> str:
    visibility = str(value or "visible").strip().lower()
    return visibility if visibility in {"visible", "hidden"} else "visible"


def _clean_filters(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}

    result: dict[str, Any] = {}
    for key in ("categoria", "status", "ordem"):
        text = str(value.get(key) or "").strip()
        result[key] = text[:120]

    sectors = value.get("setores")
    if not isinstance(sectors, list):
        sectors = []
    clean_sectors: list[str] = []
    seen: set[str] = set()
    for item in sectors[:100]:
        text = str(item or "").strip()[:120]
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            clean_sectors.append(text)
    result["setores"] = clean_sectors

    current_url = str(value.get("url") or "").strip()
    if current_url:
        result["url"] = current_url[:1000]
    return result


def _clean_pc_ids(value: object) -> set[int]:
    if not isinstance(value, list):
        return set()
    result: set[int] = set()
    for item in value[:500]:
        try:
            pc_id = int(item)
        except (TypeError, ValueError):
            continue
        if pc_id > 0:
            result.add(pc_id)
    return result


def _record_matches(
    record: WallboardTabSession,
    *,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
) -> bool:
    return bool(
        record.page_instance_id == page_instance_id
        and record.user_id == int(user_id)
        and record.login_session_id == login_session_id
    )


def register_wallboard_tab(
    *,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    username: str,
    login_session_id: str,
    mode: object,
    visibility: object,
    filters: object,
    live_pc_ids: object,
) -> dict[str, Any]:
    if not valid_wallboard_identifier(tab_id) or not valid_wallboard_identifier(page_instance_id):
        return {"ok": False, "reason": "invalid_identifier"}
    if not login_session_id:
        return {"ok": False, "reason": "invalid_login_session"}

    now = time.monotonic()
    with _lock:
        existing = _sessions.get(tab_id)
        if existing and not _record_matches(
            existing,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return {"ok": False, "reason": "tab_id_in_use"}

        if existing:
            existing.last_seen = now
            existing.last_seen_epoch = time.time()
            existing.mode = _clean_mode(mode)
            existing.visibility = _clean_visibility(visibility)
            existing.filters = _clean_filters(filters)
            existing.live_pc_ids = _clean_pc_ids(live_pc_ids) | set(existing.clients.values())
            created = False
        else:
            _sessions[tab_id] = WallboardTabSession(
                tab_id=tab_id,
                page_instance_id=page_instance_id,
                user_id=int(user_id),
                username=str(username or "")[:120],
                login_session_id=login_session_id,
                opened_at=now,
                last_seen=now,
                opened_at_epoch=time.time(),
                last_seen_epoch=time.time(),
                mode=_clean_mode(mode),
                visibility=_clean_visibility(visibility),
                filters=_clean_filters(filters),
                live_pc_ids=_clean_pc_ids(live_pc_ids),
            )
            created = True

    if created:
        logger.info("Aba do Wallboard registrada: usuário=%s aba=%s.", username, tab_id[:12])
    return {"ok": True, "created": created}


def touch_wallboard_tab(
    *,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
    mode: object,
    visibility: object,
    filters: object,
    live_pc_ids: object,
) -> bool:
    now = time.monotonic()
    with _lock:
        record = _sessions.get(tab_id)
        if not record or not _record_matches(
            record,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return False
        record.last_seen = now
        record.last_seen_epoch = time.time()
        record.mode = _clean_mode(mode)
        record.visibility = _clean_visibility(visibility)
        record.filters = _clean_filters(filters)
        record.live_pc_ids = _clean_pc_ids(live_pc_ids) | set(record.clients.values())
        return True


def wallboard_tab_is_active(
    *,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
) -> bool:
    with _lock:
        record = _sessions.get(tab_id)
        if not record or not _record_matches(
            record,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return False
        return (
            not record.paused
            and time.monotonic() - record.last_seen <= WALLBOARD_SESSION_TIMEOUT_SECONDS
        )


def check_wallboard_live_tab_capacity(
    *,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
    max_live_tabs_per_user: int,
) -> dict[str, Any]:
    """Autoriza somente as primeiras abas ao vivo do usuário.

    A aba continua registrada e recebendo status quando fica fora do limite;
    apenas a abertura das telas noVNC é bloqueada. A ordenação por horário de
    abertura torna o comportamento previsível e impede corrida entre abas.
    """
    limit = max(1, int(max_live_tabs_per_user))
    now = time.monotonic()
    with _lock:
        current = _sessions.get(tab_id)
        if not current or not _record_matches(
            current,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return {"ok": False, "reason": "inactive_tab", "limit": limit}
        if now - current.last_seen > WALLBOARD_SESSION_TIMEOUT_SECONDS:
            return {"ok": False, "reason": "inactive_tab", "limit": limit}
        if current.paused:
            return {"ok": False, "reason": "paused_tab", "limit": limit}

        live_tabs = [
            record
            for record in _sessions.values()
            if record.user_id == int(user_id)
            and record.mode == "vnc"
            and not record.paused
            and now - record.last_seen <= WALLBOARD_SESSION_TIMEOUT_SECONDS
        ]
        live_tabs.sort(key=lambda record: (record.opened_at, record.tab_id))
        allowed_ids = {record.tab_id for record in live_tabs[:limit]}
        if current.tab_id not in allowed_ids:
            return {
                "ok": False,
                "reason": "live_tab_limit",
                "limit": limit,
                "active_live_tabs": len(live_tabs),
            }
        return {
            "ok": True,
            "limit": limit,
            "active_live_tabs": len(live_tabs),
        }


def attach_wallboard_vnc_client(
    *,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
    pc_id: int,
    client_token: str,
) -> bool:
    if not client_token:
        return False

    with _lock:
        record = _sessions.get(tab_id)
        if not record or not _record_matches(
            record,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return False
        if time.monotonic() - record.last_seen > WALLBOARD_SESSION_TIMEOUT_SECONDS:
            return False
        if record.paused:
            return False

        previous = _client_index.get(client_token)
        if previous:
            previous_record = _sessions.get(previous[0])
            if previous_record:
                previous_record.clients.pop(client_token, None)

        record.clients[client_token] = int(pc_id)
        record.live_pc_ids.add(int(pc_id))
        record.last_seen = time.monotonic()
        record.last_seen_epoch = time.time()
        _client_index[client_token] = (
            tab_id,
            page_instance_id,
            int(user_id),
            login_session_id,
            int(pc_id),
        )
        return True


def validate_and_touch_wallboard_client(
    *,
    pc_id: int,
    client_token: str,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
) -> Optional[bool]:
    """Retorna ``None`` para cliente direto, ``True`` para cliente válido e ``False`` para vínculo inválido."""
    if not client_token:
        return False

    with _lock:
        reference = _client_index.get(client_token)
        if reference is None:
            # Clientes da tela individual não possuem identificadores de aba.
            # Um iframe do Wallboard que perdeu seu vínculo não pode voltar a
            # registrar o token apenas omitindo o índice já expirado.
            return None if not tab_id and not page_instance_id else False

        expected = (tab_id, page_instance_id, int(user_id), login_session_id, int(pc_id))
        if reference != expected:
            return False

        record = _sessions.get(tab_id)
        if not record or not _record_matches(
            record,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return False
        if time.monotonic() - record.last_seen > WALLBOARD_SESSION_TIMEOUT_SECONDS:
            return False
        if record.paused:
            return False

        now = time.monotonic()
        record.last_seen = now
        record.last_seen_epoch = time.time()
        record.live_pc_ids.add(int(pc_id))
        return True


def pause_wallboard_tab(
    *,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
    reason: str = "pausa",
) -> dict[str, Any]:
    client_pairs: list[tuple[str, int]] = []
    with _lock:
        record = _sessions.get(tab_id)
        if not record or not _record_matches(
            record,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return {"ok": False, "reason": "inactive_tab", "released": 0}

        record.paused = True
        record.pause_reason = str(reason or "pausa")[:80]
        record.paused_at_epoch = time.time()
        record.last_seen = time.monotonic()
        record.last_seen_epoch = time.time()
        client_pairs = list(record.clients.items())
        for client_token, _pc_id in client_pairs:
            _client_index.pop(client_token, None)
        record.clients.clear()
        record.live_pc_ids.clear()

    released = 0
    if client_pairs:
        try:
            from app_core.vnc_service import release_websockify_client
        except Exception:
            logger.exception("Não foi possível carregar o serviço VNC ao pausar a aba %s.", tab_id[:12])
        else:
            for client_token, pc_id in client_pairs:
                try:
                    if release_websockify_client(pc_id, client_token):
                        released += 1
                except Exception:
                    logger.exception(
                        "Falha ao liberar cliente VNC durante a pausa da aba %s para o PC %s.",
                        tab_id[:12],
                        pc_id,
                    )

    logger.info(
        "Aba do Wallboard pausada: aba=%s motivo=%s clientes_vnc=%s.",
        tab_id[:12],
        str(reason or "pausa")[:80],
        released,
    )
    return {"ok": True, "paused": True, "released": released}


def resume_wallboard_tab(
    *,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
    visibility: object = "visible",
) -> dict[str, Any]:
    with _lock:
        record = _sessions.get(tab_id)
        if not record or not _record_matches(
            record,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return {"ok": False, "reason": "inactive_tab"}
        record.paused = False
        record.pause_reason = ""
        record.paused_at_epoch = None
        record.visibility = _clean_visibility(visibility)
        record.last_seen = time.monotonic()
        record.last_seen_epoch = time.time()
    logger.info("Aba do Wallboard retomada: aba=%s.", tab_id[:12])
    return {"ok": True, "paused": False}


def detach_wallboard_vnc_client(client_token: str) -> bool:
    if not client_token:
        return False
    with _lock:
        reference = _client_index.pop(client_token, None)
        if not reference:
            return False
        record = _sessions.get(reference[0])
        if record:
            record.clients.pop(client_token, None)
            record.live_pc_ids = set(record.clients.values())
        return True


def _pop_session_locked(tab_id: str) -> Optional[WallboardTabSession]:
    record = _sessions.pop(tab_id, None)
    if not record:
        return None
    for token in list(record.clients):
        _client_index.pop(token, None)
    return record


def _release_record_clients(record: WallboardTabSession, reason: str) -> int:
    released = 0
    if record.clients:
        try:
            from app_core.vnc_service import release_websockify_client
        except Exception:
            logger.exception("Não foi possível carregar o serviço VNC durante a liberação da aba %s.", record.tab_id[:12])
        else:
            for client_token, pc_id in list(record.clients.items()):
                try:
                    if release_websockify_client(pc_id, client_token):
                        released += 1
                except Exception:
                    logger.exception(
                        "Falha ao liberar cliente VNC da aba %s para o PC %s.",
                        record.tab_id[:12],
                        pc_id,
                    )

    closed_at = time.time()
    with _lock:
        _recently_closed.appendleft(
            {
                "tab_id": record.tab_id,
                "user_id": record.user_id,
                "username": record.username,
                "mode": record.mode,
                "reason": reason,
                "opened_at_epoch": record.opened_at_epoch,
                "closed_at_epoch": closed_at,
                "duration_seconds": max(0, int(closed_at - record.opened_at_epoch)),
                "vnc_clients": len(record.clients),
                "vnc_clients_released": released,
            }
        )

    logger.info(
        "Aba do Wallboard encerrada: usuário=%s aba=%s motivo=%s clientes_vnc=%s.",
        record.username,
        record.tab_id[:12],
        reason,
        released,
    )
    return released


def close_wallboard_tab(
    *,
    tab_id: str,
    page_instance_id: str,
    user_id: int,
    login_session_id: str,
    reason: str = "fechamento",
) -> bool:
    with _lock:
        record = _sessions.get(tab_id)
        if not record or not _record_matches(
            record,
            page_instance_id=page_instance_id,
            user_id=user_id,
            login_session_id=login_session_id,
        ):
            return False
        record = _pop_session_locked(tab_id)

    if record:
        _release_record_clients(record, reason[:80])
        return True
    return False


def close_wallboard_tabs_for_login(user_id: int, login_session_id: str, reason: str = "logout") -> int:
    removed: list[WallboardTabSession] = []
    with _lock:
        for tab_id, record in list(_sessions.items()):
            if record.user_id == int(user_id) and record.login_session_id == login_session_id:
                popped = _pop_session_locked(tab_id)
                if popped:
                    removed.append(popped)

    for record in removed:
        _release_record_clients(record, reason)
    return len(removed)


def cleanup_expired_wallboard_tabs() -> int:
    now = time.monotonic()
    expired: list[WallboardTabSession] = []
    with _lock:
        for tab_id, record in list(_sessions.items()):
            if now - record.last_seen > WALLBOARD_SESSION_TIMEOUT_SECONDS:
                popped = _pop_session_locked(tab_id)
                if popped:
                    expired.append(popped)

    for record in expired:
        _release_record_clients(record, "heartbeat expirado")
    return len(expired)


def wallboard_session_cleanup_loop() -> None:
    interval = max(5, WALLBOARD_SESSION_CLEANUP_INTERVAL_SECONDS)
    while not _cleanup_stop_event.wait(interval):
        try:
            cleanup_expired_wallboard_tabs()
        except Exception:
            logger.exception("Falha no ciclo de limpeza das sessões do Wallboard.")


def start_wallboard_session_cleanup_thread() -> None:
    global _cleanup_thread_started
    with _cleanup_thread_lock:
        if _cleanup_thread_started:
            return
        _cleanup_thread_started = True
        _cleanup_stop_event.clear()
        thread = threading.Thread(
            target=wallboard_session_cleanup_loop,
            name="wallboard-session-cleanup",
            daemon=True,
        )
        thread.start()
        logger.info(
            "Controle de abas do Wallboard iniciado: expiração=%ss, limpeza=%ss.",
            WALLBOARD_SESSION_TIMEOUT_SECONDS,
            WALLBOARD_SESSION_CLEANUP_INTERVAL_SECONDS,
        )


def stop_all_wallboard_sessions() -> int:
    _cleanup_stop_event.set()
    with _lock:
        records = list(_sessions.values())
        _sessions.clear()
        _client_index.clear()

    for record in records:
        _release_record_clients(record, "encerramento do servidor")
    return len(records)


def wallboard_session_snapshot() -> dict[str, Any]:
    now = time.monotonic()
    with _lock:
        records = list(_sessions.values())
        return {
            "active_tabs": len(records),
            "active_users": len({record.user_id for record in records}),
            "live_clients": sum(len(record.clients) for record in records),
            "tabs": [
                {
                    "tab_id": record.tab_id,
                    "user_id": record.user_id,
                    "username": record.username,
                    "mode": record.mode,
                    "visibility": record.visibility,
                    "paused": record.paused,
                    "pause_reason": record.pause_reason,
                    "paused_at_epoch": record.paused_at_epoch,
                    "live_pc_ids": sorted(record.live_pc_ids),
                    "age_seconds": max(0, int(now - record.opened_at)),
                    "last_seen_seconds": max(0, int(now - record.last_seen)),
                    "opened_at_epoch": record.opened_at_epoch,
                    "last_seen_epoch": record.last_seen_epoch,
                }
                for record in records
            ],
            "recently_closed": list(_recently_closed)[:20],
        }


atexit.register(stop_all_wallboard_sessions)