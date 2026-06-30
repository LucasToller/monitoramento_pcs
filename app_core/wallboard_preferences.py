from __future__ import annotations

import json
import sqlite3
from typing import Any, Mapping

from app_core.utils import now_str


VALID_WALLBOARD_STATUSES = {"", "critical", "warning", "ok"}
VALID_WALLBOARD_MODES = {"compacto", "vnc"}
VALID_WALLBOARD_ORDERS = {
    "problemas",
    "criticos",
    "az",
    "za",
    "setor",
    "sistema",
    "check_recente",
    "check_antigo",
}

DEFAULT_WALLBOARD_PREFERENCES = {
    "categoria": "",
    "setores": [],
    "setor": "",
    "status": "",
    "modo": "compacto",
    "ordem": "problemas",
}


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _canonical_value(value: Any, available_values) -> str:
    requested = _clean(value)
    if not requested:
        return ""
    canonical = {
        _clean(item).casefold(): _clean(item)
        for item in available_values or []
        if _clean(item)
    }
    return canonical.get(requested.casefold(), "")


def _raw_list(values: Mapping[str, Any], key: str) -> list[Any]:
    getlist = getattr(values, "getlist", None)
    if callable(getlist):
        raw_values = list(getlist(key))
    else:
        value = values.get(key)
        if value is None:
            raw_values = []
        elif isinstance(value, (list, tuple, set)):
            raw_values = list(value)
        else:
            raw_values = [value]
    return [item for item in raw_values if _clean(item)]


def _canonical_values(raw_values, available_values) -> list[str]:
    available = {
        _clean(item).casefold(): _clean(item)
        for item in available_values or []
        if _clean(item)
    }
    requested_keys = []
    seen = set()
    for item in raw_values or []:
        key = _clean(item).casefold()
        if key and key not in seen:
            seen.add(key)
            requested_keys.append(key)
    return [available[key] for key in requested_keys if key in available]


def _decode_sectors(raw_value: Any, legacy_sector: Any = "") -> list[str]:
    sectors = []
    text = _clean(raw_value)
    if text:
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            parsed = []
        if isinstance(parsed, list):
            sectors = [_clean(item) for item in parsed if _clean(item)]

    if not sectors and _clean(legacy_sector):
        sectors = [_clean(legacy_sector)]

    result = []
    seen = set()
    for sector in sectors:
        key = sector.casefold()
        if key not in seen:
            seen.add(key)
            result.append(sector)
    return result


def get_wallboard_preferences(conn: sqlite3.Connection, user_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT categoria, setor, setores, status, modo, ordem, criado_em, atualizado_em
        FROM wallboard_preferencias
        WHERE usuario_id = ?
        """,
        (user_id,),
    ).fetchone()
    if not row:
        return None

    result = dict(row)
    result["setores"] = _decode_sectors(result.get("setores"), result.get("setor"))
    result["setor"] = result["setores"][0] if len(result["setores"]) == 1 else ""
    return result


def sanitize_wallboard_preferences(
    values: Mapping[str, Any] | None,
    *,
    available_categories,
    available_sectors,
    allowed_modes,
    fallback_mode: str = "compacto",
    fallback_order: str = "problemas",
) -> dict[str, Any]:
    values = values or {}
    modes = {
        _clean(mode).lower()
        for mode in (allowed_modes or [])
        if _clean(mode).lower() in VALID_WALLBOARD_MODES
    }

    mode = _clean(values.get("modo")).lower()
    if mode not in modes:
        fallback = _clean(fallback_mode).lower()
        if fallback in modes:
            mode = fallback
        elif "compacto" in modes:
            mode = "compacto"
        elif "vnc" in modes:
            mode = "vnc"
        else:
            mode = "compacto"

    status = _clean(values.get("status")).lower()
    if status not in VALID_WALLBOARD_STATUSES:
        status = ""

    order = _clean(values.get("ordem")).lower()
    if order not in VALID_WALLBOARD_ORDERS:
        order = fallback_order if fallback_order in VALID_WALLBOARD_ORDERS else "problemas"

    requested_sectors = _raw_list(values, "setor")
    if not requested_sectors:
        requested_sectors = _raw_list(values, "setores")
    sectors = _canonical_values(requested_sectors, available_sectors)

    return {
        "categoria": _canonical_value(values.get("categoria"), available_categories),
        "setores": sectors,
        "setor": sectors[0] if len(sectors) == 1 else "",
        "status": status,
        "modo": mode,
        "ordem": order,
    }


def save_wallboard_preferences(conn: sqlite3.Connection, user_id: int, preferences: Mapping[str, Any]) -> None:
    timestamp = now_str()
    sectors = _canonical_values(
        _raw_list(preferences, "setores") or _raw_list(preferences, "setor"),
        _raw_list(preferences, "setores") or _raw_list(preferences, "setor"),
    )
    legacy_sector = sectors[0] if len(sectors) == 1 else ""
    conn.execute(
        """
        INSERT INTO wallboard_preferencias
        (usuario_id, categoria, setor, setores, status, modo, ordem, criado_em, atualizado_em)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(usuario_id) DO UPDATE SET
            categoria = excluded.categoria,
            setor = excluded.setor,
            setores = excluded.setores,
            status = excluded.status,
            modo = excluded.modo,
            ordem = excluded.ordem,
            atualizado_em = excluded.atualizado_em
        """,
        (
            user_id,
            _clean(preferences.get("categoria")),
            legacy_sector,
            json.dumps(sectors, ensure_ascii=False),
            _clean(preferences.get("status")),
            _clean(preferences.get("modo")) or "compacto",
            _clean(preferences.get("ordem")) or "problemas",
            timestamp,
            timestamp,
        ),
    )


def delete_wallboard_preferences(conn: sqlite3.Connection, user_id: int) -> int:
    result = conn.execute(
        "DELETE FROM wallboard_preferencias WHERE usuario_id = ?",
        (user_id,),
    )
    return int(result.rowcount or 0)


def preference_query_args(preferences: Mapping[str, Any], *, rotation_enabled: bool = False) -> dict[str, Any]:
    sectors = _raw_list(preferences, "setores") or _raw_list(preferences, "setor")
    result = {
        "categoria": _clean(preferences.get("categoria")),
        "setor": [_clean(value) for value in sectors if _clean(value)],
        "status": _clean(preferences.get("status")),
        "modo": _clean(preferences.get("modo")) or "compacto",
        "ordem": _clean(preferences.get("ordem")) or "problemas",
    }
    if rotation_enabled:
        result["rotacao"] = "1"
    return result