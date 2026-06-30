from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping

from app_core.utils import search_terms

MAX_REPORT_DAYS = 31
SCREEN_DETAIL_LIMIT = 200
EXPORT_DETAIL_LIMIT = 100000
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_MONITORABLE_STATES = {"monitorando", "desconhecido"}


def _value(values: Mapping[str, Any], key: str) -> str:
    try:
        raw = values.get(key)
    except AttributeError:
        raw = None
    return str(raw or "").strip()


def _parse_datetime(value: str, *, end_of_day: bool = False) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None

    for fmt in (
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ):
        try:
            parsed = datetime.strptime(text, fmt)
            if fmt == "%Y-%m-%d" and end_of_day:
                parsed = parsed.replace(hour=23, minute=59, second=59)
            return parsed
        except ValueError:
            continue
    return None


def _parse_db_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, _DATE_FORMAT)
    except ValueError:
        return _parse_datetime(text)


def normalize_availability_filters(
    values: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    current = (now or datetime.now()).replace(microsecond=0)
    default_end = current
    default_start = current - timedelta(hours=24)

    start = _parse_datetime(_value(values, "inicio")) or default_start
    end = _parse_datetime(_value(values, "fim"), end_of_day=True) or default_end
    notices: list[str] = []

    if end > current:
        end = current
        notices.append("A data final futura foi ajustada para o horário atual.")

    if start > end:
        start, end = end, start
        notices.append("As datas inicial e final estavam invertidas e foram ajustadas automaticamente.")

    max_span = timedelta(days=MAX_REPORT_DAYS)
    if end - start > max_span:
        start = end - max_span
        notices.append(f"O período foi limitado aos últimos {MAX_REPORT_DAYS} dias para preservar o desempenho.")

    computer_id = 0
    try:
        computer_id = max(0, int(_value(values, "computador_id") or 0))
    except ValueError:
        computer_id = 0

    order = _value(values, "ordem").lower() or "disponibilidade_asc"
    if order not in {
        "disponibilidade_asc",
        "offline_desc",
        "quedas_desc",
        "sem_dados_desc",
        "setor",
        "nome",
    }:
        order = "disponibilidade_asc"

    return {
        "q": _value(values, "q"),
        "inicio": start.strftime(_DATE_FORMAT),
        "fim": end.strftime(_DATE_FORMAT),
        "inicio_input": start.strftime("%Y-%m-%dT%H:%M"),
        "fim_input": end.strftime("%Y-%m-%dT%H:%M"),
        "categoria": _value(values, "categoria"),
        "setor": _value(values, "setor"),
        "computador_id": computer_id,
        "criticidade": _value(values, "criticidade"),
        "ordem": order,
        "notice": " ".join(notices),
    }


def availability_report_options(conn) -> dict[str, list[Any]]:
    categories = [
        row["categoria"]
        for row in conn.execute(
            """
            SELECT DISTINCT categoria
            FROM computadores
            WHERE COALESCE(categoria, '') <> ''
            ORDER BY CASE LOWER(categoria)
                WHEN 'administrativo' THEN 1
                WHEN 'administração' THEN 1
                WHEN 'producao' THEN 2
                WHEN 'produção' THEN 2
                WHEN 'outro' THEN 3
                ELSE 4
            END, LOWER(categoria)
            """
        ).fetchall()
    ]
    sectors = [
        row["setor"]
        for row in conn.execute(
            """
            SELECT DISTINCT setor
            FROM computadores
            WHERE COALESCE(setor, '') <> ''
            ORDER BY LOWER(setor)
            """
        ).fetchall()
    ]
    criticalities = [
        row["criticidade"]
        for row in conn.execute(
            """
            SELECT DISTINCT criticidade
            FROM computadores
            WHERE COALESCE(criticidade, '') <> ''
            ORDER BY CASE LOWER(criticidade)
                WHEN 'crítica' THEN 1
                WHEN 'critica' THEN 1
                WHEN 'alta' THEN 2
                WHEN 'normal' THEN 3
                WHEN 'baixa' THEN 4
                ELSE 5
            END, LOWER(criticidade)
            """
        ).fetchall()
    ]
    computers = conn.execute(
        """
        SELECT id, nome, categoria, setor, criticidade, ativo, ping_ativo
        FROM computadores
        ORDER BY LOWER(COALESCE(nome, '')), id
        """
    ).fetchall()
    return {
        "categorias": categories,
        "setores": sectors,
        "criticidades": criticalities,
        "computadores": computers,
    }


def _computer_filter_parts(filters: Mapping[str, Any], *, alias: str = "c") -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    prefix = f"{alias}." if alias else ""

    searchable_sql = f"""
        NORMALIZE_SEARCH(
            COALESCE({prefix}nome, '') || ' ' ||
            COALESCE({prefix}host, '') || ' ' ||
            COALESCE({prefix}ip, '') || ' ' ||
            COALESCE({prefix}categoria, '') || ' ' ||
            COALESCE({prefix}setor, '') || ' ' ||
            COALESCE({prefix}celula, '') || ' ' ||
            COALESCE({prefix}criticidade, '') || ' ' ||
            COALESCE({prefix}sistema_operacional, '') || ' ' ||
            COALESCE({prefix}tipo_dispositivo, '') || ' ' ||
            COALESCE({prefix}responsavel, '')
        )
    """
    for term in search_terms(filters.get("q")):
        clauses.append(f"{searchable_sql} LIKE ?")
        params.append(f"%{term}%")

    if filters.get("categoria"):
        clauses.append(f"LOWER(COALESCE({prefix}categoria, '')) = LOWER(?)")
        params.append(filters["categoria"])
    if filters.get("setor"):
        clauses.append(f"LOWER(COALESCE({prefix}setor, '')) = LOWER(?)")
        params.append(filters["setor"])
    if filters.get("criticidade"):
        clauses.append(f"LOWER(COALESCE({prefix}criticidade, '')) = LOWER(?)")
        params.append(filters["criticidade"])
    if int(filters.get("computador_id") or 0) > 0:
        clauses.append(f"{prefix}id = ?")
        params.append(int(filters["computador_id"]))

    return (" WHERE " + " AND ".join(f"({item})" for item in clauses) if clauses else ""), params


def _format_duration(seconds: float | int | None) -> str:
    total = max(0, int(round(float(seconds or 0))))
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    if days:
        return f"{days}d {hours}h {minutes}min"
    if hours:
        return f"{hours}h {minutes}min {secs}s"
    if minutes:
        return f"{minutes}min {secs}s"
    return f"{secs}s"


def _round(value: Any) -> float | None:
    return round(float(value), 2) if value is not None else None


def _seconds(start: datetime, end: datetime) -> float:
    return max(0.0, (end - start).total_seconds())


def _state_name(active: Any, ping_active: Any) -> str:
    if not bool(active):
        return "desativado"
    if not bool(ping_active):
        return "ping_desativado"
    return "monitorando"


def _build_state_segments(
    computer: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]],
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    parsed_events: list[tuple[datetime, str]] = []
    for event in events:
        event_time = _parse_db_datetime(event["criado_em"])
        if event_time is None or event_time > end:
            continue
        parsed_events.append((event_time, _state_name(event["ativo"], event["ping_ativo"])))
    parsed_events.sort(key=lambda item: item[0])

    initial_state = "desconhecido"
    in_period: list[tuple[datetime, str]] = []
    for event_time, state in parsed_events:
        if event_time <= start:
            initial_state = state
        else:
            in_period.append((event_time, state))

    created_at = _parse_db_datetime(computer["criado_em"])
    segments: list[dict[str, Any]] = []
    cursor = start
    current_state = initial_state

    if created_at and created_at > start:
        registration_end = min(created_at, end)
        if registration_end > start:
            segments.append({"start": start, "end": registration_end, "state": "nao_cadastrado"})
            cursor = registration_end

    for event_time, state in in_period:
        if event_time <= cursor:
            current_state = state
            continue
        if event_time >= end:
            break
        segments.append({"start": cursor, "end": event_time, "state": current_state})
        cursor = event_time
        current_state = state

    if cursor < end:
        segments.append({"start": cursor, "end": end, "state": current_state})

    if not segments and start < end:
        segments.append({"start": start, "end": end, "state": current_state})
    return segments


def _merge_intervals(intervals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not intervals:
        return []
    intervals.sort(key=lambda item: (item["start"], item["end"]))
    merged: list[dict[str, Any]] = []
    for interval in intervals:
        if interval["end"] <= interval["start"]:
            continue
        current = dict(interval)
        if (
            merged
            and merged[-1].get("state") == current.get("state")
            and merged[-1].get("reason") == current.get("reason")
            and current["start"] <= merged[-1]["end"] + timedelta(seconds=1)
        ):
            merged[-1]["end"] = max(merged[-1]["end"], current["end"])
            if current.get("failure_type"):
                merged[-1]["failure_type"] = current["failure_type"]
            if current.get("failure_detail"):
                merged[-1]["failure_detail"] = current["failure_detail"]
        else:
            merged.append(current)
    return merged


def _intersect_measurements_with_states(
    measurements: list[dict[str, Any]],
    state_segments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    accepted: list[dict[str, Any]] = []
    state_index = 0

    for measurement in measurements:
        while state_index < len(state_segments) and state_segments[state_index]["end"] <= measurement["start"]:
            state_index += 1
        index = state_index
        while index < len(state_segments):
            segment = state_segments[index]
            if segment["start"] >= measurement["end"]:
                break
            start = max(measurement["start"], segment["start"])
            end = min(measurement["end"], segment["end"])
            if end > start and segment["state"] in _MONITORABLE_STATES:
                accepted.append(
                    {
                        **measurement,
                        "start": start,
                        "end": end,
                        "config_state": segment["state"],
                    }
                )
            index += 1
    return _merge_intervals(accepted)


def _build_gap_intervals(
    state_segments: list[dict[str, Any]],
    coverage: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    coverage_index = 0

    for segment in state_segments:
        if segment["state"] not in _MONITORABLE_STATES:
            continue
        cursor = segment["start"]
        while coverage_index < len(coverage) and coverage[coverage_index]["end"] <= cursor:
            coverage_index += 1
        index = coverage_index
        while index < len(coverage):
            interval = coverage[index]
            if interval["start"] >= segment["end"]:
                break
            if interval["start"] > cursor:
                gaps.append(
                    {
                        "start": cursor,
                        "end": min(interval["start"], segment["end"]),
                        "state": "sem_coleta",
                        "reason": (
                            "Ausência de coleta enquanto o monitoramento estava habilitado."
                            if segment["state"] == "monitorando"
                            else "Sem amostras e sem histórico suficiente da configuração nesse trecho."
                        ),
                    }
                )
            cursor = max(cursor, interval["end"])
            if cursor >= segment["end"]:
                break
            index += 1
        if cursor < segment["end"]:
            gaps.append(
                {
                    "start": cursor,
                    "end": segment["end"],
                    "state": "sem_coleta",
                    "reason": (
                        "Ausência de coleta enquanto o monitoramento estava habilitado."
                        if segment["state"] == "monitorando"
                        else "Sem amostras e sem histórico suficiente da configuração nesse trecho."
                    ),
                }
            )
    return _merge_intervals(gaps)


def _group_samples(samples: list[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    grouped: list[dict[str, Any]] = []
    sent = received = 0
    latency_sum = 0.0
    latency_count = 0
    last_sample: str | None = None

    for sample in samples:
        sample_time = _parse_db_datetime(sample["criado_em"])
        if sample_time is None:
            continue
        sample_sent = max(0, int(sample["pacotes_enviados"] or 0))
        sample_received = max(0, int(sample["pacotes_recebidos"] or 0))
        sent += sample_sent
        received += sample_received
        latency = _round(sample["latencia_ms"])
        if sample_received > 0 and latency is not None:
            latency_sum += latency
            latency_count += 1
        last_sample = sample["criado_em"]

        if grouped and grouped[-1]["time"] == sample_time:
            grouped[-1]["success"] = grouped[-1]["success"] or sample_received > 0
            if latency is not None:
                grouped[-1]["latency_ms"] = latency
            if sample["falha_tipo"]:
                grouped[-1]["failure_type"] = sample["falha_tipo"]
            if sample["falha_detalhe"]:
                grouped[-1]["failure_detail"] = sample["falha_detalhe"]
            continue

        grouped.append(
            {
                "time": sample_time,
                "success": sample_received > 0,
                "latency_ms": latency,
                "failure_type": sample["falha_tipo"] or "",
                "failure_detail": sample["falha_detalhe"] or "",
            }
        )

    lost = max(0, sent - received)
    return grouped, {
        "sample_count": len(samples),
        "sent": sent,
        "received": received,
        "lost": lost,
        "loss_percent": round((lost / sent) * 100.0, 2) if sent else 0.0,
        "latency_avg": round(latency_sum / latency_count, 2) if latency_count else None,
        "last_sample": last_sample,
    }


def _measurement_intervals(
    points: list[dict[str, Any]],
    report_end: datetime,
    *,
    gap_threshold_seconds: int,
    coverage_step_seconds: int,
) -> list[dict[str, Any]]:
    intervals: list[dict[str, Any]] = []
    threshold = timedelta(seconds=max(1, gap_threshold_seconds))
    coverage_step = timedelta(seconds=max(1, coverage_step_seconds))

    for index, point in enumerate(points):
        start = point["time"]
        if start >= report_end:
            continue
        next_time = points[index + 1]["time"] if index + 1 < len(points) else report_end
        gap = next_time - start
        if gap <= threshold:
            end = min(next_time, report_end)
        else:
            end = min(start + coverage_step, next_time, report_end)
        if end <= start:
            continue
        intervals.append(
            {
                "start": start,
                "end": end,
                "state": "online" if point["success"] else "offline",
                "failure_type": point.get("failure_type") or "",
                "failure_detail": point.get("failure_detail") or "",
            }
        )
    return intervals


def _current_state_label(computer: Mapping[str, Any]) -> str:
    if not bool(computer["ativo"]):
        return "Computador desativado"
    if not bool(computer["ping_ativo"]):
        return "Ping desativado"
    return "Monitorando"


def _make_period_record(
    computer: Mapping[str, Any],
    interval: Mapping[str, Any],
    *,
    period_type: str,
    status: str,
    reason: str,
) -> dict[str, Any]:
    duration_seconds = int(round(_seconds(interval["start"], interval["end"])))
    return {
        "computer_id": int(computer["id"]),
        "name": computer["nome"],
        "category": computer["categoria"] or "Não informado",
        "sector": computer["setor"] or "Não informado",
        "criticality": computer["criticidade"] or "Normal",
        "started_at": interval["start"].strftime(_DATE_FORMAT),
        "ended_at": interval["end"].strftime(_DATE_FORMAT),
        "duration_seconds": duration_seconds,
        "duration": _format_duration(duration_seconds),
        "type": period_type,
        "status": status,
        "reason": reason,
    }


def _analyze_computer(
    computer: Mapping[str, Any],
    samples: list[Mapping[str, Any]],
    state_events: list[Mapping[str, Any]],
    start: datetime,
    end: datetime,
    *,
    gap_threshold_seconds: int,
    coverage_step_seconds: int,
) -> dict[str, Any]:
    state_segments = _build_state_segments(computer, state_events, start, end)
    points, packet_stats = _group_samples(samples)
    measurements = _measurement_intervals(
        points,
        end,
        gap_threshold_seconds=gap_threshold_seconds,
        coverage_step_seconds=coverage_step_seconds,
    )
    accepted = _intersect_measurements_with_states(measurements, state_segments)
    coverage = _merge_intervals([dict(interval) for interval in accepted])
    online_intervals = _merge_intervals([dict(item) for item in coverage if item["state"] == "online"])
    offline_intervals = _merge_intervals([dict(item) for item in coverage if item["state"] == "offline"])
    gap_intervals = _build_gap_intervals(state_segments, coverage)

    online_seconds = sum(_seconds(item["start"], item["end"]) for item in online_intervals)
    offline_seconds = sum(_seconds(item["start"], item["end"]) for item in offline_intervals)
    no_collection_seconds = sum(_seconds(item["start"], item["end"]) for item in gap_intervals)
    ping_disabled_seconds = sum(
        _seconds(item["start"], item["end"])
        for item in state_segments
        if item["state"] == "ping_desativado"
    )
    inactive_seconds = sum(
        _seconds(item["start"], item["end"])
        for item in state_segments
        if item["state"] in {"desativado", "nao_cadastrado"}
    )

    observed_seconds = online_seconds + offline_seconds
    availability = round((online_seconds / observed_seconds) * 100.0, 2) if observed_seconds > 0 else None
    report_seconds = max(0.0, _seconds(start, end))
    monitorable_seconds = max(0.0, report_seconds - ping_disabled_seconds - inactive_seconds)
    coverage_percent = (
        round((observed_seconds / monitorable_seconds) * 100.0, 2)
        if monitorable_seconds > 0
        else None
    )

    incident_records: list[dict[str, Any]] = []
    for interval in offline_intervals:
        recovered = any(
            abs((online["start"] - interval["end"]).total_seconds()) <= 1
            for online in online_intervals
        )
        ended_at_report_end = abs((interval["end"] - end).total_seconds()) <= 1
        if recovered:
            status = "Recuperado"
            recovered_at = interval["end"].strftime(_DATE_FORMAT)
        elif ended_at_report_end:
            status = "Sem recuperação no período"
            recovered_at = None
        else:
            status = "Coleta interrompida antes da recuperação"
            recovered_at = None

        record = _make_period_record(
            computer,
            interval,
            period_type="Indisponibilidade real",
            status=status,
            reason=interval.get("failure_detail") or "Sem resposta ICMP.",
        )
        record.update(
            {
                "recovered_at": recovered_at,
                "failure_type": interval.get("failure_type") or "no_reply",
                "failure_detail": interval.get("failure_detail") or "Sem resposta ICMP.",
            }
        )
        incident_records.append(record)

    non_collection_records = [
        _make_period_record(
            computer,
            interval,
            period_type="Ausência de coleta",
            status="Sem dados",
            reason=interval["reason"],
        )
        for interval in gap_intervals
        if _seconds(interval["start"], interval["end"]) >= 1
    ]
    for segment in state_segments:
        if segment["state"] == "ping_desativado":
            non_collection_records.append(
                _make_period_record(
                    computer,
                    segment,
                    period_type="Ping desativado",
                    status="Excluído da disponibilidade",
                    reason="O monitoramento automático por ping estava desativado.",
                )
            )
        elif segment["state"] == "desativado":
            non_collection_records.append(
                _make_period_record(
                    computer,
                    segment,
                    period_type="Computador desativado",
                    status="Excluído da disponibilidade",
                    reason="O computador estava desativado no cadastro.",
                )
            )

    incident_seconds = [item["duration_seconds"] for item in incident_records]
    row = {
        "computer_id": int(computer["id"]),
        "name": str(computer["nome"] or "Computador sem nome"),
        "category": str(computer["categoria"] or "Não informado"),
        "sector": str(computer["setor"] or "Não informado"),
        "location": str(computer["celula"] or ""),
        "criticality": str(computer["criticidade"] or "Normal"),
        "current_state": _current_state_label(computer),
        "availability_percent": availability,
        "coverage_percent": coverage_percent,
        "online_seconds": int(round(online_seconds)),
        "online_duration": _format_duration(online_seconds),
        "offline_seconds": int(round(offline_seconds)),
        "offline_duration": _format_duration(offline_seconds),
        "no_collection_seconds": int(round(no_collection_seconds)),
        "no_collection_duration": _format_duration(no_collection_seconds),
        "ping_disabled_seconds": int(round(ping_disabled_seconds)),
        "ping_disabled_duration": _format_duration(ping_disabled_seconds),
        "inactive_seconds": int(round(inactive_seconds)),
        "inactive_duration": _format_duration(inactive_seconds),
        "drop_count": len(incident_records),
        "average_drop_seconds": round(sum(incident_seconds) / len(incident_seconds), 2) if incident_seconds else 0,
        "average_drop_duration": _format_duration(sum(incident_seconds) / len(incident_seconds)) if incident_seconds else "0s",
        "longest_drop_seconds": max(incident_seconds, default=0),
        "longest_drop_duration": _format_duration(max(incident_seconds, default=0)),
        **packet_stats,
    }
    return {
        "row": row,
        "incidents": incident_records,
        "non_collection": non_collection_records,
    }


def _sort_rows(rows: list[dict[str, Any]], order: str) -> None:
    if order == "offline_desc":
        rows.sort(key=lambda row: (-row["offline_seconds"], row["name"].casefold()))
    elif order == "quedas_desc":
        rows.sort(key=lambda row: (-row["drop_count"], -row["offline_seconds"], row["name"].casefold()))
    elif order == "sem_dados_desc":
        rows.sort(key=lambda row: (-row["no_collection_seconds"], row["name"].casefold()))
    elif order == "setor":
        rows.sort(key=lambda row: (row["sector"].casefold(), row["name"].casefold()))
    elif order == "nome":
        rows.sort(key=lambda row: row["name"].casefold())
    else:
        rows.sort(
            key=lambda row: (
                row["availability_percent"] is None,
                row["availability_percent"] if row["availability_percent"] is not None else 101.0,
                -row["offline_seconds"],
                row["name"].casefold(),
            )
        )


def _build_sector_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["sector"]].append(row)

    output: list[dict[str, Any]] = []
    for sector, sector_rows in grouped.items():
        online_seconds = sum(row["online_seconds"] for row in sector_rows)
        offline_seconds = sum(row["offline_seconds"] for row in sector_rows)
        observed = online_seconds + offline_seconds
        availability = round((online_seconds / observed) * 100.0, 2) if observed else None
        unstable = sorted(
            (row for row in sector_rows if row["availability_percent"] is not None),
            key=lambda row: (row["availability_percent"], -row["offline_seconds"], row["name"].casefold()),
        )
        output.append(
            {
                "sector": sector,
                "computer_count": len(sector_rows),
                "computers_with_data": sum(1 for row in sector_rows if row["availability_percent"] is not None),
                "computers_without_data": sum(1 for row in sector_rows if row["availability_percent"] is None),
                "availability_percent": availability,
                "online_seconds": online_seconds,
                "online_duration": _format_duration(online_seconds),
                "offline_seconds": offline_seconds,
                "offline_duration": _format_duration(offline_seconds),
                "no_collection_seconds": sum(row["no_collection_seconds"] for row in sector_rows),
                "no_collection_duration": _format_duration(sum(row["no_collection_seconds"] for row in sector_rows)),
                "drop_count": sum(row["drop_count"] for row in sector_rows),
                "unstable_computers": ", ".join(row["name"] for row in unstable[:3]) or "-",
            }
        )

    output.sort(
        key=lambda row: (
            row["availability_percent"] is None,
            row["availability_percent"] if row["availability_percent"] is not None else 101.0,
            row["sector"].casefold(),
        )
    )
    return output


def _calculation_window(conn, settings: Mapping[str, Any]) -> dict[str, int]:
    active_targets = int(
        conn.execute(
            "SELECT COUNT(*) FROM computadores WHERE ativo = 1 AND COALESCE(ping_ativo, 1) = 1"
        ).fetchone()[0]
    )
    workers = max(1, int(settings.get("PING_HISTORY_MAX_WORKERS") or 1))
    timeout_seconds = max(0.1, float(settings.get("PING_TIMEOUT_MS") or 1000) / 1000.0)
    pause_seconds = max(2, int(settings.get("PING_HISTORY_INTERVAL_SECONDS") or 10))
    batches = max(1, math.ceil(max(1, active_targets) / workers))
    estimated_round = max(pause_seconds, int(math.ceil(batches * (timeout_seconds + 0.25) + pause_seconds)))
    gap_threshold = max(300, min(3600, int(math.ceil(estimated_round * 2.5))))
    coverage_step = max(pause_seconds, min(gap_threshold, estimated_round))
    return {
        "active_targets": active_targets,
        "estimated_round_seconds": estimated_round,
        "gap_threshold_seconds": gap_threshold,
        "coverage_step_seconds": coverage_step,
    }


def build_availability_report(
    conn,
    filters: Mapping[str, Any],
    settings: Mapping[str, Any],
    *,
    detail_limit: int = SCREEN_DETAIL_LIMIT,
) -> dict[str, Any]:
    start = datetime.strptime(str(filters["inicio"]), _DATE_FORMAT)
    end = datetime.strptime(str(filters["fim"]), _DATE_FORMAT)
    safe_detail_limit = max(1, min(EXPORT_DETAIL_LIMIT, int(detail_limit)))
    calculation = _calculation_window(conn, settings)

    computer_where, computer_params = _computer_filter_parts(filters, alias="c")
    computers = [dict(row) for row in conn.execute(
        f"""
        SELECT
            c.id,
            c.nome,
            c.host,
            c.ip,
            c.categoria,
            c.setor,
            c.celula,
            c.criticidade,
            c.ativo,
            c.ping_ativo,
            c.criado_em,
            c.atualizado_em
        FROM computadores c
        {computer_where}
        ORDER BY c.id
        """,
        computer_params,
    ).fetchall()]
    computer_map = {int(row["id"]): row for row in computers}

    state_map: dict[int, list[Any]] = defaultdict(list)
    if computer_map:
        for event in conn.execute(
            """
            SELECT computador_id, ativo, ping_ativo, criado_em, origem
            FROM ping_monitoramento_estados
            WHERE computador_id IS NOT NULL AND criado_em <= ?
            ORDER BY computador_id, criado_em, id
            """,
            (filters["fim"],),
        ):
            computer_id = int(event["computador_id"])
            if computer_id in computer_map:
                state_map[computer_id].append(event)

    rows: list[dict[str, Any]] = []
    all_incidents: list[dict[str, Any]] = []
    all_non_collection: list[dict[str, Any]] = []
    incident_total = 0
    non_collection_total = 0
    processed_computers: set[int] = set()

    def consume_computer_samples(computer_id: int, samples: list[Any]) -> None:
        nonlocal incident_total, non_collection_total
        computer = computer_map.get(computer_id)
        if computer is None or computer_id in processed_computers:
            return

        result = _analyze_computer(
            computer,
            samples,
            state_map.get(computer_id, []),
            start,
            end,
            gap_threshold_seconds=calculation["gap_threshold_seconds"],
            coverage_step_seconds=calculation["coverage_step_seconds"],
        )
        processed_computers.add(computer_id)
        rows.append(result["row"])
        incident_total += len(result["incidents"])
        non_collection_total += len(result["non_collection"])

        all_incidents.extend(result["incidents"])
        if len(all_incidents) > safe_detail_limit * 2:
            all_incidents.sort(key=lambda item: item["started_at"], reverse=True)
            del all_incidents[safe_detail_limit:]

        all_non_collection.extend(result["non_collection"])
        if len(all_non_collection) > safe_detail_limit * 2:
            all_non_collection.sort(key=lambda item: item["started_at"], reverse=True)
            del all_non_collection[safe_detail_limit:]

    if computer_map:
        sample_where = [
            "p.criado_em >= ?",
            "p.criado_em <= ?",
            "LOWER(COALESCE(p.origem, '')) IN ('continuo', 'automatico')",
        ]
        params: list[Any] = [filters["inicio"], filters["fim"]]
        extra_where, extra_params = _computer_filter_parts(filters, alias="c")
        if extra_where:
            sample_where.append(extra_where.replace(" WHERE ", "", 1))
            params.extend(extra_params)
        cursor = conn.execute(
            f"""
            SELECT
                p.id,
                p.computador_id,
                p.origem,
                p.pacotes_enviados,
                p.pacotes_recebidos,
                p.latencia_ms,
                p.falha_tipo,
                p.falha_detalhe,
                p.criado_em
            FROM ping_amostras p
            INNER JOIN computadores c ON c.id = p.computador_id
            WHERE {' AND '.join(f'({item})' for item in sample_where)}
            ORDER BY p.computador_id, p.criado_em, p.id
            """,
            params,
        )

        current_computer_id: int | None = None
        current_samples: list[Any] = []
        for sample in cursor:
            computer_id = int(sample["computador_id"])
            if computer_id not in computer_map:
                continue
            if current_computer_id is None:
                current_computer_id = computer_id
            elif computer_id != current_computer_id:
                consume_computer_samples(current_computer_id, current_samples)
                current_computer_id = computer_id
                current_samples = []
            current_samples.append(sample)

        if current_computer_id is not None:
            consume_computer_samples(current_computer_id, current_samples)

    for computer in computers:
        computer_id = int(computer["id"])
        if computer_id not in processed_computers:
            consume_computer_samples(computer_id, [])

    _sort_rows(rows, str(filters.get("ordem") or "disponibilidade_asc"))
    all_incidents.sort(key=lambda item: item["started_at"], reverse=True)
    all_non_collection.sort(key=lambda item: item["started_at"], reverse=True)
    sector_rows = _build_sector_rows(rows)

    total_online = sum(row["online_seconds"] for row in rows)
    total_offline = sum(row["offline_seconds"] for row in rows)
    total_observed = total_online + total_offline
    total_drops = sum(row["drop_count"] for row in rows)
    total_drop_seconds = sum(row["average_drop_seconds"] * row["drop_count"] for row in rows)
    longest_drop = max((row["longest_drop_seconds"] for row in rows), default=0)
    with_data = [row for row in rows if row["availability_percent"] is not None]
    worst = min(
        with_data,
        key=lambda row: (row["availability_percent"], -row["offline_seconds"], row["name"].casefold()),
        default=None,
    )

    summary = {
        "computer_count": len(rows),
        "computers_with_data": len(with_data),
        "computers_without_data": len(rows) - len(with_data),
        "availability_percent": round((total_online / total_observed) * 100.0, 2) if total_observed else None,
        "online_seconds": total_online,
        "online_duration": _format_duration(total_online),
        "offline_seconds": total_offline,
        "offline_duration": _format_duration(total_offline),
        "no_collection_seconds": sum(row["no_collection_seconds"] for row in rows),
        "no_collection_duration": _format_duration(sum(row["no_collection_seconds"] for row in rows)),
        "ping_disabled_seconds": sum(row["ping_disabled_seconds"] for row in rows),
        "ping_disabled_duration": _format_duration(sum(row["ping_disabled_seconds"] for row in rows)),
        "inactive_seconds": sum(row["inactive_seconds"] for row in rows),
        "inactive_duration": _format_duration(sum(row["inactive_seconds"] for row in rows)),
        "drop_count": total_drops,
        "average_drop_seconds": round(total_drop_seconds / total_drops, 2) if total_drops else 0,
        "average_drop_duration": _format_duration(total_drop_seconds / total_drops) if total_drops else "0s",
        "longest_drop_seconds": longest_drop,
        "longest_drop_duration": _format_duration(longest_drop),
        "worst_computer": worst["name"] if worst else "-",
    }

    return {
        "summary": summary,
        "rows": rows,
        "sectors": sector_rows,
        "incidents": all_incidents[:safe_detail_limit],
        "incidents_total": incident_total,
        "incidents_truncated": incident_total > safe_detail_limit,
        "non_collection": all_non_collection[:safe_detail_limit],
        "non_collection_total": non_collection_total,
        "non_collection_truncated": non_collection_total > safe_detail_limit,
        "calculation": calculation,
    }


def availability_report_metadata(filters: Mapping[str, Any], report: Mapping[str, Any]) -> dict[str, Any]:
    summary = report["summary"]
    return {
        "Busca": filters.get("q") or "Sem busca textual",
        "Período inicial": filters["inicio"],
        "Período final": filters["fim"],
        "Categoria": filters.get("categoria") or "Todas",
        "Setor": filters.get("setor") or "Todos",
        "Computador": next(
            (
                row["name"]
                for row in report.get("rows", [])
                if int(row.get("computer_id") or 0) == int(filters.get("computador_id") or 0)
            ),
            "Todos",
        ),
        "Criticidade": filters.get("criticidade") or "Todas",
        "Ordenação": filters.get("ordem") or "disponibilidade_asc",
        "Computadores": summary["computer_count"],
        "Computadores com dados": summary["computers_with_data"],
        "Computadores sem dados": summary["computers_without_data"],
        "Disponibilidade média": (
            f"{summary['availability_percent']:.2f}%"
            if summary["availability_percent"] is not None
            else "Sem dados suficientes"
        ),
        "Janela máxima sem coleta": f"{report['calculation']['gap_threshold_seconds']} segundos",
    }