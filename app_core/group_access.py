from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable


DEFAULT_GROUP_FILTERS = {
    "categoria": "",
    "setores": [],
    "setor": "",
    "status": "",
    "modo": "compacto",
    "ordem": "problemas",
}

VALID_GROUP_MODES = {"compacto", "vnc", "ambos"}


def sector_key(value: Any) -> str:
    return str(value or "").strip().casefold()


def category_key(value: Any) -> str:
    return str(value or "").strip().casefold()


def _consensus_value(groups: list[sqlite3.Row], field: str, fallback: str = "") -> str:
    if not groups:
        return fallback
    values = {str(group[field] or "").strip() for group in groups}
    if len(values) == 1:
        return values.pop()
    return fallback


def _group_default_sectors(group: sqlite3.Row | dict) -> list[str]:
    keys = group.keys() if hasattr(group, "keys") else group
    raw = group["filtro_setores"] if "filtro_setores" in keys else ""
    sectors = []
    if str(raw or "").strip():
        try:
            parsed = json.loads(str(raw))
            if isinstance(parsed, list):
                sectors = [str(item or "").strip() for item in parsed if str(item or "").strip()]
        except (TypeError, ValueError, json.JSONDecodeError):
            sectors = []

    legacy = str(group["filtro_setor"] or "").strip() if "filtro_setor" in keys else ""
    if not sectors and legacy:
        sectors = [legacy]

    result = []
    seen = set()
    for sector in sectors:
        key = sector_key(sector)
        if key and key not in seen:
            seen.add(key)
            result.append(sector)
    return sorted(result, key=str.casefold)


def _consensus_sectors(groups: list[sqlite3.Row]) -> list[str]:
    if not groups:
        return []
    decoded = [_group_default_sectors(group) for group in groups]
    signatures = {
        tuple(sorted((sector_key(value) for value in values if sector_key(value))))
        for values in decoded
    }
    if len(signatures) != 1:
        return []
    return decoded[0]


def _group_modes(group: sqlite3.Row | dict) -> set[str]:
    keys = group.keys() if hasattr(group, "keys") else group
    raw = str(group["modos_permitidos"] or "").strip().lower() if "modos_permitidos" in keys else ""
    if raw not in VALID_GROUP_MODES:
        raw = "ambos" if bool(group["permitir_vnc"]) else "compacto"
    if raw == "ambos":
        return {"compacto", "vnc"}
    return {raw}


def group_mode_label(value: Any) -> str:
    value = str(value or "").strip().lower()
    if value == "vnc":
        return "Somente ao vivo"
    if value == "ambos":
        return "Compacto e ao vivo"
    return "Somente compacto"


def get_user_group_scope(conn: sqlite3.Connection, user_id: int) -> dict:
    groups = conn.execute(
        """
        SELECT g.*
        FROM grupos g
        INNER JOIN usuario_grupos ug ON ug.grupo_id = g.id
        WHERE ug.usuario_id = ?
          AND g.ativo = 1
        ORDER BY LOWER(g.nome), g.id
        """,
        (user_id,),
    ).fetchall()

    if not groups:
        return {
            "groups": [],
            "group_names": [],
            "rules": [],
            "allowed_sectors": [],
            "allowed_sector_keys": set(),
            "allowed_categories": [],
            "allowed_category_keys": set(),
            "allowed_modes": set(),
            "can_use_compact": False,
            "can_use_vnc": False,
            "defaults": dict(DEFAULT_GROUP_FILTERS),
            "has_active_group": False,
        }

    group_ids = [int(group["id"]) for group in groups]
    placeholders = ",".join("?" for _ in group_ids)

    sector_rows = conn.execute(
        f"""
        SELECT grupo_id, setor
        FROM grupo_setores
        WHERE grupo_id IN ({placeholders})
        ORDER BY LOWER(setor)
        """,
        group_ids,
    ).fetchall()
    category_rows = conn.execute(
        f"""
        SELECT grupo_id, categoria
        FROM grupo_categorias
        WHERE grupo_id IN ({placeholders})
        ORDER BY LOWER(categoria)
        """,
        group_ids,
    ).fetchall()

    sectors_by_group: dict[int, dict[str, str]] = {group_id: {} for group_id in group_ids}
    categories_by_group: dict[int, dict[str, str]] = {group_id: {} for group_id in group_ids}
    for row in sector_rows:
        value = str(row["setor"] or "").strip()
        key = sector_key(value)
        if key:
            sectors_by_group[int(row["grupo_id"])].setdefault(key, value)
    for row in category_rows:
        value = str(row["categoria"] or "").strip()
        key = category_key(value)
        if key:
            categories_by_group[int(row["grupo_id"])].setdefault(key, value)

    rules = []
    allowed_sectors_by_key: dict[str, str] = {}
    allowed_categories_by_key: dict[str, str] = {}
    allowed_modes: set[str] = set()
    unrestricted_categories = False

    for group in groups:
        group_id = int(group["id"])
        group_sectors = sectors_by_group[group_id]
        group_categories = categories_by_group[group_id]
        modes = _group_modes(group)
        allowed_modes.update(modes)
        allowed_sectors_by_key.update(group_sectors)
        if group_categories:
            allowed_categories_by_key.update(group_categories)
        else:
            # Compatibilidade com grupos criados antes da permissão por categoria.
            unrestricted_categories = True

        rules.append(
            {
                "id": group_id,
                "name": group["nome"],
                "sector_keys": set(group_sectors),
                "category_keys": set(group_categories) if group_categories else None,
                "modes": modes,
            }
        )

    default_sectors = _consensus_sectors(groups)
    defaults = {
        "categoria": _consensus_value(groups, "filtro_categoria", ""),
        "setores": default_sectors,
        "setor": default_sectors[0] if len(default_sectors) == 1 else "",
        "status": _consensus_value(groups, "filtro_status", ""),
        "modo": _consensus_value(groups, "filtro_modo", "compacto") or "compacto",
        "ordem": _consensus_value(groups, "filtro_ordem", "problemas") or "problemas",
    }

    defaults["setores"] = [
        sector for sector in defaults["setores"]
        if sector_key(sector) in allowed_sectors_by_key
    ]
    defaults["setor"] = defaults["setores"][0] if len(defaults["setores"]) == 1 else ""
    if defaults["modo"] not in allowed_modes:
        defaults["modo"] = "compacto" if "compacto" in allowed_modes else "vnc" if "vnc" in allowed_modes else "compacto"
    if not unrestricted_categories and category_key(defaults["categoria"]) not in allowed_categories_by_key:
        defaults["categoria"] = ""

    return {
        "groups": groups,
        "group_names": [group["nome"] for group in groups],
        "rules": rules,
        "allowed_sectors": sorted(allowed_sectors_by_key.values(), key=str.casefold),
        "allowed_sector_keys": set(allowed_sectors_by_key),
        "allowed_categories": [] if unrestricted_categories else sorted(allowed_categories_by_key.values(), key=str.casefold),
        "allowed_category_keys": None if unrestricted_categories else set(allowed_categories_by_key),
        "allowed_modes": allowed_modes,
        "can_use_compact": "compacto" in allowed_modes,
        "can_use_vnc": "vnc" in allowed_modes,
        "defaults": defaults,
        "has_active_group": True,
    }


def scope_allows_computer(scope: dict, row, *, mode: str | None = None) -> bool:
    pc_sector = sector_key(row["setor"])
    pc_category = category_key(row["categoria"] if "categoria" in row.keys() else "")
    for rule in scope.get("rules", []):
        if mode and mode not in rule["modes"]:
            continue
        if pc_sector not in rule["sector_keys"]:
            continue
        category_keys = rule["category_keys"]
        if category_keys is not None and pc_category not in category_keys:
            continue
        return True
    return False


def resolve_scope_mode(scope: dict, requested_mode: Any = None) -> str:
    allowed_modes = scope.get("allowed_modes", set())
    requested = str(requested_mode or "").strip().lower()
    if requested in allowed_modes:
        return requested

    default_mode = str(scope.get("defaults", {}).get("modo") or "").strip().lower()
    if default_mode in allowed_modes:
        return default_mode
    if "compacto" in allowed_modes:
        return "compacto"
    if "vnc" in allowed_modes:
        return "vnc"
    return "compacto"


def filter_rows_by_group_scope(rows: Iterable, scope: dict, *, mode: str | None = None) -> list:
    return [row for row in rows if scope_allows_computer(scope, row, mode=mode)]


def filter_rows_by_sector_scope(rows: Iterable, allowed_sector_keys: set[str]) -> list:
    return [row for row in rows if sector_key(row["setor"]) in allowed_sector_keys]


def user_can_access_computer(
    conn: sqlite3.Connection,
    user_id: int,
    pc_id: int,
    *,
    require_vnc: bool = False,
) -> bool:
    row = conn.execute(
        """
        SELECT c.setor, c.categoria
        FROM computadores c
        WHERE c.id = ?
          AND c.ativo = 1
        """,
        (pc_id,),
    ).fetchone()
    if not row:
        return False

    scope = get_user_group_scope(conn, user_id)
    return scope_allows_computer(scope, row, mode="vnc" if require_vnc else None)