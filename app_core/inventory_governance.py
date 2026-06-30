from __future__ import annotations

import secrets
import sqlite3
from typing import Any, Iterable

from werkzeug.security import generate_password_hash

from app_core.database import get_db
from app_core.events import log_event
from app_core.services.computer_data import (
    CATEGORIES,
    COMPUTER_FIELD_LIMITS,
    CRITICALITIES,
    clean_text,
)
from app_core.services.inventory_import import inventory_username, upsert_usuario_computador_link
from app_core.utils import now_str, search_terms


ADMIN_FIELD_META: dict[str, dict[str, Any]] = {
    "nome": {"label": "Nome de exibição", "column": "nome"},
    "responsavel": {"label": "Responsável", "column": "responsavel"},
    "categoria": {"label": "Categoria", "column": "categoria"},
    "setor": {"label": "Setor", "column": "setor"},
    "celula": {"label": "Célula/Local", "column": "celula"},
    "criticidade": {"label": "Criticidade", "column": "criticidade"},
    "ativo": {"label": "Ativo", "column": "ativo"},
    "observacao": {"label": "Observações", "column": "observacao"},
}

_CHANGE_STATUSES = {"pendente", "aprovada", "rejeitada", "substituida", "superada"}
_INVALID_VALUES = {"", "n/d", "nd", "não informado", "nao informado", "sem dados", "none", "null"}


def _meaningful(value: Any) -> str:
    text = clean_text(value)
    if text.casefold() in _INVALID_VALUES:
        return ""
    return text


def _bool_text(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    text = _meaningful(value).casefold()
    if text in {"1", "true", "sim", "yes", "on", "ativo", "ativa"}:
        return "1"
    if text in {"0", "false", "não", "nao", "no", "off", "inativo", "inativa"}:
        return "0"
    return ""


def _find_computer(conn: sqlite3.Connection, host: str, ip: str):
    host = _meaningful(host)
    ip = _meaningful(ip)
    if host:
        rows = conn.execute(
            "SELECT * FROM computadores WHERE UPPER(COALESCE(host, '')) = UPPER(?) ORDER BY id LIMIT 2",
            (host,),
        ).fetchall()
        if len(rows) == 1:
            return rows[0]
        if len(rows) > 1:
            return None
    if ip:
        rows = conn.execute(
            "SELECT * FROM computadores WHERE ip = ? ORDER BY id LIMIT 2",
            (ip,),
        ).fetchall()
        if len(rows) == 1:
            return rows[0]
    return None


def _source_value(field: str, row: dict[str, Any]) -> str:
    if field == "nome":
        return _meaningful(row.get("nome_exibicao")) or _meaningful(row.get("host"))
    if field == "responsavel":
        return _meaningful(row.get("responsavel_proposto")) or _meaningful(row.get("usuario_nome_completo")) or _meaningful(row.get("usuario_logado"))
    if field == "ativo":
        return _bool_text(row.get("ativo_proposto"))
    return _meaningful(row.get(field))


def _proposal_fields(row: dict[str, Any], settings: dict[str, Any]) -> list[tuple[str, str]]:
    fields: list[tuple[str, str]] = []
    if settings.get("update_nome"):
        fields.append(("nome", _source_value("nome", row)))
    if settings.get("update_responsavel"):
        fields.append(("responsavel", _source_value("responsavel", row)))

    # Estes campos não existem no coletor atual, mas passam a ser reconhecidos
    # automaticamente caso uma futura versão da planilha os forneça.
    for field in ("categoria", "setor", "celula", "criticidade", "ativo", "observacao"):
        proposed = _source_value(field, row)
        if proposed:
            fields.append((field, proposed))
    return fields


def _current_value(pc: sqlite3.Row, field: str) -> str:
    if field == "ativo":
        return "1" if bool(pc["ativo"]) else "0"
    return clean_text(pc[field]) if field in pc.keys() else ""


def _upsert_proposal(
    conn: sqlite3.Connection,
    *,
    execution_id: int | None,
    computer: sqlite3.Row,
    field: str,
    proposed: str,
    row: dict[str, Any],
    apply_user_link: bool,
) -> str:
    meta = ADMIN_FIELD_META[field]
    current = _current_value(computer, field)
    now = now_str()
    existing = conn.execute(
        """
        SELECT *
        FROM inventario_alteracoes_pendentes
        WHERE computador_id = ? AND campo = ? AND status = 'pendente'
        ORDER BY id DESC
        LIMIT 1
        """,
        (computer["id"], field),
    ).fetchone()
    latest = conn.execute(
        """
        SELECT *
        FROM inventario_alteracoes_pendentes
        WHERE computador_id = ? AND campo = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (computer["id"], field),
    ).fetchone()

    if current == proposed:
        if existing:
            conn.execute(
                """
                UPDATE inventario_alteracoes_pendentes
                   SET status = 'superada', decidido_em = ?, atualizado_em = ?,
                       decisao_observacao = 'O cadastro já possui o valor proposto.'
                 WHERE id = ?
                """,
                (now, now, existing["id"]),
            )
            return "superada"
        return "ignorada"

    # Uma decisão rejeitada permanece válida enquanto tanto o cadastro atual
    # quanto o valor coletado continuarem iguais. Isso evita recriar a mesma
    # proposta em todas as coletas agendadas.
    if (
        not existing
        and latest
        and latest["status"] == "rejeitada"
        and clean_text(latest["valor_atual"]) == current
        and clean_text(latest["valor_proposto"]) == proposed
    ):
        conn.execute(
            """
            UPDATE inventario_alteracoes_pendentes
               SET execucao_id = ?, coletado_em = ?, atualizado_em = ?
             WHERE id = ?
            """,
            (execution_id, now, now, latest["id"]),
        )
        return "ignorada"

    user_logged = _meaningful(row.get("usuario_logado"))
    user_full = _meaningful(row.get("usuario_nome_completo"))
    if existing and clean_text(existing["valor_proposto"]) == proposed:
        conn.execute(
            """
            UPDATE inventario_alteracoes_pendentes
               SET execucao_id = ?, valor_atual = ?, coletado_em = ?, atualizado_em = ?,
                   usuario_logado = ?, usuario_nome_completo = ?, aplicar_vinculo_usuario = ?
             WHERE id = ?
            """,
            (
                execution_id,
                current,
                now,
                now,
                user_logged,
                user_full,
                1 if apply_user_link and field == "responsavel" else 0,
                existing["id"],
            ),
        )
        return "atualizada"

    if existing:
        conn.execute(
            """
            UPDATE inventario_alteracoes_pendentes
               SET status = 'substituida', decidido_em = ?, atualizado_em = ?,
                   decisao_observacao = 'Uma coleta mais recente apresentou outro valor.'
             WHERE id = ?
            """,
            (now, now, existing["id"]),
        )

    conn.execute(
        """
        INSERT INTO inventario_alteracoes_pendentes (
            execucao_id, computador_id, computador_nome, campo, campo_label,
            valor_atual, valor_proposto, origem, coletado_em, status,
            usuario_logado, usuario_nome_completo, aplicar_vinculo_usuario,
            criado_em, atualizado_em
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Inventário TI', ?, 'pendente', ?, ?, ?, ?, ?)
        """,
        (
            execution_id,
            computer["id"],
            computer["nome"],
            field,
            meta["label"],
            current,
            proposed,
            now,
            user_logged,
            user_full,
            1 if apply_user_link and field == "responsavel" else 0,
            now,
            now,
        ),
    )
    return "criada"


def sync_administrative_proposals(
    execution_id: int | None,
    rows: list[dict[str, Any]],
    settings: dict[str, Any],
) -> dict[str, int]:
    result = {"criadas": 0, "atualizadas": 0, "superadas": 0, "ignoradas": 0}
    with get_db() as conn:
        for row in rows:
            computer = _find_computer(conn, row.get("host", ""), row.get("ip", ""))
            if not computer:
                result["ignoradas"] += 1
                continue
            for field, proposed in _proposal_fields(row, settings):
                if not proposed or field not in ADMIN_FIELD_META:
                    continue
                status = _upsert_proposal(
                    conn,
                    execution_id=execution_id,
                    computer=computer,
                    field=field,
                    proposed=proposed,
                    row=row,
                    apply_user_link=bool(settings.get("import_users")),
                )
                key = {
                    "criada": "criadas",
                    "atualizada": "atualizadas",
                    "superada": "superadas",
                    "ignorada": "ignoradas",
                }[status]
                result[key] += 1
        conn.commit()
    return result


def inventory_change_summary() -> dict[str, int]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS total FROM inventario_alteracoes_pendentes GROUP BY status"
        ).fetchall()
    summary = {status: 0 for status in _CHANGE_STATUSES}
    for row in rows:
        summary[str(row["status"])] = int(row["total"] or 0)
    summary["total"] = sum(summary.values())
    return summary


def list_inventory_changes(
    *,
    status: str = "pendente",
    field: str = "",
    search: str = "",
    limit: int = 500,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    normalized_status = str(status or "pendente").strip().lower()
    if normalized_status != "todos":
        if normalized_status not in _CHANGE_STATUSES:
            normalized_status = "pendente"
        clauses.append("a.status = ?")
        params.append(normalized_status)

    field = str(field or "").strip()
    if field in ADMIN_FIELD_META:
        clauses.append("a.campo = ?")
        params.append(field)

    for term in search_terms(search):
        clauses.append(
            """
            NORMALIZE_SEARCH(
                COALESCE(a.computador_nome, '') || ' ' || COALESCE(c.host, '') || ' ' ||
                COALESCE(c.ip, '') || ' ' || COALESCE(a.campo_label, '') || ' ' ||
                COALESCE(a.valor_atual, '') || ' ' || COALESCE(a.valor_proposto, '')
            ) LIKE ?
            """
        )
        params.append(f"%{term}%")

    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT a.*, c.host, c.ip, c.nome AS computador_nome_atual,
                   CASE a.campo
                       WHEN 'nome' THEN COALESCE(c.nome, '')
                       WHEN 'responsavel' THEN COALESCE(c.responsavel, '')
                       WHEN 'categoria' THEN COALESCE(c.categoria, '')
                       WHEN 'setor' THEN COALESCE(c.setor, '')
                       WHEN 'celula' THEN COALESCE(c.celula, '')
                       WHEN 'criticidade' THEN COALESCE(c.criticidade, '')
                       WHEN 'ativo' THEN CAST(COALESCE(c.ativo, 0) AS TEXT)
                       WHEN 'observacao' THEN COALESCE(c.observacao, '')
                       ELSE ''
                   END AS valor_atual_cadastro,
                   u.username AS decidido_por_username
            FROM inventario_alteracoes_pendentes a
            JOIN computadores c ON c.id = a.computador_id
            LEFT JOIN usuarios u ON u.id = a.decidido_por
            {where}
            ORDER BY CASE WHEN a.status = 'pendente' THEN 0 ELSE 1 END,
                     a.coletado_em DESC, a.id DESC
            LIMIT ?
            """,
            (*params, max(1, min(int(limit), 2000))),
        ).fetchall()
    output: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["cadastro_alterado"] = clean_text(item.get("valor_atual_cadastro")) != clean_text(item.get("valor_atual"))
        output.append(item)
    return output


def _validate_proposed(field: str, value: str) -> Any:
    value = clean_text(value)
    if field == "ativo":
        normalized = _bool_text(value)
        if normalized not in {"0", "1"}:
            raise ValueError("Valor de ativo inválido.")
        return int(normalized)
    if field == "categoria" and value not in CATEGORIES:
        raise ValueError("Categoria proposta inválida.")
    if field == "criticidade" and value not in CRITICALITIES:
        raise ValueError("Criticidade proposta inválida.")
    if field in {"nome", "setor"} and not value:
        raise ValueError(f"{ADMIN_FIELD_META[field]['label']} não pode ficar vazio.")
    limit = COMPUTER_FIELD_LIMITS.get(field)
    if limit and len(value) > limit:
        raise ValueError(f"{ADMIN_FIELD_META[field]['label']} ultrapassa {limit} caracteres.")
    return value


def _apply_user_link(conn: sqlite3.Connection, change: sqlite3.Row, computer: sqlite3.Row) -> str:
    if not bool(change["aplicar_vinculo_usuario"]):
        return ""
    username = inventory_username(change["usuario_logado"], change["usuario_nome_completo"])
    if not username:
        return ""
    display_name = _meaningful(change["usuario_nome_completo"]) or username
    user = conn.execute("SELECT * FROM usuarios WHERE username = ?", (username,)).fetchone()
    if not user:
        now = now_str()
        conn.execute(
            """
            INSERT INTO usuarios
            (username, password_hash, nome, perfil, ativo, criado_em, atualizado_em,
             tipo_usuario, origem, computador_host)
            VALUES (?, ?, ?, 'usuario_computador', 1, ?, ?, 'computador', 'Inventário TI', ?)
            """,
            (
                username,
                generate_password_hash(secrets.token_urlsafe(32)),
                display_name,
                now,
                now,
                computer["host"] or computer["ip"] or computer["nome"],
            ),
        )
        user_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        user_action = "usuário criado"
    else:
        user_id = int(user["id"])
        if (user["tipo_usuario"] if "tipo_usuario" in user.keys() else "sistema") == "computador":
            conn.execute(
                """
                UPDATE usuarios
                   SET nome = ?, atualizado_em = ?, origem = 'Inventário TI', computador_host = ?
                 WHERE id = ?
                """,
                (
                    display_name,
                    now_str(),
                    computer["host"] or computer["ip"] or computer["nome"],
                    user_id,
                ),
            )
            user_action = "usuário atualizado"
        else:
            user_action = "usuário do sistema preservado"

    link_action = upsert_usuario_computador_link(
        conn,
        user_id,
        int(computer["id"]),
        computer["host"] or computer["ip"] or computer["nome"],
        computer["nome"],
    )
    return f"{user_action}; vínculo {link_action}"


def decide_inventory_changes(
    change_ids: Iterable[int | str],
    *,
    decision: str,
    user_id: int | None,
    username: str | None,
) -> dict[str, int]:
    normalized_ids = sorted({int(value) for value in change_ids if str(value).isdigit() and int(value) > 0})
    decision = str(decision or "").strip().lower()
    if decision not in {"aprovar", "rejeitar"}:
        raise ValueError("Decisão inválida.")
    if not normalized_ids:
        raise ValueError("Selecione pelo menos uma alteração.")

    result = {"aprovadas": 0, "rejeitadas": 0, "ignoradas": 0, "falhas": 0}
    placeholders = ",".join("?" for _ in normalized_ids)
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT a.*, c.*,
                   a.id AS alteracao_id,
                   a.computador_nome AS alteracao_computador_nome,
                   a.status AS alteracao_status
            FROM inventario_alteracoes_pendentes a
            JOIN computadores c ON c.id = a.computador_id
            WHERE a.id IN ({placeholders})
            ORDER BY a.id
            """,
            normalized_ids,
        ).fetchall()
        for row in rows:
            change_id = int(row["alteracao_id"])
            if row["alteracao_status"] != "pendente":
                result["ignoradas"] += 1
                continue
            now = now_str()
            if decision == "rejeitar":
                conn.execute(
                    """
                    UPDATE inventario_alteracoes_pendentes
                       SET status = 'rejeitada', decidido_em = ?, decidido_por = ?, atualizado_em = ?,
                           decisao_observacao = 'Alteração rejeitada pelo administrador.'
                     WHERE id = ? AND status = 'pendente'
                    """,
                    (now, user_id, now, change_id),
                )
                log_event(
                    conn,
                    int(row["computador_id"]),
                    row["nome"],
                    "inventario_aprovacao",
                    (
                        f"Alteração do Inventário TI rejeitada: {row['campo_label']} "
                        f"de '{row['valor_atual'] or ''}' para '{row['valor_proposto'] or ''}'."
                    ),
                    usuario_id=user_id,
                    usuario_username=username,
                )
                result["rejeitadas"] += 1
                continue

            field = str(row["campo"])
            if field not in ADMIN_FIELD_META:
                result["falhas"] += 1
                continue
            try:
                proposed = _validate_proposed(field, row["valor_proposto"])
                actual_old = _current_value(row, field)
                expected_old = clean_text(row["valor_atual"])
                proposed_text = "1" if field == "ativo" and int(proposed) == 1 else (
                    "0" if field == "ativo" else clean_text(proposed)
                )
                if actual_old != expected_old:
                    observation = (
                        "Alteração superada: o cadastro foi modificado após a coleta. "
                        f"Valor atual no momento da decisão: '{actual_old}'."
                    )
                    if actual_old == proposed_text:
                        observation = "Alteração superada: o cadastro já possui o valor proposto."
                    conn.execute(
                        """
                        UPDATE inventario_alteracoes_pendentes
                           SET status = 'superada', decidido_em = ?, decidido_por = ?, atualizado_em = ?,
                               decisao_observacao = ?
                         WHERE id = ? AND status = 'pendente'
                        """,
                        (now, user_id, now, observation, change_id),
                    )
                    log_event(
                        conn,
                        int(row["computador_id"]),
                        row["nome"],
                        "inventario_aprovacao",
                        f"Proposta do Inventário TI não aplicada porque o campo {row['campo_label']} mudou após a coleta.",
                        usuario_id=user_id,
                        usuario_username=username,
                    )
                    result["ignoradas"] += 1
                    continue
                conn.execute(
                    f"UPDATE computadores SET {ADMIN_FIELD_META[field]['column']} = ?, atualizado_em = ? WHERE id = ?",
                    (proposed, now, row["computador_id"]),
                )
                link_message = ""
                if field == "responsavel":
                    refreshed = conn.execute("SELECT * FROM computadores WHERE id = ?", (row["computador_id"],)).fetchone()
                    link_message = _apply_user_link(conn, row, refreshed)
                conn.execute(
                    """
                    UPDATE inventario_alteracoes_pendentes
                       SET status = 'aprovada', decidido_em = ?, decidido_por = ?, atualizado_em = ?,
                           valor_atual = ?, decisao_observacao = ?
                     WHERE id = ? AND status = 'pendente'
                    """,
                    (
                        now,
                        user_id,
                        now,
                        actual_old,
                        "Alteração aplicada pelo administrador." + (f" {link_message}." if link_message else ""),
                        change_id,
                    ),
                )
                log_event(
                    conn,
                    int(row["computador_id"]),
                    row["nome"],
                    "inventario_aprovacao",
                    (
                        f"Alteração do Inventário TI aprovada: {row['campo_label']} "
                        f"de '{actual_old}' para '{row['valor_proposto'] or ''}'."
                        + (f" {link_message}." if link_message else "")
                    ),
                    usuario_id=user_id,
                    usuario_username=username,
                )
                result["aprovadas"] += 1
            except (TypeError, ValueError, sqlite3.Error):
                result["falhas"] += 1
        conn.commit()
    return result
