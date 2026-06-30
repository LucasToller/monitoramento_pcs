from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Mapping

from app_core.utils import search_terms

MAX_REPORT_DAYS = 31
TIMELINE_SAMPLE_LIMIT = 240
RECENT_SAMPLE_LIMIT = 100
INCIDENT_LIMIT = 100
EXPORT_SAMPLE_LIMIT = 100000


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

    formats = (
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    )
    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt)
            if fmt == "%Y-%m-%d" and end_of_day:
                parsed = parsed.replace(hour=23, minute=59, second=59)
            return parsed
        except ValueError:
            continue
    return None


def normalize_ping_report_filters(
    values: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    current = (now or datetime.now()).replace(microsecond=0)
    default_end = current
    default_start = current - timedelta(hours=24)

    raw_start = _value(values, "inicio")
    raw_end = _value(values, "fim")
    start = _parse_datetime(raw_start) or default_start
    end = _parse_datetime(raw_end, end_of_day=True) or default_end
    notices: list[str] = []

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

    origin = _value(values, "origem").lower()
    if origin not in {"", "continuo", "automatico", "manual"}:
        origin = ""

    result = _value(values, "resultado").lower()
    if result not in {"", "sucesso", "perda"}:
        result = ""

    order = _value(values, "ordem").lower() or "perda_desc"
    allowed_orders = {
        "perda_desc",
        "latencia_desc",
        "falhas_desc",
        "nome",
        "setor",
        "amostras_desc",
    }
    if order not in allowed_orders:
        order = "perda_desc"

    return {
        "q": _value(values, "q"),
        "inicio": start.strftime("%Y-%m-%d %H:%M:%S"),
        "fim": end.strftime("%Y-%m-%d %H:%M:%S"),
        "inicio_input": start.strftime("%Y-%m-%dT%H:%M"),
        "fim_input": end.strftime("%Y-%m-%dT%H:%M"),
        "categoria": _value(values, "categoria"),
        "setor": _value(values, "setor"),
        "computador_id": computer_id,
        "origem": origin,
        "resultado": result,
        "ordem": order,
        "notice": " ".join(notices),
    }


def _filter_parts(filters: Mapping[str, Any]) -> tuple[str, list[Any]]:
    clauses = ["p.criado_em >= ?", "p.criado_em <= ?"]
    params: list[Any] = [filters["inicio"], filters["fim"]]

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

    return " WHERE " + " AND ".join(f"({clause})" for clause in clauses), params


def ping_report_options(conn) -> dict[str, list[Any]]:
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
    computers = conn.execute(
        """
        SELECT id, nome, categoria, setor, ativo, ping_ativo
        FROM computadores
        ORDER BY LOWER(COALESCE(nome, '')), id
        """
    ).fetchall()
    return {"categorias": categories, "setores": sectors, "computadores": computers}


def _round(value: Any) -> float | None:
    return round(float(value), 2) if value is not None else None


def _format_duration(seconds: float | int | None) -> str:
    total = max(0, int(seconds or 0))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h {minutes}min"
    if hours:
        return f"{hours}h {minutes}min {secs}s"
    if minutes:
        return f"{minutes}min {secs}s"
    return f"{secs}s"


def _seconds_between(start: str | None, end: str | None) -> int:
    if not start or not end:
        return 0
    try:
        start_dt = datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
        end_dt = datetime.strptime(end, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return 0
    return max(0, int((end_dt - start_dt).total_seconds()))


def _sort_rows(rows: list[dict[str, Any]], order: str) -> None:
    if order == "latencia_desc":
        rows.sort(key=lambda row: (-(row["latency_avg"] or -1), row["name"].casefold()))
    elif order == "falhas_desc":
        rows.sort(key=lambda row: (-row["incident_count"], -row["longest_loss_streak"], row["name"].casefold()))
    elif order == "nome":
        rows.sort(key=lambda row: row["name"].casefold())
    elif order == "setor":
        rows.sort(key=lambda row: (row["sector"].casefold(), row["name"].casefold()))
    elif order == "amostras_desc":
        rows.sort(key=lambda row: (-row["sample_count"], row["name"].casefold()))
    else:
        rows.sort(key=lambda row: (-row["loss_percent"], -row["lost"], row["name"].casefold()))


def _fetch_comparison_rows(conn, filters: Mapping[str, Any]) -> list[dict[str, Any]]:
    where_sql, params = _filter_parts(filters)
    aggregate_rows = conn.execute(
        f"""
        SELECT
            CASE
                WHEN p.computador_id IS NOT NULL THEN 'id:' || p.computador_id
                ELSE 'name:' || COALESCE(p.computador_nome, '')
            END AS group_key,
            p.computador_id AS computer_id,
            MAX(COALESCE(c.nome, p.computador_nome, 'Computador removido')) AS computer_name,
            MAX(COALESCE(c.categoria, 'Não informado')) AS category,
            MAX(COALESCE(c.setor, 'Não informado')) AS sector,
            MAX(COALESCE(c.celula, '')) AS location,
            COUNT(*) AS sample_count,
            COALESCE(SUM(p.pacotes_enviados), 0) AS sent,
            COALESCE(SUM(p.pacotes_recebidos), 0) AS received,
            MIN(CASE WHEN p.pacotes_recebidos > 0 THEN p.latencia_ms END) AS latency_min,
            MAX(CASE WHEN p.pacotes_recebidos > 0 THEN p.latencia_ms END) AS latency_max,
            AVG(CASE WHEN p.pacotes_recebidos > 0 THEN p.latencia_ms END) AS latency_avg,
            MIN(p.criado_em) AS first_sample,
            MAX(p.criado_em) AS last_sample
        FROM ping_amostras p
        LEFT JOIN computadores c ON c.id = p.computador_id
        {where_sql}
        GROUP BY group_key, p.computador_id
        """,
        params,
    ).fetchall()

    streak_rows = conn.execute(
        f"""
        WITH filtered AS (
            SELECT
                p.id,
                CASE
                    WHEN p.computador_id IS NOT NULL THEN 'id:' || p.computador_id
                    ELSE 'name:' || COALESCE(p.computador_nome, '')
                END AS group_key,
                CASE WHEN p.pacotes_recebidos > 0 THEN 1 ELSE 0 END AS success
            FROM ping_amostras p
            LEFT JOIN computadores c ON c.id = p.computador_id
            {where_sql}
        ), numbered AS (
            SELECT
                *,
                ROW_NUMBER() OVER (PARTITION BY group_key ORDER BY id)
                - ROW_NUMBER() OVER (PARTITION BY group_key, success ORDER BY id) AS streak_group
            FROM filtered
        ), loss_groups AS (
            SELECT group_key, COUNT(*) AS streak
            FROM numbered
            WHERE success = 0
            GROUP BY group_key, streak_group
        )
        SELECT
            group_key,
            COALESCE(MAX(streak), 0) AS longest_loss_streak,
            COUNT(*) AS incident_count
        FROM loss_groups
        GROUP BY group_key
        """,
        params,
    ).fetchall()
    streak_map = {row["group_key"]: row for row in streak_rows}

    output: list[dict[str, Any]] = []
    for row in aggregate_rows:
        sent = int(row["sent"] or 0)
        received = int(row["received"] or 0)
        lost = max(0, sent - received)
        loss_percent = round((lost / sent) * 100.0, 2) if sent else 0.0
        streak = streak_map.get(row["group_key"])
        output.append(
            {
                "group_key": row["group_key"],
                "computer_id": int(row["computer_id"]) if row["computer_id"] is not None else None,
                "name": str(row["computer_name"] or "Computador removido"),
                "category": str(row["category"] or "Não informado"),
                "sector": str(row["sector"] or "Não informado"),
                "location": str(row["location"] or ""),
                "sample_count": int(row["sample_count"] or 0),
                "sent": sent,
                "received": received,
                "lost": lost,
                "loss_percent": loss_percent,
                "availability_percent": round(100.0 - loss_percent, 2),
                "latency_min": _round(row["latency_min"]),
                "latency_max": _round(row["latency_max"]),
                "latency_avg": _round(row["latency_avg"]),
                "longest_loss_streak": int(streak["longest_loss_streak"] or 0) if streak else 0,
                "incident_count": int(streak["incident_count"] or 0) if streak else 0,
                "first_sample": row["first_sample"],
                "last_sample": row["last_sample"],
            }
        )

    _sort_rows(output, str(filters.get("ordem") or "perda_desc"))
    return output


def _fetch_incidents(conn, filters: Mapping[str, Any], *, limit: int = INCIDENT_LIMIT) -> list[dict[str, Any]]:
    where_sql, params = _filter_parts(filters)
    safe_limit = max(1, min(1000, int(limit)))
    rows = conn.execute(
        f"""
        WITH filtered AS (
            SELECT
                p.id,
                p.computador_id,
                p.computador_nome,
                p.criado_em,
                p.falha_tipo,
                p.falha_detalhe,
                CASE
                    WHEN p.computador_id IS NOT NULL THEN 'id:' || p.computador_id
                    ELSE 'name:' || COALESCE(p.computador_nome, '')
                END AS group_key,
                COALESCE(c.nome, p.computador_nome, 'Computador removido') AS computer_name,
                COALESCE(c.categoria, 'Não informado') AS category,
                COALESCE(c.setor, 'Não informado') AS sector,
                CASE WHEN p.pacotes_recebidos > 0 THEN 1 ELSE 0 END AS success
            FROM ping_amostras p
            LEFT JOIN computadores c ON c.id = p.computador_id
            {where_sql}
        ), numbered AS (
            SELECT
                *,
                ROW_NUMBER() OVER (PARTITION BY group_key ORDER BY id)
                - ROW_NUMBER() OVER (PARTITION BY group_key, success ORDER BY id) AS streak_group
            FROM filtered
        )
        SELECT
            group_key,
            MAX(computador_id) AS computer_id,
            MAX(computer_name) AS computer_name,
            MAX(category) AS category,
            MAX(sector) AS sector,
            MIN(id) AS start_id,
            MAX(id) AS end_id,
            MIN(criado_em) AS started_at,
            MAX(criado_em) AS last_loss_at,
            COUNT(*) AS lost_samples,
            MAX(COALESCE(falha_tipo, '')) AS failure_type,
            MAX(COALESCE(falha_detalhe, '')) AS failure_detail
        FROM numbered
        WHERE success = 0
        GROUP BY group_key, streak_group
        ORDER BY started_at DESC
        LIMIT ?
        """,
        [*params, safe_limit],
    ).fetchall()

    incidents: list[dict[str, Any]] = []
    for row in rows:
        computer_id = row["computer_id"]
        if computer_id is not None:
            recovery = conn.execute(
                """
                SELECT criado_em
                FROM ping_amostras
                WHERE computador_id = ? AND id > ? AND pacotes_recebidos > 0
                ORDER BY id ASC
                LIMIT 1
                """,
                (int(computer_id), int(row["end_id"])),
            ).fetchone()
        else:
            recovery = conn.execute(
                """
                SELECT criado_em
                FROM ping_amostras
                WHERE computador_id IS NULL
                  AND computador_nome = ?
                  AND id > ?
                  AND pacotes_recebidos > 0
                ORDER BY id ASC
                LIMIT 1
                """,
                (row["computer_name"], int(row["end_id"])),
            ).fetchone()

        recovered_at = recovery["criado_em"] if recovery else None
        duration_end = recovered_at or str(filters["fim"])
        duration_seconds = _seconds_between(row["started_at"], duration_end)
        incidents.append(
            {
                "computer_id": int(computer_id) if computer_id is not None else None,
                "name": row["computer_name"],
                "category": row["category"],
                "sector": row["sector"],
                "started_at": row["started_at"],
                "last_loss_at": row["last_loss_at"],
                "recovered_at": recovered_at,
                "status": "Recuperado" if recovered_at else "Sem recuperação no período",
                "lost_samples": int(row["lost_samples"] or 0),
                "duration_seconds": duration_seconds,
                "duration": _format_duration(duration_seconds),
                "failure_type": row["failure_type"] or "no_reply",
                "failure_detail": row["failure_detail"] or "Sem resposta ICMP.",
            }
        )
    return incidents


def _fetch_samples(
    conn,
    filters: Mapping[str, Any],
    *,
    group_key: str | None = None,
    limit: int = RECENT_SAMPLE_LIMIT,
    ascending: bool = False,
) -> list[dict[str, Any]]:
    where_sql, params = _filter_parts(filters)
    extra = ""
    if group_key:
        if group_key.startswith("id:"):
            try:
                computer_id = int(group_key.split(":", 1)[1])
            except ValueError:
                computer_id = 0
            extra = " AND p.computador_id = ?"
            params.append(computer_id)
        elif group_key.startswith("name:"):
            extra = " AND p.computador_id IS NULL AND p.computador_nome = ?"
            params.append(group_key.split(":", 1)[1])

    safe_limit = max(1, min(EXPORT_SAMPLE_LIMIT, int(limit)))
    order = "ASC" if ascending else "DESC"
    rows = conn.execute(
        f"""
        SELECT
            p.id,
            p.computador_id,
            COALESCE(c.nome, p.computador_nome, 'Computador removido') AS computer_name,
            COALESCE(c.categoria, 'Não informado') AS category,
            COALESCE(c.setor, 'Não informado') AS sector,
            p.endereco,
            p.origem,
            p.pacotes_enviados,
            p.pacotes_recebidos,
            p.latencia_ms,
            p.falha_tipo,
            p.falha_detalhe,
            p.criado_em
        FROM ping_amostras p
        LEFT JOIN computadores c ON c.id = p.computador_id
        {where_sql}{extra}
        ORDER BY p.id {order}
        LIMIT ?
        """,
        [*params, safe_limit],
    ).fetchall()

    output: list[dict[str, Any]] = []
    for row in rows:
        success = int(row["pacotes_recebidos"] or 0) > 0
        output.append(
            {
                "id": int(row["id"]),
                "computer_id": int(row["computador_id"]) if row["computador_id"] is not None else None,
                "name": row["computer_name"],
                "category": row["category"],
                "sector": row["sector"],
                "address": row["endereco"],
                "origin": row["origem"],
                "origin_label": {
                    "continuo": "Contínuo",
                    "automatico": "Automático",
                    "manual": "Manual",
                }.get(str(row["origem"] or "").lower(), str(row["origem"] or "Não informado")),
                "sent": int(row["pacotes_enviados"] or 0),
                "received": int(row["pacotes_recebidos"] or 0),
                "result": "Recebido" if success else "Perdido",
                "success": success,
                "latency_ms": _round(row["latencia_ms"]),
                "failure_type": row["falha_tipo"] or "",
                "failure_detail": row["falha_detalhe"] or "",
                "created_at": row["criado_em"],
            }
        )
    if not ascending:
        return output
    return output


def _build_timeline(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not samples:
        return {"samples": [], "series": [], "max_latency": None, "start": None, "end": None}

    max_latency = max((float(sample["latency_ms"] or 0) for sample in samples if sample["success"]), default=0.0)
    chart_max = max(1.0, max_latency * 1.15)
    count = len(samples)
    series: list[list[dict[str, float]]] = []
    current_series: list[dict[str, float]] = []

    for index, sample in enumerate(samples):
        x = 0.0 if count == 1 else (index / (count - 1)) * 1000.0
        sample["x"] = round(x, 2)
        if sample["success"] and sample["latency_ms"] is not None:
            latency = float(sample["latency_ms"])
            y = 200.0 - min(190.0, (latency / chart_max) * 190.0)
            point = {"x": round(x, 2), "y": round(y, 2)}
            current_series.append(point)
            sample["y"] = point["y"]
        else:
            if current_series:
                series.append(current_series)
                current_series = []
            sample["y"] = None
    if current_series:
        series.append(current_series)

    return {
        "samples": samples,
        "series": series,
        "max_latency": round(max_latency, 2),
        "start": samples[0]["created_at"],
        "end": samples[-1]["created_at"],
    }


def build_ping_report(conn, filters: Mapping[str, Any]) -> dict[str, Any]:
    rows = _fetch_comparison_rows(conn, filters)
    incidents = _fetch_incidents(conn, filters)

    sent = sum(row["sent"] for row in rows)
    received = sum(row["received"] for row in rows)
    lost = max(0, sent - received)
    loss_percent = round((lost / sent) * 100.0, 2) if sent else 0.0
    weighted_latency_sum = sum((row["latency_avg"] or 0) * row["received"] for row in rows)
    latency_avg = round(weighted_latency_sum / received, 2) if received else None
    latency_min_values = [row["latency_min"] for row in rows if row["latency_min"] is not None]
    latency_max_values = [row["latency_max"] for row in rows if row["latency_max"] is not None]
    worst = max(rows, key=lambda row: (row["loss_percent"], row["lost"], row["incident_count"]), default=None)

    timeline_target = None
    if rows:
        requested_id = int(filters.get("computador_id") or 0)
        if requested_id:
            timeline_target = next((row for row in rows if row["computer_id"] == requested_id), rows[0])
        else:
            timeline_target = worst or rows[0]

    timeline_samples: list[dict[str, Any]] = []
    recent_samples: list[dict[str, Any]] = []
    if timeline_target:
        timeline_samples = _fetch_samples(
            conn,
            filters,
            group_key=timeline_target["group_key"],
            limit=TIMELINE_SAMPLE_LIMIT,
            ascending=False,
        )
        timeline_samples.reverse()
        recent_samples = list(reversed(timeline_samples[-RECENT_SAMPLE_LIMIT:]))

    summary = {
        "computer_count": len(rows),
        "sample_count": sum(row["sample_count"] for row in rows),
        "sent": sent,
        "received": received,
        "lost": lost,
        "loss_percent": loss_percent,
        "availability_percent": round(100.0 - loss_percent, 2) if sent else 0.0,
        "latency_min": min(latency_min_values) if latency_min_values else None,
        "latency_max": max(latency_max_values) if latency_max_values else None,
        "latency_avg": latency_avg,
        "longest_loss_streak": max((row["longest_loss_streak"] for row in rows), default=0),
        "incident_count": sum(row["incident_count"] for row in rows),
        "computers_with_loss": sum(1 for row in rows if row["lost"] > 0),
        "worst_computer": worst["name"] if worst else "-",
    }

    return {
        "summary": summary,
        "rows": rows,
        "incidents": incidents,
        "timeline_target": timeline_target,
        "timeline": _build_timeline(timeline_samples),
        "recent_samples": recent_samples,
    }


def ping_report_export_samples(conn, filters: Mapping[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    samples = _fetch_samples(
        conn,
        filters,
        limit=EXPORT_SAMPLE_LIMIT,
        ascending=True,
    )
    where_sql, params = _filter_parts(filters)
    total = int(
        conn.execute(
            f"""
            SELECT COUNT(*)
            FROM ping_amostras p
            LEFT JOIN computadores c ON c.id = p.computador_id
            {where_sql}
            """,
            params,
        ).fetchone()[0]
    )
    return samples, total > len(samples)


def ping_report_metadata(filters: Mapping[str, Any], report: Mapping[str, Any]) -> dict[str, Any]:
    summary = report["summary"]
    return {
        "Busca": filters.get("q") or "Sem busca textual",
        "Período inicial": filters["inicio"],
        "Período final": filters["fim"],
        "Categoria": filters.get("categoria") or "Todas",
        "Setor": filters.get("setor") or "Todos",
        "Computador": report.get("timeline_target", {}).get("name") if filters.get("computador_id") and report.get("timeline_target") else "Todos",
        "Origem": filters.get("origem") or "Todas",
        "Resultado": filters.get("resultado") or "Todos",
        "Computadores": summary["computer_count"],
        "Amostras": summary["sample_count"],
        "Perda total": f"{summary['loss_percent']:.2f}%",
    }