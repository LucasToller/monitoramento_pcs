from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from app_core.utils import search_terms

VALID_CLEANUP_MODES = {"anteriores", "periodo", "todos"}
VALID_CLEANUP_SOURCES = {"ping", "disponibilidade"}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _time_clauses(filters: Mapping[str, Any], mode: str) -> tuple[list[str], list[Any]]:
    if mode == "periodo":
        return ["p.criado_em >= ?", "p.criado_em <= ?"], [filters["inicio"], filters["fim"]]
    if mode == "anteriores":
        return ["p.criado_em < ?"], [filters["inicio"]]
    return [], []


def _ping_screen_clauses(filters: Mapping[str, Any]) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    searchable_sql = """
        NORMALIZE_SEARCH(
            COALESCE(c.nome, p.computador_nome, '') || ' ' ||
            COALESCE(c.host, '') || ' ' ||
            COALESCE(c.ip, '') || ' ' ||
            COALESCE(c.categoria, '') || ' ' ||
            COALESCE(c.setor, '') || ' ' ||
            COALESCE(c.celula, '') || ' ' ||
            COALESCE(p.endereco, '') || ' ' ||
            COALESCE(p.origem, '') || ' ' ||
            COALESCE(p.falha_tipo, '') || ' ' ||
            COALESCE(p.falha_detalhe, '')
        )
    """
    for term in search_terms(filters.get("q")):
        clauses.append(f"{searchable_sql} LIKE ?")
        params.append(f"%{term}%")

    if filters.get("categoria"):
        clauses.append("LOWER(COALESCE(c.categoria, '')) = LOWER(?)")
        params.append(filters["categoria"])
    if filters.get("setor"):
        clauses.append("LOWER(COALESCE(c.setor, '')) = LOWER(?)")
        params.append(filters["setor"])
    if int(filters.get("computador_id") or 0) > 0:
        clauses.append("p.computador_id = ?")
        params.append(int(filters["computador_id"]))
    if filters.get("origem"):
        clauses.append("LOWER(COALESCE(p.origem, '')) = LOWER(?)")
        params.append(filters["origem"])
    if filters.get("resultado") == "sucesso":
        clauses.append("p.pacotes_recebidos > 0")
    elif filters.get("resultado") == "perda":
        clauses.append("p.pacotes_recebidos <= 0")

    return clauses, params


def _availability_screen_clauses(filters: Mapping[str, Any]) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    searchable_sql = """
        NORMALIZE_SEARCH(
            COALESCE(c.nome, '') || ' ' ||
            COALESCE(c.host, '') || ' ' ||
            COALESCE(c.ip, '') || ' ' ||
            COALESCE(c.categoria, '') || ' ' ||
            COALESCE(c.setor, '') || ' ' ||
            COALESCE(c.celula, '') || ' ' ||
            COALESCE(c.criticidade, '') || ' ' ||
            COALESCE(c.sistema_operacional, '') || ' ' ||
            COALESCE(c.tipo_dispositivo, '') || ' ' ||
            COALESCE(c.responsavel, '')
        )
    """
    for term in search_terms(filters.get("q")):
        clauses.append(f"{searchable_sql} LIKE ?")
        params.append(f"%{term}%")

    if filters.get("categoria"):
        clauses.append("LOWER(COALESCE(c.categoria, '')) = LOWER(?)")
        params.append(filters["categoria"])
    if filters.get("setor"):
        clauses.append("LOWER(COALESCE(c.setor, '')) = LOWER(?)")
        params.append(filters["setor"])
    if filters.get("criticidade"):
        clauses.append("LOWER(COALESCE(c.criticidade, '')) = LOWER(?)")
        params.append(filters["criticidade"])
    if int(filters.get("computador_id") or 0) > 0:
        clauses.append("p.computador_id = ?")
        params.append(int(filters["computador_id"]))

    return clauses, params


def delete_ping_samples(
    conn: sqlite3.Connection,
    *,
    filters: Mapping[str, Any],
    source: str,
    mode: str,
) -> tuple[int, str]:
    safe_source = _text(source).lower()
    safe_mode = _text(mode).lower()
    if safe_source not in VALID_CLEANUP_SOURCES:
        raise ValueError("Origem de limpeza inválida.")
    if safe_mode not in VALID_CLEANUP_MODES:
        raise ValueError("Modo de limpeza inválido.")

    before = conn.total_changes
    if safe_mode == "todos":
        conn.execute("DELETE FROM ping_amostras")
        return conn.total_changes - before, "todo o histórico de amostras de ping"

    clauses, params = _time_clauses(filters, safe_mode)
    if safe_source == "ping":
        extra_clauses, extra_params = _ping_screen_clauses(filters)
        source_label = "Qualidade do Ping"
    else:
        extra_clauses, extra_params = _availability_screen_clauses(filters)
        source_label = "Disponibilidade"

    clauses.extend(extra_clauses)
    params.extend(extra_params)
    where_sql = " AND ".join(f"({clause})" for clause in clauses)

    conn.execute(
        f"""
        DELETE FROM ping_amostras
        WHERE id IN (
            SELECT p.id
            FROM ping_amostras p
            LEFT JOIN computadores c ON c.id = p.computador_id
            WHERE {where_sql}
        )
        """,
        params,
    )
    deleted = conn.total_changes - before

    if safe_mode == "periodo":
        scope = (
            f"período de {filters['inicio']} até {filters['fim']}, "
            f"respeitando os filtros da tela {source_label}"
        )
    else:
        scope = (
            f"dados anteriores a {filters['inicio']}, "
            f"respeitando os filtros da tela {source_label}"
        )
    return deleted, scope