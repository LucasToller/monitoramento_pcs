from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable

from app_core.config import ALERT_ENGINE_INTERVAL_SECONDS
from app_core.database import get_db
from app_core.email_alerts import (
    decode_email_list,
    deliver_pending_email_notifications,
    get_email_channel_config,
)
from app_core.events import log_event, log_file
from app_core.operational_settings import get_operational_values
from app_core.teams_alerts import (
    deliver_pending_teams_notifications,
    get_teams_channel_config,
)
from app_core.utils import now_str

PROBLEM_TYPES: dict[str, dict[str, Any]] = {
    "computador_critico_offline": {
        "label": "Computador crítico offline",
        "short_label": "Offline",
        "description": "Abre incidente quando as últimas amostras consecutivas não recebem resposta.",
        "unit": "falhas",
        "uses_threshold": False,
        "default_threshold": None,
    },
    "perda_pacotes_elevada": {
        "label": "Perda de pacotes elevada",
        "short_label": "Perda de pacotes",
        "description": "Avalia o percentual de perdas dentro da janela de observação.",
        "unit": "%",
        "uses_threshold": True,
        "default_threshold": 30.0,
    },
    "latencia_elevada": {
        "label": "Latência elevada",
        "short_label": "Latência",
        "description": "Abre incidente após respostas consecutivas acima do limite configurado.",
        "unit": "ms",
        "uses_threshold": True,
        "default_threshold": 150.0,
    },
}

WEEKDAYS: tuple[tuple[int, str], ...] = (
    (0, "Segunda"),
    (1, "Terça"),
    (2, "Quarta"),
    (3, "Quinta"),
    (4, "Sexta"),
    (5, "Sábado"),
    (6, "Domingo"),
)

OPEN_STATES = ("observando", "ativo")
_last_purge_monotonic = 0.0


@dataclass(frozen=True)
class AlertEvaluation:
    condition: bool | None
    abnormal: bool
    failure_count: int
    started_at: datetime | None
    current_value: float | None
    threshold_value: float | None
    summary: str
    details: dict[str, Any]


def _parse_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _json_list(value: Any, *, integers: bool = False) -> list[Any]:
    if isinstance(value, (list, tuple, set)):
        parsed = list(value)
    else:
        try:
            parsed = json.loads(str(value or "[]"))
        except (TypeError, ValueError, json.JSONDecodeError):
            parsed = []
    if not isinstance(parsed, list):
        return []
    if integers:
        result: list[int] = []
        for item in parsed:
            try:
                number = int(item)
            except (TypeError, ValueError):
                continue
            if 0 <= number <= 6 and number not in result:
                result.append(number)
        return result
    result_text: list[str] = []
    seen: set[str] = set()
    for item in parsed:
        text = str(item or "").strip()
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        result_text.append(text)
    return result_text


def encode_text_list(values: Iterable[Any]) -> str:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        result.append(text)
    return json.dumps(result, ensure_ascii=False)


def encode_weekdays(values: Iterable[Any]) -> str:
    result: list[int] = []
    for value in values:
        try:
            day = int(value)
        except (TypeError, ValueError):
            continue
        if 0 <= day <= 6 and day not in result:
            result.append(day)
    return json.dumps(sorted(result))


def rule_to_dict(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    data = dict(row)
    data["criticidades_lista"] = _json_list(data.get("criticidades"))
    data["categorias_lista"] = _json_list(data.get("categorias"))
    data["setores_lista"] = _json_list(data.get("setores"))
    data["dias_semana_lista"] = _json_list(data.get("dias_semana"), integers=True)
    problem = PROBLEM_TYPES.get(data.get("tipo_problema"), {})
    data["tipo_label"] = problem.get("label", data.get("tipo_problema") or "Desconhecido")
    data["tipo_descricao"] = problem.get("description", "")
    data["tipo_unidade"] = problem.get("unit", "")
    data["usa_limite"] = bool(problem.get("uses_threshold"))
    return data


def _matches_rule(rule: dict[str, Any], computer: sqlite3.Row | dict[str, Any]) -> bool:
    data = dict(computer)
    filters = (
        (rule.get("criticidades_lista", []), str(data.get("criticidade") or "Normal")),
        (rule.get("categorias_lista", []), str(data.get("categoria") or "Produção")),
        (rule.get("setores_lista", []), str(data.get("setor") or "")),
    )
    for allowed, current in filters:
        if allowed and current.casefold() not in {str(item).casefold() for item in allowed}:
            return False
    return True


def _sample_is_failure(sample: sqlite3.Row | dict[str, Any]) -> bool:
    return int(dict(sample).get("pacotes_recebidos") or 0) <= 0


def _evaluate_rule(
    rule: dict[str, Any],
    computer: sqlite3.Row | dict[str, Any],
    samples: list[sqlite3.Row],
    now: datetime,
    stale_seconds: int,
) -> AlertEvaluation:
    computer_data = dict(computer)
    computer_name = str(computer_data.get("nome") or "Computador")
    if not samples:
        return AlertEvaluation(
            condition=None,
            abnormal=False,
            failure_count=0,
            started_at=None,
            current_value=None,
            threshold_value=rule.get("limite_valor"),
            summary=f"{computer_name}: sem amostras recentes para avaliar.",
            details={"reason": "sem_amostras"},
        )

    latest_at = _parse_datetime(samples[-1]["criado_em"])
    if latest_at is None or (now - latest_at).total_seconds() > stale_seconds:
        age = int((now - latest_at).total_seconds()) if latest_at else None
        return AlertEvaluation(
            condition=None,
            abnormal=False,
            failure_count=0,
            started_at=None,
            current_value=None,
            threshold_value=rule.get("limite_valor"),
            summary=f"{computer_name}: coleta desatualizada; estado preservado.",
            details={"reason": "amostra_desatualizada", "age_seconds": age},
        )

    # Usa somente o trecho contínuo mais recente. Uma lacuna maior que o limite
    # de validade indica interrupção da coleta e não pode unir falhas antigas às
    # amostras atuais para confirmar um alerta.
    contiguous_start = len(samples) - 1
    for index in range(len(samples) - 1, 0, -1):
        current_at = _parse_datetime(samples[index]["criado_em"])
        previous_at = _parse_datetime(samples[index - 1]["criado_em"])
        if current_at is None or previous_at is None:
            break
        if (current_at - previous_at).total_seconds() > stale_seconds:
            break
        contiguous_start = index - 1
    samples = samples[contiguous_start:]

    minimum_failures = max(1, int(rule.get("minimo_falhas") or 1))
    minimum_duration = max(0, int(rule.get("duracao_minima_segundos") or 0))
    problem_type = rule.get("tipo_problema")

    if problem_type == "computador_critico_offline":
        consecutive: list[sqlite3.Row] = []
        for sample in reversed(samples):
            if not _sample_is_failure(sample):
                break
            consecutive.append(sample)
        consecutive.reverse()
        abnormal = bool(consecutive)
        started_at = _parse_datetime(consecutive[0]["criado_em"]) if consecutive else None
        duration = max(0, int((now - started_at).total_seconds())) if started_at else 0
        count = len(consecutive)
        confirmed = abnormal and count >= minimum_failures and duration >= minimum_duration
        summary = (
            f"{computer_name} está sem resposta: {count} falha(s) consecutiva(s), "
            f"há {duration} segundo(s)."
            if abnormal
            else f"{computer_name} está respondendo normalmente."
        )
        return AlertEvaluation(
            condition=confirmed if abnormal else False,
            abnormal=abnormal,
            failure_count=count,
            started_at=started_at,
            current_value=float(count),
            threshold_value=float(minimum_failures),
            summary=summary,
            details={"duration_seconds": duration, "latest_sample": samples[-1]["criado_em"]},
        )

    if problem_type == "latencia_elevada":
        threshold = float(rule.get("limite_valor") or 0)
        consecutive = []
        for sample in reversed(samples):
            latency = sample["latencia_ms"]
            if _sample_is_failure(sample) or latency is None or float(latency) < threshold:
                break
            consecutive.append(sample)
        consecutive.reverse()
        abnormal = bool(consecutive)
        started_at = _parse_datetime(consecutive[0]["criado_em"]) if consecutive else None
        duration = max(0, int((now - started_at).total_seconds())) if started_at else 0
        count = len(consecutive)
        current = float(consecutive[-1]["latencia_ms"]) if consecutive else (
            float(samples[-1]["latencia_ms"]) if samples[-1]["latencia_ms"] is not None else None
        )
        confirmed = abnormal and count >= minimum_failures and duration >= minimum_duration
        summary = (
            f"{computer_name} com latência elevada: {current:.1f} ms, "
            f"{count} ocorrência(s) consecutiva(s), há {duration} segundo(s)."
            if abnormal and current is not None
            else f"{computer_name} está abaixo do limite de latência."
        )
        return AlertEvaluation(
            condition=confirmed if abnormal else False,
            abnormal=abnormal,
            failure_count=count,
            started_at=started_at,
            current_value=current,
            threshold_value=threshold,
            summary=summary,
            details={"duration_seconds": duration, "latest_sample": samples[-1]["criado_em"]},
        )

    if problem_type == "perda_pacotes_elevada":
        threshold = float(rule.get("limite_valor") or 0)
        sent = sum(max(0, int(sample["pacotes_enviados"] or 0)) for sample in samples)
        received = sum(max(0, int(sample["pacotes_recebidos"] or 0)) for sample in samples)
        lost = max(0, sent - received)
        loss_percent = (lost / sent * 100.0) if sent else 0.0
        started_at = _parse_datetime(samples[0]["criado_em"])
        duration = max(0, int((now - started_at).total_seconds())) if started_at else 0
        abnormal = sent > 0 and loss_percent >= threshold and lost > 0
        confirmed = abnormal and lost >= minimum_failures and duration >= minimum_duration
        summary = (
            f"{computer_name} com {loss_percent:.1f}% de perda: {lost} pacote(s) perdido(s) "
            f"em {sent}, janela de {duration} segundo(s)."
            if abnormal
            else f"{computer_name} está abaixo do limite de perda de pacotes."
        )
        return AlertEvaluation(
            condition=confirmed if abnormal else False,
            abnormal=abnormal,
            failure_count=lost,
            started_at=started_at,
            current_value=loss_percent,
            threshold_value=threshold,
            summary=summary,
            details={
                "duration_seconds": duration,
                "sent": sent,
                "received": received,
                "lost": lost,
                "sample_count": len(samples),
                "latest_sample": samples[-1]["criado_em"],
            },
        )

    return AlertEvaluation(
        condition=None,
        abnormal=False,
        failure_count=0,
        started_at=None,
        current_value=None,
        threshold_value=None,
        summary=f"Tipo de problema desconhecido: {problem_type}.",
        details={"reason": "tipo_desconhecido"},
    )


def _time_allowed(rule: dict[str, Any], now: datetime) -> tuple[bool, str]:
    weekdays = rule.get("dias_semana_lista") or []
    if weekdays and now.weekday() not in weekdays:
        return False, "dia fora do horário permitido"
    try:
        start = datetime.strptime(str(rule.get("horario_inicio") or "00:00"), "%H:%M").time()
        end = datetime.strptime(str(rule.get("horario_fim") or "23:59"), "%H:%M").time()
    except ValueError:
        return False, "horário configurado é inválido"
    current = now.time().replace(second=0, microsecond=0)
    allowed = start <= current <= end if start <= end else current >= start or current <= end
    return (True, "") if allowed else (False, "fora do horário permitido")


def _active_silence_reason(
    conn: sqlite3.Connection,
    rule: dict[str, Any],
    computer: sqlite3.Row | dict[str, Any],
    now_text: str,
) -> str:
    data = dict(computer)
    row = conn.execute(
        """
        SELECT nome, motivo
        FROM alerta_silenciamentos
        WHERE ativo = 1
          AND inicio_em <= ?
          AND fim_em >= ?
          AND (regra_id IS NULL OR regra_id = ?)
          AND (computador_id IS NULL OR computador_id = ?)
          AND (categoria IS NULL OR TRIM(categoria) = '' OR LOWER(categoria) = LOWER(?))
          AND (setor IS NULL OR TRIM(setor) = '' OR LOWER(setor) = LOWER(?))
        ORDER BY CASE WHEN computador_id IS NOT NULL THEN 0 ELSE 1 END, inicio_em DESC
        LIMIT 1
        """,
        (
            now_text,
            now_text,
            int(rule["id"]),
            int(data["id"]),
            str(data.get("categoria") or ""),
            str(data.get("setor") or ""),
        ),
    ).fetchone()
    if not row:
        return ""
    return f"silenciado por {row['nome']}: {row['motivo']}"


def _notification_subject(event_type: str, rule: dict[str, Any], computer_name: str) -> str:
    prefixes = {
        "abertura": "ALERTA",
        "reenvio": "ALERTA PERSISTENTE",
        "recuperacao": "RECUPERAÇÃO",
        "teste": "TESTE DE REGRA",
        "encerramento": "ENCERRAMENTO",
    }
    prefix = prefixes.get(event_type, "ALERTA")
    return f"[{prefix}] {rule.get('nome', 'Regra')} - {computer_name}"


def record_delivery_attempt(
    conn: sqlite3.Connection,
    *,
    incident_id: int | None,
    rule_id: int | None,
    recipient_group_id: int | None,
    event_type: str,
    channel: str,
    status: str,
    subject: str,
    message: str,
    error: str | None = None,
    sent_at: str | None = None,
    to_addresses: Iterable[str] | None = None,
    cc_addresses: Iterable[str] | None = None,
) -> int:
    attempt_number = 1
    if incident_id is not None:
        row = conn.execute(
            """
            SELECT COALESCE(MAX(tentativa_numero), 0) + 1
            FROM alerta_notificacoes
            WHERE incidente_id = ? AND canal = ? AND tipo_evento = ?
            """,
            (incident_id, channel, event_type),
        ).fetchone()
        attempt_number = int(row[0] or 1)
    cursor = conn.execute(
        """
        INSERT INTO alerta_notificacoes (
            incidente_id, regra_id, grupo_destinatario_id, tipo_evento, canal,
            status, tentativa_numero, assunto, mensagem, destinatarios_para,
            destinatarios_cc, erro, criado_em, enviado_em
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            incident_id,
            rule_id,
            recipient_group_id,
            event_type,
            channel,
            status,
            attempt_number,
            subject,
            message,
            json.dumps(list(to_addresses or []), ensure_ascii=False),
            json.dumps(list(cc_addresses or []), ensure_ascii=False),
            error,
            now_str(),
            sent_at,
        ),
    )
    return int(cursor.lastrowid)


def _register_engine_notification(
    conn: sqlite3.Connection,
    *,
    incident: sqlite3.Row,
    rule: dict[str, Any],
    computer: sqlite3.Row | dict[str, Any],
    event_type: str,
    message: str,
    now: datetime,
) -> str:
    allowed, block_reason = _time_allowed(rule, now)
    silence_reason = _active_silence_reason(conn, rule, computer, now.strftime("%Y-%m-%d %H:%M:%S"))
    if silence_reason:
        allowed = False
        block_reason = silence_reason

    computer_name = str(dict(computer).get("nome") or "Computador")
    subject = _notification_subject(event_type, rule, computer_name)
    motor_status = "registrado" if allowed else "suprimido"
    record_delivery_attempt(
        conn,
        incident_id=int(incident["id"]),
        rule_id=int(rule["id"]),
        recipient_group_id=int(rule["grupo_destinatario_id"]),
        event_type=event_type,
        channel="motor",
        status=motor_status,
        subject=subject,
        message=message,
        error=block_reason or None,
        sent_at=now.strftime("%Y-%m-%d %H:%M:%S") if allowed else None,
    )

    group = conn.execute(
        """
        SELECT nome, emails_para, emails_cc, COALESCE(teams_ativo, 1) AS teams_ativo
        FROM alerta_grupos_destinatarios
        WHERE id = ?
        """,
        (int(rule["grupo_destinatario_id"]),),
    ).fetchone()
    to_addresses = decode_email_list(group["emails_para"] if group else "[]")
    cc_addresses = decode_email_list(group["emails_cc"] if group else "[]")
    email_config = get_email_channel_config(conn)

    if not allowed:
        email_status = "suprimido"
        email_error = block_reason or "notificação fora da janela permitida"
    elif not email_config.enabled:
        email_status = "ignorado"
        email_error = "canal SMTP desativado"
    elif not email_config.complete:
        email_status = "falha"
        email_error = "configuração SMTP incompleta"
    elif not to_addresses and not cc_addresses:
        email_status = "falha"
        email_error = "grupo de destinatários sem endereços de e-mail"
    else:
        email_status = "pendente"
        email_error = None

    record_delivery_attempt(
        conn,
        incident_id=int(incident["id"]),
        rule_id=int(rule["id"]),
        recipient_group_id=int(rule["grupo_destinatario_id"]),
        event_type=event_type,
        channel="email",
        status=email_status,
        subject=subject,
        message=message,
        error=email_error,
        to_addresses=to_addresses,
        cc_addresses=cc_addresses,
    )

    teams_config = get_teams_channel_config(conn)
    group_teams_enabled = bool(group and int(group["teams_ativo"] or 0))
    if not allowed:
        teams_status = "suprimido"
        teams_error = block_reason or "notificação fora da janela permitida"
    elif not group_teams_enabled:
        teams_status = "ignorado"
        teams_error = "canal Teams desativado para o grupo de destinatários"
    elif not teams_config.enabled:
        teams_status = "ignorado"
        teams_error = "canal Microsoft Teams desativado"
    elif not teams_config.complete:
        teams_status = "falha"
        teams_error = "configuração do Microsoft Teams incompleta"
    else:
        teams_status = "pendente"
        teams_error = None

    teams_destination = teams_config.destination_name or "Microsoft Teams"
    record_delivery_attempt(
        conn,
        incident_id=int(incident["id"]),
        rule_id=int(rule["id"]),
        recipient_group_id=int(rule["grupo_destinatario_id"]),
        event_type=event_type,
        channel="teams",
        status=teams_status,
        subject=subject,
        message=message,
        error=teams_error,
        to_addresses=[teams_destination],
    )
    return motor_status

def _open_incident(
    conn: sqlite3.Connection,
    rule: dict[str, Any],
    computer: sqlite3.Row,
    evaluation: AlertEvaluation,
    now: datetime,
) -> sqlite3.Row:
    active_key = f"{int(rule['id'])}:{int(computer['id'])}:{rule['tipo_problema']}"
    existing = conn.execute(
        "SELECT * FROM alerta_incidentes WHERE chave_ativa = ?",
        (active_key,),
    ).fetchone()
    first_detected = (evaluation.started_at or now).strftime("%Y-%m-%d %H:%M:%S")
    timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
    details = json.dumps(evaluation.details, ensure_ascii=False, sort_keys=True)
    if existing is None:
        try:
            cursor = conn.execute(
                """
                INSERT INTO alerta_incidentes (
                    regra_id, computador_id, computador_nome, tipo_problema,
                    grupo_destinatario_id, chave_ativa, estado, primeira_deteccao_em,
                    ultima_deteccao_em, quantidade_falhas, valor_atual, valor_limite,
                    resumo, detalhes, criado_em, atualizado_em
                ) VALUES (?, ?, ?, ?, ?, ?, 'observando', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(rule["id"]),
                    int(computer["id"]),
                    computer["nome"],
                    rule["tipo_problema"],
                    int(rule["grupo_destinatario_id"]),
                    active_key,
                    first_detected,
                    timestamp,
                    evaluation.failure_count,
                    evaluation.current_value,
                    evaluation.threshold_value,
                    evaluation.summary,
                    details,
                    timestamp,
                    timestamp,
                ),
            )
            return conn.execute("SELECT * FROM alerta_incidentes WHERE id = ?", (cursor.lastrowid,)).fetchone()
        except sqlite3.IntegrityError:
            existing = conn.execute(
                "SELECT * FROM alerta_incidentes WHERE chave_ativa = ?",
                (active_key,),
            ).fetchone()

    conn.execute(
        """
        UPDATE alerta_incidentes
        SET ultima_deteccao_em = ?, quantidade_falhas = ?, valor_atual = ?,
            valor_limite = ?, resumo = ?, detalhes = ?, atualizado_em = ?
        WHERE id = ?
        """,
        (
            timestamp,
            evaluation.failure_count,
            evaluation.current_value,
            evaluation.threshold_value,
            evaluation.summary,
            details,
            timestamp,
            int(existing["id"]),
        ),
    )
    return conn.execute("SELECT * FROM alerta_incidentes WHERE id = ?", (existing["id"],)).fetchone()


def _activate_or_resend(
    conn: sqlite3.Connection,
    rule: dict[str, Any],
    computer: sqlite3.Row,
    incident: sqlite3.Row,
    evaluation: AlertEvaluation,
    now: datetime,
) -> tuple[bool, bool]:
    timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
    resend_minutes = max(1, int(rule.get("intervalo_reenvio_minutos") or 1))
    if incident["estado"] == "observando":
        next_at = now + timedelta(minutes=resend_minutes)
        conn.execute(
            """
            UPDATE alerta_incidentes
            SET estado = 'ativo', confirmado_em = ?, ultima_notificacao_em = ?,
                proxima_notificacao_em = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (timestamp, timestamp, next_at.strftime("%Y-%m-%d %H:%M:%S"), timestamp, incident["id"]),
        )
        incident = conn.execute("SELECT * FROM alerta_incidentes WHERE id = ?", (incident["id"],)).fetchone()
        _register_engine_notification(
            conn,
            incident=incident,
            rule=rule,
            computer=computer,
            event_type="abertura",
            message=evaluation.summary,
            now=now,
        )
        log_event(
            conn,
            int(computer["id"]),
            computer["nome"],
            "alerta",
            f"Alerta aberto pela regra '{rule['nome']}': {evaluation.summary}",
            "normal",
            "alerta",
        )
        return True, False

    next_notification = _parse_datetime(incident["proxima_notificacao_em"])
    if next_notification is not None and now >= next_notification:
        next_at = now + timedelta(minutes=resend_minutes)
        conn.execute(
            """
            UPDATE alerta_incidentes
            SET ultima_notificacao_em = ?, proxima_notificacao_em = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (timestamp, next_at.strftime("%Y-%m-%d %H:%M:%S"), timestamp, incident["id"]),
        )
        incident = conn.execute("SELECT * FROM alerta_incidentes WHERE id = ?", (incident["id"],)).fetchone()
        _register_engine_notification(
            conn,
            incident=incident,
            rule=rule,
            computer=computer,
            event_type="reenvio",
            message=evaluation.summary,
            now=now,
        )
        return False, True
    return False, False


def _recover_incident(
    conn: sqlite3.Connection,
    rule: dict[str, Any],
    computer: sqlite3.Row,
    incident: sqlite3.Row,
    now: datetime,
    reason: str,
) -> bool:
    timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
    was_active = incident["estado"] == "ativo"
    conn.execute(
        """
        UPDATE alerta_incidentes
        SET estado = 'recuperado', chave_ativa = NULL, recuperado_em = ?,
            ultima_deteccao_em = ?, proxima_notificacao_em = NULL,
            resumo = ?, atualizado_em = ?
        WHERE id = ?
        """,
        (timestamp, timestamp, reason, timestamp, incident["id"]),
    )
    incident = conn.execute("SELECT * FROM alerta_incidentes WHERE id = ?", (incident["id"],)).fetchone()
    if was_active:
        _register_engine_notification(
            conn,
            incident=incident,
            rule=rule,
            computer=computer,
            event_type="recuperacao",
            message=reason,
            now=now,
        )
        log_event(
            conn,
            int(computer["id"]),
            computer["nome"],
            "alerta_recuperacao",
            f"Recuperação da regra '{rule['nome']}': {reason}",
            "alerta",
            "recuperado",
        )
    return was_active


def close_rule_incidents(conn: sqlite3.Connection, rule_id: int, reason: str) -> int:
    rows = conn.execute(
        """
        SELECT i.id
        FROM alerta_incidentes i
        WHERE i.regra_id = ? AND i.estado IN ('observando', 'ativo')
        """,
        (rule_id,),
    ).fetchall()
    timestamp = now_str()
    for row in rows:
        conn.execute(
            """
            UPDATE alerta_incidentes
            SET estado = 'encerrado', chave_ativa = NULL, recuperado_em = ?,
                proxima_notificacao_em = NULL, resumo = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (timestamp, reason, timestamp, row["id"]),
        )
    return len(rows)


def _close_invalid_open_incidents(
    conn: sqlite3.Connection,
    *,
    specific_rule_id: int | None = None,
) -> int:
    sql = """
        SELECT id, regra_id, computador_id, tipo_problema, grupo_destinatario_id
        FROM alerta_incidentes
        WHERE estado IN ('observando', 'ativo')
    """
    params: tuple[Any, ...] = ()
    if specific_rule_id is not None:
        sql += " AND regra_id = ?"
        params = (specific_rule_id,)
    incidents = conn.execute(sql, params).fetchall()
    timestamp = now_str()
    closed = 0
    for incident in incidents:
        rule_row = conn.execute(
            """
            SELECT r.*, g.nome AS grupo_destinatario_nome,
                   g.ativo AS grupo_destinatario_ativo
            FROM alerta_regras r
            LEFT JOIN alerta_grupos_destinatarios g
                   ON g.id = r.grupo_destinatario_id
            WHERE r.id = ?
            """,
            (incident["regra_id"],),
        ).fetchone()
        computer = conn.execute(
            """
            SELECT id, nome, categoria, setor, criticidade, ativo, ping_ativo
            FROM computadores
            WHERE id = ?
            """,
            (incident["computador_id"],),
        ).fetchone()

        reason = ""
        if rule_row is None or not rule_row["ativo"]:
            reason = "Regra removida ou desativada."
        elif not rule_row["grupo_destinatario_ativo"]:
            reason = "Grupo de destinatários desativado."
        elif computer is None or not computer["ativo"] or not computer["ping_ativo"]:
            reason = "Monitoramento do computador foi desativado ou removido."
        else:
            rule = rule_to_dict(rule_row)
            if incident["tipo_problema"] != rule["tipo_problema"]:
                reason = "Tipo de problema da regra foi alterado."
            elif int(incident["grupo_destinatario_id"]) != int(rule["grupo_destinatario_id"]):
                reason = "Grupo de destinatários da regra foi alterado."
            elif not _matches_rule(rule, computer):
                reason = "Computador deixou de pertencer ao escopo da regra."

        if not reason:
            continue
        conn.execute(
            """
            UPDATE alerta_incidentes
            SET estado = 'encerrado', chave_ativa = NULL, recuperado_em = ?,
                proxima_notificacao_em = NULL, resumo = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (timestamp, reason, timestamp, incident["id"]),
        )
        closed += 1
    return closed


def _load_samples_by_computer(
    conn: sqlite3.Connection,
    computer_ids: list[int],
    since: datetime,
) -> dict[int, list[sqlite3.Row]]:
    if not computer_ids:
        return {}
    placeholders = ",".join("?" for _ in computer_ids)
    rows = conn.execute(
        f"""
        SELECT computador_id, pacotes_enviados, pacotes_recebidos, latencia_ms,
               falha_tipo, falha_detalhe, criado_em
        FROM ping_amostras
        WHERE computador_id IN ({placeholders})
          AND origem IN ('continuo', 'automatico')
          AND criado_em >= ?
        ORDER BY computador_id, criado_em, id
        """,
        (*computer_ids, since.strftime("%Y-%m-%d %H:%M:%S")),
    ).fetchall()
    grouped: dict[int, list[sqlite3.Row]] = {computer_id: [] for computer_id in computer_ids}
    for row in rows:
        if row["computador_id"] is not None:
            grouped.setdefault(int(row["computador_id"]), []).append(row)
    return grouped


def expire_alert_silences(
    conn: sqlite3.Connection,
    *,
    reference_time: datetime | None = None,
) -> int:
    """Marca como concluídos os silenciamentos cuja janela já terminou."""
    current = reference_time or datetime.now()
    current_text = current.strftime("%Y-%m-%d %H:%M:%S")
    cursor = conn.execute(
        """
        UPDATE alerta_silenciamentos
        SET ativo = 0,
            encerrado_em = COALESCE(encerrado_em, fim_em),
            atualizado_em = CASE
                WHEN atualizado_em < fim_em THEN fim_em
                ELSE atualizado_em
            END
        WHERE ativo = 1
          AND fim_em < ?
        """,
        (current_text,),
    )
    return int(cursor.rowcount or 0)


def purge_alert_history(conn: sqlite3.Connection, retention_days: int) -> dict[str, int]:
    """Remove somente registros finalizados mais antigos que a retenção configurada."""
    now = datetime.now()
    expired = expire_alert_silences(conn, reference_time=now)
    cutoff = (now - timedelta(days=max(1, retention_days))).strftime("%Y-%m-%d %H:%M:%S")
    notifications = conn.execute(
        """
        DELETE FROM alerta_notificacoes
        WHERE criado_em < ?
          AND status <> 'pendente'
        """,
        (cutoff,),
    ).rowcount or 0
    incidents = conn.execute(
        """
        DELETE FROM alerta_incidentes
        WHERE estado IN ('recuperado', 'encerrado')
          AND atualizado_em < ?
          AND NOT EXISTS (
              SELECT 1
              FROM alerta_notificacoes n
              WHERE n.incidente_id = alerta_incidentes.id
                AND n.status = 'pendente'
          )
        """,
        (cutoff,),
    ).rowcount or 0
    expired_silences = conn.execute(
        """
        DELETE FROM alerta_silenciamentos
        WHERE ativo = 0
          AND COALESCE(encerrado_em, fim_em, atualizado_em) < ?
        """,
        (cutoff,),
    ).rowcount or 0
    return {
        "notifications": int(notifications),
        "incidents": int(incidents),
        "silences": int(expired_silences),
        "expired_silences": expired,
    }


def run_alert_engine_once(
    *,
    force: bool = False,
    specific_rule_id: int | None = None,
) -> dict[str, int | bool]:
    now = datetime.now()
    stats: dict[str, int | bool] = {
        "enabled": True,
        "rules": 0,
        "computers": 0,
        "evaluations": 0,
        "opened": 0,
        "resent": 0,
        "recovered": 0,
        "unknown": 0,
        "email_sent": 0,
        "email_failed": 0,
        "teams_sent": 0,
        "teams_failed": 0,
    }
    global _last_purge_monotonic

    with get_db() as conn:
        settings = get_operational_values(
            conn,
            [
                "ALERT_ENGINE_ENABLED",
                "ALERT_SAMPLE_STALE_SECONDS",
                "ALERT_HISTORY_RETENTION_DAYS",
            ],
        )
        now_monotonic = time.monotonic()
        if now_monotonic - _last_purge_monotonic >= 3600:
            removed = purge_alert_history(conn, int(settings["ALERT_HISTORY_RETENTION_DAYS"]))
            _last_purge_monotonic = now_monotonic
            if any(removed.values()):
                log_file(
                    "ALERTAS: manutenção automática concluiu "
                    f"{removed['expired_silences']} silenciamento(s) expirado(s) e removeu "
                    f"{removed['incidents']} incidente(s), {removed['notifications']} notificação(ões) "
                    f"e {removed['silences']} silenciamento(s) antigos.",
                    "monitor.log",
                )
            conn.commit()

        if not bool(settings["ALERT_ENGINE_ENABLED"]) and not force:
            stats["enabled"] = False
            delivery = deliver_pending_email_notifications()
            stats["email_sent"] = delivery["sent"]
            stats["email_failed"] = delivery["failed"]
            teams_delivery = deliver_pending_teams_notifications()
            stats["teams_sent"] = teams_delivery["sent"]
            stats["teams_failed"] = teams_delivery["failed"]
            return stats

        sql = """
            SELECT r.*, g.nome AS grupo_destinatario_nome, g.ativo AS grupo_destinatario_ativo
            FROM alerta_regras r
            JOIN alerta_grupos_destinatarios g ON g.id = r.grupo_destinatario_id
            WHERE r.ativo = 1 AND g.ativo = 1
        """
        params: list[Any] = []
        if specific_rule_id is not None:
            sql += " AND r.id = ?"
            params.append(specific_rule_id)
        sql += " ORDER BY r.id"
        rules = [rule_to_dict(row) for row in conn.execute(sql, params).fetchall()]
        stats["rules"] = len(rules)
        if not rules:
            _close_invalid_open_incidents(
                conn,
                specific_rule_id=specific_rule_id,
            )
            conn.commit()
            delivery = deliver_pending_email_notifications()
            stats["email_sent"] = delivery["sent"]
            stats["email_failed"] = delivery["failed"]
            teams_delivery = deliver_pending_teams_notifications()
            stats["teams_sent"] = teams_delivery["sent"]
            stats["teams_failed"] = teams_delivery["failed"]
            return stats

        computers = conn.execute(
            """
            SELECT id, nome, categoria, setor, criticidade, ativo, ping_ativo
            FROM computadores
            WHERE ativo = 1 AND COALESCE(ping_ativo, 1) = 1
            ORDER BY id
            """
        ).fetchall()
        stats["computers"] = len(computers)
        maximum_window = max(max(1, int(rule.get("janela_observacao_minutos") or 1)) for rule in rules)
        since = now - timedelta(minutes=maximum_window)
        samples_by_computer = _load_samples_by_computer(
            conn,
            [int(computer["id"]) for computer in computers],
            since,
        )
        stale_seconds = int(settings["ALERT_SAMPLE_STALE_SECONDS"])

        for rule in rules:
            rule_window_start = now - timedelta(minutes=max(1, int(rule["janela_observacao_minutos"])))
            for computer in computers:
                if not _matches_rule(rule, computer):
                    continue
                all_samples = samples_by_computer.get(int(computer["id"]), [])
                samples = [
                    sample
                    for sample in all_samples
                    if (_parse_datetime(sample["criado_em"]) or datetime.min) >= rule_window_start
                ]
                evaluation = _evaluate_rule(rule, computer, samples, now, stale_seconds)
                stats["evaluations"] = int(stats["evaluations"]) + 1
                active_key = f"{int(rule['id'])}:{int(computer['id'])}:{rule['tipo_problema']}"
                incident = conn.execute(
                    "SELECT * FROM alerta_incidentes WHERE chave_ativa = ?",
                    (active_key,),
                ).fetchone()

                if evaluation.condition is None:
                    stats["unknown"] = int(stats["unknown"]) + 1
                    continue

                if evaluation.abnormal:
                    incident = _open_incident(conn, rule, computer, evaluation, now)
                    if evaluation.condition:
                        opened, resent = _activate_or_resend(
                            conn, rule, computer, incident, evaluation, now
                        )
                        stats["opened"] = int(stats["opened"]) + int(opened)
                        stats["resent"] = int(stats["resent"]) + int(resent)
                    continue

                if incident is not None:
                    reason = f"{computer['nome']} voltou à condição normal para a regra '{rule['nome']}'."
                    recovered = _recover_incident(conn, rule, computer, incident, now, reason)
                    stats["recovered"] = int(stats["recovered"]) + int(recovered)

        _close_invalid_open_incidents(
            conn,
            specific_rule_id=specific_rule_id,
        )

        conn.commit()
    delivery = deliver_pending_email_notifications()
    stats["email_sent"] = delivery["sent"]
    stats["email_failed"] = delivery["failed"]
    teams_delivery = deliver_pending_teams_notifications()
    stats["teams_sent"] = teams_delivery["sent"]
    stats["teams_failed"] = teams_delivery["failed"]
    return stats


def test_alert_rule(conn: sqlite3.Connection, rule_id: int, computer_id: int | None = None) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT r.*, g.nome AS grupo_destinatario_nome, g.ativo AS grupo_destinatario_ativo
        FROM alerta_regras r
        JOIN alerta_grupos_destinatarios g ON g.id = r.grupo_destinatario_id
        WHERE r.id = ?
        """,
        (rule_id,),
    ).fetchone()
    if row is None:
        raise ValueError("Regra de alerta não encontrada.")
    rule = rule_to_dict(row)
    sql = """
        SELECT id, nome, categoria, setor, criticidade, ativo, ping_ativo
        FROM computadores
        WHERE ativo = 1 AND COALESCE(ping_ativo, 1) = 1
    """
    params: list[Any] = []
    if computer_id is not None:
        sql += " AND id = ?"
        params.append(computer_id)
    sql += " ORDER BY CASE WHEN criticidade = 'Crítica' THEN 0 WHEN criticidade = 'Alta' THEN 1 ELSE 2 END, nome"
    computers = [computer for computer in conn.execute(sql, params).fetchall() if _matches_rule(rule, computer)]
    if not computers:
        message = "Nenhum computador ativo corresponde aos filtros da regra."
        status = "aviso"
    else:
        computer = computers[0]
        now = datetime.now()
        since = now - timedelta(minutes=max(1, int(rule["janela_observacao_minutos"])))
        samples = _load_samples_by_computer(conn, [int(computer["id"])], since).get(int(computer["id"]), [])
        stale_seconds = int(get_operational_values(conn, ["ALERT_SAMPLE_STALE_SECONDS"])["ALERT_SAMPLE_STALE_SECONDS"])
        evaluation = _evaluate_rule(rule, computer, samples, now, stale_seconds)
        if evaluation.condition is None:
            status = "aviso"
            result_label = "não pôde ser concluída"
        elif evaluation.condition:
            status = "sucesso"
            result_label = "geraria um alerta confirmado"
        elif evaluation.abnormal:
            status = "sucesso"
            result_label = "está em observação, aguardando os mínimos configurados"
        else:
            status = "sucesso"
            result_label = "não geraria alerta neste momento"
        message = f"Teste com {computer['nome']}: a regra {result_label}. {evaluation.summary}"

    timestamp = now_str()
    conn.execute(
        """
        UPDATE alerta_regras
        SET ultima_execucao_teste = ?, ultimo_teste_status = ?,
            ultimo_teste_mensagem = ?, atualizado_em = ?
        WHERE id = ?
        """,
        (timestamp, status, message, timestamp, rule_id),
    )
    record_delivery_attempt(
        conn,
        incident_id=None,
        rule_id=rule_id,
        recipient_group_id=int(rule["grupo_destinatario_id"]),
        event_type="teste",
        channel="motor",
        status=status,
        subject=_notification_subject("teste", rule, "Validação interna"),
        message=message,
        sent_at=timestamp if status == "sucesso" else None,
    )
    return {"status": status, "message": message}


def get_alert_dashboard(conn: sqlite3.Connection) -> dict[str, Any]:
    rules = [
        rule_to_dict(row)
        for row in conn.execute(
            """
            SELECT r.*, g.nome AS grupo_destinatario_nome, g.ativo AS grupo_destinatario_ativo
            FROM alerta_regras r
            JOIN alerta_grupos_destinatarios g ON g.id = r.grupo_destinatario_id
            ORDER BY r.ativo DESC, r.nome
            """
        ).fetchall()
    ]
    incidents = conn.execute(
        """
        SELECT i.*, r.nome AS regra_nome, g.nome AS grupo_nome,
               c.categoria, c.setor, c.criticidade,
               EXISTS (
                   SELECT 1
                   FROM alerta_notificacoes n
                   WHERE n.incidente_id = i.id
                     AND n.status = 'pendente'
               ) AS possui_notificacao_pendente
        FROM alerta_incidentes i
        JOIN alerta_regras r ON r.id = i.regra_id
        JOIN alerta_grupos_destinatarios g ON g.id = i.grupo_destinatario_id
        LEFT JOIN computadores c ON c.id = i.computador_id
        ORDER BY CASE i.estado WHEN 'ativo' THEN 0 WHEN 'observando' THEN 1 ELSE 2 END,
                 i.atualizado_em DESC
        LIMIT 150
        """
    ).fetchall()
    notifications = []
    for row in conn.execute(
        """
        SELECT n.*, r.nome AS regra_nome, g.nome AS grupo_nome,
               i.computador_nome
        FROM alerta_notificacoes n
        LEFT JOIN alerta_regras r ON r.id = n.regra_id
        LEFT JOIN alerta_grupos_destinatarios g ON g.id = n.grupo_destinatario_id
        LEFT JOIN alerta_incidentes i ON i.id = n.incidente_id
        ORDER BY n.id DESC
        LIMIT 150
        """
    ).fetchall():
        notification = dict(row)
        if notification.get("canal") == "email":
            notification["destinatarios_para_lista"] = decode_email_list(notification.get("destinatarios_para"))
            notification["destinatarios_cc_lista"] = decode_email_list(notification.get("destinatarios_cc"))
        else:
            try:
                raw_to = json.loads(str(notification.get("destinatarios_para") or "[]"))
                raw_cc = json.loads(str(notification.get("destinatarios_cc") or "[]"))
            except (TypeError, ValueError, json.JSONDecodeError):
                raw_to, raw_cc = [], []
            notification["destinatarios_para_lista"] = [str(value) for value in raw_to if str(value).strip()]
            notification["destinatarios_cc_lista"] = [str(value) for value in raw_cc if str(value).strip()]
        notifications.append(notification)
    current_text = now_str()
    silences = []
    for row in conn.execute(
        """
        SELECT s.*, r.nome AS regra_nome, c.nome AS computador_nome,
               u.username AS criado_por_username
        FROM alerta_silenciamentos s
        LEFT JOIN alerta_regras r ON r.id = s.regra_id
        LEFT JOIN computadores c ON c.id = s.computador_id
        LEFT JOIN usuarios u ON u.id = s.criado_por
        ORDER BY s.ativo DESC, s.fim_em DESC
        LIMIT 100
        """
    ).fetchall():
        silence = dict(row)
        if not silence["ativo"]:
            silence["estado_exibicao"] = "Encerrado" if silence.get("encerrado_por") else "Concluído"
            silence["estado_classe"] = "disabled"
        elif silence["inicio_em"] > current_text:
            silence["estado_exibicao"] = "Agendado"
            silence["estado_classe"] = "warning"
        else:
            silence["estado_exibicao"] = "Ativo"
            silence["estado_classe"] = "warning"
        silence["pode_editar"] = bool(silence["ativo"])
        silences.append(silence)
    groups = []
    for row in conn.execute(
        """
        SELECT g.*, COUNT(r.id) AS quantidade_regras
        FROM alerta_grupos_destinatarios g
        LEFT JOIN alerta_regras r ON r.grupo_destinatario_id = g.id
        GROUP BY g.id
        ORDER BY g.ativo DESC, g.nome
        """
    ).fetchall():
        group = dict(row)
        group["emails_para_lista"] = decode_email_list(group.get("emails_para"))
        group["emails_cc_lista"] = decode_email_list(group.get("emails_cc"))
        group["quantidade_emails"] = len(group["emails_para_lista"]) + len(group["emails_cc_lista"])
        group["teams_ativo"] = bool(int(group.get("teams_ativo", 1) or 0))
        groups.append(group)
    computers = conn.execute(
        """
        SELECT id, nome, categoria, setor, criticidade
        FROM computadores
        WHERE ativo = 1 AND COALESCE(ping_ativo, 1) = 1
        ORDER BY nome
        """
    ).fetchall()
    categories = [row[0] for row in conn.execute(
        "SELECT DISTINCT categoria FROM computadores WHERE TRIM(COALESCE(categoria, '')) <> '' ORDER BY categoria"
    ).fetchall()]
    sectors = [row[0] for row in conn.execute(
        "SELECT DISTINCT setor FROM computadores WHERE TRIM(COALESCE(setor, '')) <> '' ORDER BY setor"
    ).fetchall()]
    incident_totals = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN estado IN ('recuperado', 'encerrado') THEN 1 ELSE 0 END) AS resolvidos,
            SUM(CASE
                WHEN estado IN ('recuperado', 'encerrado')
                 AND NOT EXISTS (
                     SELECT 1
                     FROM alerta_notificacoes n
                     WHERE n.incidente_id = alerta_incidentes.id
                       AND n.status = 'pendente'
                 )
                THEN 1 ELSE 0 END
            ) AS removiveis
        FROM alerta_incidentes
        """
    ).fetchone()
    notification_totals = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status <> 'pendente' THEN 1 ELSE 0 END) AS finalizadas
        FROM alerta_notificacoes
        """
    ).fetchone()
    retention_days = int(
        get_operational_values(conn, ["ALERT_HISTORY_RETENTION_DAYS"])["ALERT_HISTORY_RETENTION_DAYS"]
    )
    summary = {
        "active_rules": sum(1 for rule in rules if rule["ativo"]),
        "active_incidents": sum(1 for incident in incidents if incident["estado"] == "ativo"),
        "observing_incidents": sum(1 for incident in incidents if incident["estado"] == "observando"),
        "active_silences": sum(
            1
            for silence in silences
            if silence["ativo"] and silence["inicio_em"] <= now_str() <= silence["fim_em"]
        ),
        "notifications_24h": conn.execute(
            "SELECT COUNT(*) FROM alerta_notificacoes WHERE criado_em >= ?",
            ((datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S"),),
        ).fetchone()[0],
        "incidents_total": int(incident_totals["total"] or 0),
        "resolved_incidents": int(incident_totals["resolvidos"] or 0),
        "deletable_incidents": int(incident_totals["removiveis"] or 0),
        "notifications_total": int(notification_totals["total"] or 0),
        "finalized_notifications": int(notification_totals["finalizadas"] or 0),
        "history_retention_days": retention_days,
    }
    return {
        "rules": rules,
        "incidents": incidents,
        "notifications": notifications,
        "silences": silences,
        "groups": groups,
        "computers": computers,
        "categories": categories,
        "sectors": sectors,
        "summary": summary,
    }


def alert_engine_loop() -> None:
    interval_seconds = ALERT_ENGINE_INTERVAL_SECONDS
    while True:
        started = time.monotonic()
        try:
            with get_db() as conn:
                settings = get_operational_values(
                    conn,
                    ["ALERT_ENGINE_INTERVAL_SECONDS"],
                )
            interval_seconds = max(5, int(settings["ALERT_ENGINE_INTERVAL_SECONDS"]))
            run_alert_engine_once()
        except Exception as exc:
            log_file(f"ERRO MOTOR DE ALERTAS: {type(exc).__name__}: {exc}", "monitor.log")
        elapsed = time.monotonic() - started
        time.sleep(max(1.0, interval_seconds - elapsed))