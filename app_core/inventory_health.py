from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app_core.database import get_db
from app_core.events import log_event
from app_core.utils import now_str, search_terms


RULES: dict[str, dict[str, str]] = {
    "disco_baixo": {"nome": "Pouco espaço livre em disco", "severity_key": "severidade_disco"},
    "memoria_baixa": {"nome": "Memória instalada abaixo do mínimo", "severity_key": "severidade_memoria"},
    "inicializacao_lenta": {"nome": "Inicialização lenta", "severity_key": "severidade_inicializacao"},
    "tempo_ligado_excessivo": {"nome": "Tempo ligado excessivo", "severity_key": "severidade_tempo_ligado"},
    "inventario_atrasado": {"nome": "Inventário desatualizado", "severity_key": "severidade_inventario"},
    "so_fora_padrao": {"nome": "Sistema operacional fora do padrão", "severity_key": "severidade_so"},
    "dados_ausentes": {"nome": "Dados técnicos ausentes", "severity_key": "severidade_dados_ausentes"},
}

SEVERITIES = ("Baixa", "Média", "Alta", "Crítica")
INVALID_VALUES = {"", "n/d", "nd", "não informado", "nao informado", "sem dados", "none", "null", "unknown"}
REQUIRED_TECHNICAL_FIELDS = {
    "fabricante": "Fabricante",
    "modelo": "Modelo",
    "numero_serie": "Número de série",
    "sistema_operacional": "Sistema operacional",
    "processador": "Processador",
    "total_gb_ram": "Memória RAM",
    "disco_c_total_gb": "Capacidade do disco C",
    "disco_c_livre_gb": "Espaço livre do disco C",
    "tipo_armazenamento": "Tipo de armazenamento",
    "mac": "MAC",
    "placa_rede": "Placa de rede",
}


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "sim", "yes", "on"}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _present(value: Any) -> bool:
    return _text(value).casefold() not in INVALID_VALUES


def _number(value: Any) -> float | None:
    text = _text(value).replace("\xa0", " ")
    if not _present(text):
        return None
    match = re.search(r"-?\d+(?:[.,]\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", "."))
    except ValueError:
        return None


def _duration_seconds(value: Any) -> float | None:
    text = _text(value).casefold()
    if not _present(text):
        return None
    total = 0.0
    matched = False
    patterns = (
        (r"(\d+(?:[.,]\d+)?)\s*d", 86400),
        (r"(\d+(?:[.,]\d+)?)\s*h", 3600),
        (r"(\d+(?:[.,]\d+)?)\s*m", 60),
        (r"(\d+(?:[.,]\d+)?)\s*s", 1),
    )
    for pattern, multiplier in patterns:
        found = re.search(pattern, text)
        if found:
            matched = True
            total += float(found.group(1).replace(",", ".")) * multiplier
    if matched:
        return total
    if re.fullmatch(r"\d{1,3}:\d{2}:\d{2}", text):
        hours, minutes, seconds = [int(part) for part in text.split(":")]
        return hours * 3600 + minutes * 60 + seconds
    return _number(text)


def _parse_datetime(value: Any) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def _normalize_allowed_os(value: Any) -> list[str]:
    if isinstance(value, list):
        items = value
    else:
        text = _text(value)
        try:
            parsed = json.loads(text) if text.startswith("[") else None
        except json.JSONDecodeError:
            parsed = None
        items = parsed if isinstance(parsed, list) else re.split(r"[;\n,]+", text)
    return [str(item).strip() for item in items if str(item).strip()]


def _settings_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    for key in (
        "ativo",
        "regra_disco_ativo",
        "regra_memoria_ativo",
        "regra_inicializacao_ativo",
        "regra_tempo_ligado_ativo",
        "regra_inventario_ativo",
        "regra_so_ativo",
        "regra_dados_ausentes_ativo",
    ):
        data[key] = bool(data.get(key))
    data["sistemas_permitidos_lista"] = _normalize_allowed_os(data.get("sistemas_permitidos"))
    data["sistemas_permitidos_texto"] = "\n".join(data["sistemas_permitidos_lista"])
    return data


def get_inventory_health_settings() -> dict[str, Any]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM inventario_saude_configuracao WHERE id = 1").fetchone()
    if row is None:
        raise RuntimeError("A configuração de saúde técnica não foi inicializada.")
    return _settings_row(row)


def save_inventory_health_settings(values: dict[str, Any], user_id: int | None) -> None:
    def number(name: str, minimum: float, maximum: float) -> float:
        try:
            value = float(str(values.get(name, "")).replace(",", "."))
        except ValueError as exc:
            raise ValueError(f"Valor inválido para {name}.") from exc
        if not minimum <= value <= maximum:
            raise ValueError(f"{name} deve estar entre {minimum:g} e {maximum:g}.")
        return value

    def integer(name: str, minimum: int, maximum: int) -> int:
        try:
            value = int(values.get(name, ""))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Valor inválido para {name}.") from exc
        if not minimum <= value <= maximum:
            raise ValueError(f"{name} deve estar entre {minimum} e {maximum}.")
        return value

    severities: dict[str, str] = {}
    for key in (
        "severidade_disco",
        "severidade_memoria",
        "severidade_inicializacao",
        "severidade_tempo_ligado",
        "severidade_inventario",
        "severidade_so",
        "severidade_dados_ausentes",
    ):
        severity = _text(values.get(key))
        if severity not in SEVERITIES:
            raise ValueError("Severidade inválida na configuração de saúde técnica.")
        severities[key] = severity

    allowed_os = _normalize_allowed_os(values.get("sistemas_permitidos"))
    with get_db() as conn:
        conn.execute(
            """
            UPDATE inventario_saude_configuracao
               SET ativo = ?, regra_disco_ativo = ?, disco_livre_min_gb = ?, disco_livre_min_pct = ?, severidade_disco = ?,
                   regra_memoria_ativo = ?, memoria_min_gb = ?, severidade_memoria = ?,
                   regra_inicializacao_ativo = ?, inicializacao_max_segundos = ?, severidade_inicializacao = ?,
                   regra_tempo_ligado_ativo = ?, tempo_ligado_max_dias = ?, severidade_tempo_ligado = ?,
                   regra_inventario_ativo = ?, inventario_max_dias = ?, severidade_inventario = ?,
                   regra_so_ativo = ?, sistemas_permitidos = ?, severidade_so = ?,
                   regra_dados_ausentes_ativo = ?, severidade_dados_ausentes = ?,
                   atualizado_em = ?, atualizado_por = ?
             WHERE id = 1
            """,
            (
                1 if _bool(values.get("ativo")) else 0,
                1 if _bool(values.get("regra_disco_ativo")) else 0,
                number("disco_livre_min_gb", 0, 10000),
                number("disco_livre_min_pct", 0, 100),
                severities["severidade_disco"],
                1 if _bool(values.get("regra_memoria_ativo")) else 0,
                number("memoria_min_gb", 0, 4096),
                severities["severidade_memoria"],
                1 if _bool(values.get("regra_inicializacao_ativo")) else 0,
                integer("inicializacao_max_segundos", 1, 86400),
                severities["severidade_inicializacao"],
                1 if _bool(values.get("regra_tempo_ligado_ativo")) else 0,
                integer("tempo_ligado_max_dias", 1, 3650),
                severities["severidade_tempo_ligado"],
                1 if _bool(values.get("regra_inventario_ativo")) else 0,
                integer("inventario_max_dias", 1, 3650),
                severities["severidade_inventario"],
                1 if _bool(values.get("regra_so_ativo")) else 0,
                json.dumps(allowed_os, ensure_ascii=False),
                severities["severidade_so"],
                1 if _bool(values.get("regra_dados_ausentes_ativo")) else 0,
                severities["severidade_dados_ausentes"],
                now_str(),
                user_id,
            ),
        )
        conn.commit()


def _problem(
    rule_key: str,
    settings: dict[str, Any],
    *,
    found: str,
    numeric: float | None,
    limit: str,
    explanation: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rule = RULES[rule_key]
    return {
        "regra_chave": rule_key,
        "regra_nome": rule["nome"],
        "severidade": settings[rule["severity_key"]],
        "valor_encontrado": found,
        "valor_numerico": numeric,
        "limite_aplicado": limit,
        "explicacao": explanation,
        "detalhes": details or {},
    }


def evaluate_computer_health(pc: sqlite3.Row | dict[str, Any], settings: dict[str, Any], now: datetime | None = None) -> list[dict[str, Any]]:
    if not settings.get("ativo"):
        return []
    now = now or datetime.now()
    problems: list[dict[str, Any]] = []

    total_disk = _number(pc["disco_c_total_gb"])
    free_disk = _number(pc["disco_c_livre_gb"])
    if settings.get("regra_disco_ativo") and total_disk is not None and total_disk > 0 and free_disk is not None:
        free_pct = max(0.0, min(100.0, free_disk / total_disk * 100))
        min_gb = float(settings["disco_livre_min_gb"])
        min_pct = float(settings["disco_livre_min_pct"])
        if free_disk < min_gb or free_pct < min_pct:
            problems.append(
                _problem(
                    "disco_baixo",
                    settings,
                    found=f"{free_disk:.1f} GB livres ({free_pct:.1f}%)",
                    numeric=free_pct,
                    limit=f"mínimo {min_gb:g} GB e {min_pct:g}%",
                    explanation="O disco C está abaixo de pelo menos um dos limites configurados.",
                    details={"total_gb": total_disk, "livre_gb": free_disk, "livre_pct": round(free_pct, 2)},
                )
            )

    ram = _number(pc["total_gb_ram"])
    if settings.get("regra_memoria_ativo") and ram is not None and ram < float(settings["memoria_min_gb"]):
        problems.append(
            _problem(
                "memoria_baixa",
                settings,
                found=f"{ram:g} GB",
                numeric=ram,
                limit=f"mínimo {float(settings['memoria_min_gb']):g} GB",
                explanation="A memória instalada está abaixo do mínimo definido pela TI.",
            )
        )

    boot_seconds = _duration_seconds(pc["tempo_inicializacao"])
    if settings.get("regra_inicializacao_ativo") and boot_seconds is not None and boot_seconds > int(settings["inicializacao_max_segundos"]):
        problems.append(
            _problem(
                "inicializacao_lenta",
                settings,
                found=f"{boot_seconds:.0f} s",
                numeric=boot_seconds,
                limit=f"máximo {int(settings['inicializacao_max_segundos'])} s",
                explanation="O último tempo de inicialização coletado ultrapassou o limite configurado.",
            )
        )

    uptime_seconds = _duration_seconds(pc["tempo_total_ligado"])
    max_uptime_days = int(settings["tempo_ligado_max_dias"])
    if settings.get("regra_tempo_ligado_ativo") and uptime_seconds is not None and uptime_seconds > max_uptime_days * 86400:
        uptime_days = uptime_seconds / 86400
        problems.append(
            _problem(
                "tempo_ligado_excessivo",
                settings,
                found=f"{uptime_days:.1f} dias",
                numeric=uptime_days,
                limit=f"máximo {max_uptime_days} dias",
                explanation="O computador permanece ligado há mais tempo que o limite recomendado sem reinicialização.",
            )
        )

    inventory_at = _parse_datetime(pc["ultima_importacao_inventario"])
    max_inventory_days = int(settings["inventario_max_dias"])
    if settings.get("regra_inventario_ativo"):
        age_days = (now - inventory_at).total_seconds() / 86400 if inventory_at else None
        if inventory_at is None or age_days is None or age_days > max_inventory_days:
            found = "Nunca coletado" if inventory_at is None else f"{age_days:.1f} dias desde a coleta"
            problems.append(
                _problem(
                    "inventario_atrasado",
                    settings,
                    found=found,
                    numeric=age_days,
                    limit=f"máximo {max_inventory_days} dias",
                    explanation="O inventário técnico está ausente ou não foi atualizado dentro do período esperado.",
                )
            )

    allowed_os = settings.get("sistemas_permitidos_lista", [])
    current_os = _text(pc["sistema_operacional"])
    if settings.get("regra_so_ativo") and allowed_os and _present(current_os):
        normalized = current_os.casefold()
        if not any(pattern.casefold() in normalized for pattern in allowed_os):
            problems.append(
                _problem(
                    "so_fora_padrao",
                    settings,
                    found=current_os,
                    numeric=None,
                    limit="; ".join(allowed_os),
                    explanation="O sistema operacional coletado não corresponde aos padrões permitidos.",
                )
            )

    if settings.get("regra_dados_ausentes_ativo"):
        missing = [label for field, label in REQUIRED_TECHNICAL_FIELDS.items() if not _present(pc[field])]
        if missing:
            problems.append(
                _problem(
                    "dados_ausentes",
                    settings,
                    found=f"{len(missing)} campo(s) ausente(s)",
                    numeric=float(len(missing)),
                    limit="Todos os campos essenciais preenchidos",
                    explanation="Dados técnicos essenciais não foram coletados: " + ", ".join(missing) + ".",
                    details={"campos_ausentes": missing},
                )
            )
    return problems


def evaluate_inventory_health(execution_id: int | None = None) -> dict[str, int]:
    settings = get_inventory_health_settings()
    result = {"abertas": 0, "atualizadas": 0, "resolvidas": 0, "computadores": 0}
    now = now_str()
    now_dt = datetime.now()
    with get_db() as conn:
        computers = conn.execute("SELECT * FROM computadores WHERE ativo = 1 ORDER BY id").fetchall()
        detected_keys: set[tuple[int, str]] = set()
        for pc in computers:
            result["computadores"] += 1
            for problem in evaluate_computer_health(pc, settings, now_dt):
                key = (int(pc["id"]), problem["regra_chave"])
                detected_keys.add(key)
                existing = conn.execute(
                    """
                    SELECT * FROM inventario_saude_ocorrencias
                    WHERE computador_id = ? AND regra_chave = ? AND estado = 'aberta'
                    ORDER BY id DESC LIMIT 1
                    """,
                    key,
                ).fetchone()
                payload = (
                    problem["regra_nome"],
                    problem["severidade"],
                    problem["valor_encontrado"],
                    problem["valor_numerico"],
                    problem["limite_aplicado"],
                    problem["explicacao"],
                    now,
                    execution_id,
                    json.dumps(problem["detalhes"], ensure_ascii=False),
                    now,
                )
                if existing:
                    conn.execute(
                        """
                        UPDATE inventario_saude_ocorrencias
                           SET regra_nome = ?, severidade = ?, valor_encontrado = ?, valor_numerico = ?,
                               limite_aplicado = ?, explicacao = ?, ultima_deteccao_em = ?,
                               ultima_execucao_id = ?, detalhes = ?, atualizado_em = ?
                         WHERE id = ?
                        """,
                        (*payload, existing["id"]),
                    )
                    result["atualizadas"] += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO inventario_saude_ocorrencias (
                            computador_id, computador_nome, regra_chave, regra_nome, severidade, estado,
                            valor_encontrado, valor_numerico, limite_aplicado, explicacao,
                            primeira_deteccao_em, ultima_deteccao_em, ultima_execucao_id, detalhes,
                            criado_em, atualizado_em
                        ) VALUES (?, ?, ?, ?, ?, 'aberta', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            pc["id"], pc["nome"], problem["regra_chave"], problem["regra_nome"],
                            problem["severidade"], problem["valor_encontrado"], problem["valor_numerico"],
                            problem["limite_aplicado"], problem["explicacao"], now, now, execution_id,
                            json.dumps(problem["detalhes"], ensure_ascii=False), now, now,
                        ),
                    )
                    result["abertas"] += 1

        open_rows = conn.execute(
            "SELECT id, computador_id, regra_chave FROM inventario_saude_ocorrencias WHERE estado = 'aberta'"
        ).fetchall()
        for occurrence in open_rows:
            key = (int(occurrence["computador_id"]), str(occurrence["regra_chave"]))
            if key not in detected_keys:
                conn.execute(
                    """
                    UPDATE inventario_saude_ocorrencias
                       SET estado = 'resolvida', resolvido_em = ?, atualizado_em = ?
                     WHERE id = ?
                    """,
                    (now, now, occurrence["id"]),
                )
                result["resolvidas"] += 1
        conn.commit()
    return result


def health_summary() -> dict[str, Any]:
    with get_db() as conn:
        status_rows = conn.execute(
            "SELECT estado, COUNT(*) AS total FROM inventario_saude_ocorrencias GROUP BY estado"
        ).fetchall()
        severity_rows = conn.execute(
            "SELECT severidade, COUNT(*) AS total FROM inventario_saude_ocorrencias WHERE estado = 'aberta' GROUP BY severidade"
        ).fetchall()
        rule_rows = conn.execute(
            "SELECT regra_chave, COUNT(*) AS total FROM inventario_saude_ocorrencias WHERE estado = 'aberta' GROUP BY regra_chave"
        ).fetchall()
        pending_changes = conn.execute(
            "SELECT COUNT(*) AS total FROM inventario_alteracoes_pendentes WHERE status = 'pendente'"
        ).fetchone()["total"]
        failed_runs = conn.execute(
            """
            SELECT COUNT(*) AS total FROM inventario_execucoes
            WHERE status IN ('falha', 'parcial', 'interrompida')
              AND solicitado_em >= ?
            """,
            ((datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"),),
        ).fetchone()["total"]
    summary: dict[str, Any] = {"aberta": 0, "resolvida": 0, "pendentes_aprovacao": int(pending_changes or 0), "execucoes_com_aviso_7d": int(failed_runs or 0)}
    for row in status_rows:
        summary[str(row["estado"])] = int(row["total"] or 0)
    summary["severidades"] = {str(row["severidade"]): int(row["total"] or 0) for row in severity_rows}
    summary["regras"] = {str(row["regra_chave"]): int(row["total"] or 0) for row in rule_rows}
    summary["alta_critica"] = summary["severidades"].get("Alta", 0) + summary["severidades"].get("Crítica", 0)
    return summary


def health_filter_options() -> dict[str, list[str]]:
    with get_db() as conn:
        categories = [row[0] for row in conn.execute("SELECT DISTINCT categoria FROM computadores WHERE TRIM(COALESCE(categoria,'')) <> '' ORDER BY categoria")]
        sectors = [row[0] for row in conn.execute("SELECT DISTINCT setor FROM computadores WHERE TRIM(COALESCE(setor,'')) <> '' ORDER BY setor")]
        criticalities = [row[0] for row in conn.execute("SELECT DISTINCT criticidade FROM computadores WHERE TRIM(COALESCE(criticidade,'')) <> '' ORDER BY criticidade")]
    return {"categorias": categories, "setores": sectors, "criticidades": criticalities}


def normalize_health_filters(values: Any) -> dict[str, str]:
    data = values.to_dict(flat=True) if hasattr(values, "to_dict") else dict(values or {})
    state = _text(data.get("estado") or "aberta").lower()
    if state not in {"aberta", "resolvida", "todos"}:
        state = "aberta"
    severity = _text(data.get("severidade"))
    if severity and severity not in (*SEVERITIES, "alta_critica"):
        severity = ""
    rule = _text(data.get("regra"))
    if rule and rule not in RULES:
        rule = ""
    return {
        "busca": _text(data.get("busca")),
        "estado": state,
        "severidade": severity,
        "regra": rule,
        "categoria": _text(data.get("categoria")),
        "setor": _text(data.get("setor")),
        "criticidade": _text(data.get("criticidade")),
    }


def list_health_occurrences(filters: dict[str, str], limit: int = 1000) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if filters.get("estado") != "todos":
        clauses.append("o.estado = ?")
        params.append(filters.get("estado") or "aberta")
    if filters.get("severidade") == "alta_critica":
        clauses.append("o.severidade IN ('Alta', 'Crítica')")
    elif filters.get("severidade"):
        clauses.append("o.severidade = ?")
        params.append(filters["severidade"])

    for column, key in (
        ("o.regra_chave", "regra"),
        ("c.categoria", "categoria"),
        ("c.setor", "setor"),
        ("c.criticidade", "criticidade"),
    ):
        if filters.get(key):
            clauses.append(f"{column} = ?")
            params.append(filters[key])
    for term in search_terms(filters.get("busca")):
        clauses.append(
            """
            NORMALIZE_SEARCH(
                COALESCE(o.computador_nome, '') || ' ' || COALESCE(c.host, '') || ' ' ||
                COALESCE(c.ip, '') || ' ' || COALESCE(o.regra_nome, '') || ' ' ||
                COALESCE(o.valor_encontrado, '') || ' ' || COALESCE(o.explicacao, '')
            ) LIKE ?
            """
        )
        params.append(f"%{term}%")
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    severity_order = "CASE o.severidade WHEN 'Crítica' THEN 0 WHEN 'Alta' THEN 1 WHEN 'Média' THEN 2 ELSE 3 END"
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT o.*, c.nome AS computador_nome_atual, c.host, c.ip, c.categoria, c.setor, c.criticidade
            FROM inventario_saude_ocorrencias o
            JOIN computadores c ON c.id = o.computador_id
            {where}
            ORDER BY CASE WHEN o.estado = 'aberta' THEN 0 ELSE 1 END,
                     {severity_order}, o.ultima_deteccao_em DESC, o.id DESC
            LIMIT ?
            """,
            (*params, max(1, min(int(limit), 5000))),
        ).fetchall()
    return [dict(row) for row in rows]


def health_distribution() -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    with get_db() as conn:
        for key, column in (("setores", "c.setor"), ("categorias", "c.categoria"), ("criticidades", "c.criticidade")):
            rows = conn.execute(
                f"""
                SELECT COALESCE(NULLIF(TRIM({column}), ''), 'Não informado') AS nome, COUNT(*) AS total
                FROM inventario_saude_ocorrencias o
                JOIN computadores c ON c.id = o.computador_id
                WHERE o.estado = 'aberta'
                GROUP BY nome
                ORDER BY total DESC, nome
                LIMIT 8
                """
            ).fetchall()
            result[key] = [dict(row) for row in rows]
    return result


def health_trend(days: int = 14) -> list[dict[str, Any]]:
    days = max(1, min(days, 90))
    start = (datetime.now().date() - timedelta(days=days - 1))
    with get_db() as conn:
        opened = conn.execute(
            """
            SELECT SUBSTR(primeira_deteccao_em, 1, 10) AS dia, COUNT(*) AS total
            FROM inventario_saude_ocorrencias
            WHERE primeira_deteccao_em >= ?
            GROUP BY dia
            """,
            (start.strftime("%Y-%m-%d"),),
        ).fetchall()
        resolved = conn.execute(
            """
            SELECT SUBSTR(resolvido_em, 1, 10) AS dia, COUNT(*) AS total
            FROM inventario_saude_ocorrencias
            WHERE resolvido_em IS NOT NULL AND resolvido_em >= ?
            GROUP BY dia
            """,
            (start.strftime("%Y-%m-%d"),),
        ).fetchall()
    opened_map = {row["dia"]: int(row["total"] or 0) for row in opened}
    resolved_map = {row["dia"]: int(row["total"] or 0) for row in resolved}
    output = []
    for offset in range(days):
        date = start + timedelta(days=offset)
        key = date.strftime("%Y-%m-%d")
        output.append({"dia": key, "rotulo": date.strftime("%d/%m"), "novas": opened_map.get(key, 0), "resolvidas": resolved_map.get(key, 0)})
    return output


def recent_collection_failures(limit: int = 20) -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT i.*, e.solicitado_em, e.origem, e.id AS execucao_id
            FROM inventario_execucao_itens i
            JOIN inventario_execucoes e ON e.id = i.execucao_id
            WHERE i.status = 'falha'
            ORDER BY COALESCE(i.finalizado_em, e.solicitado_em) DESC, i.id DESC
            LIMIT ?
            """,
            (max(1, min(limit, 100)),),
        ).fetchall()
    return [dict(row) for row in rows]


def resolve_health_occurrences(
    occurrence_ids: Iterable[int | str],
    *,
    user_id: int | None,
    username: str | None,
) -> int:
    ids = sorted({int(value) for value in occurrence_ids if str(value).isdigit() and int(value) > 0})
    if not ids:
        raise ValueError("Selecione pelo menos uma ocorrência.")
    placeholders = ",".join("?" for _ in ids)
    now = now_str()
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT * FROM inventario_saude_ocorrencias WHERE id IN ({placeholders}) AND estado = 'aberta'",
            ids,
        ).fetchall()
        for row in rows:
            conn.execute(
                """
                UPDATE inventario_saude_ocorrencias
                   SET estado = 'resolvida', resolvido_em = ?, resolvido_por = ?, atualizado_em = ?
                 WHERE id = ? AND estado = 'aberta'
                """,
                (now, user_id, now, row["id"]),
            )
            log_event(
                conn,
                int(row["computador_id"]),
                row["computador_nome"],
                "inventario_saude",
                f"Ocorrência marcada como resolvida manualmente: {row['regra_nome']}.",
                usuario_id=user_id,
                usuario_username=username,
            )
        conn.commit()
    return len(rows)


def make_health_csv(rows: list[dict[str, Any]]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow([
        "Computador", "Host", "IP", "Categoria", "Setor", "Criticidade",
        "Regra", "Severidade", "Estado", "Valor encontrado", "Limite",
        "Primeira detecção", "Última detecção", "Resolvido em", "Explicação",
    ])
    for row in rows:
        writer.writerow([
            row.get("computador_nome_atual") or row.get("computador_nome"), row.get("host"), row.get("ip"),
            row.get("categoria"), row.get("setor"), row.get("criticidade"), row.get("regra_nome"),
            row.get("severidade"), row.get("estado"), row.get("valor_encontrado"), row.get("limite_aplicado"),
            row.get("primeira_deteccao_em"), row.get("ultima_deteccao_em"), row.get("resolvido_em"), row.get("explicacao"),
        ])
    return ("\ufeff" + output.getvalue()).encode("utf-8")


def make_health_xlsx(rows: list[dict[str, Any]], filters: dict[str, str]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Saude_Tecnica"
    headers = [
        "Computador", "Host", "IP", "Categoria", "Setor", "Criticidade",
        "Regra", "Severidade", "Estado", "Valor encontrado", "Limite",
        "Primeira detecção", "Última detecção", "Resolvido em", "Explicação",
    ]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9EAF7")
    for row in rows:
        ws.append([
            row.get("computador_nome_atual") or row.get("computador_nome"), row.get("host"), row.get("ip"),
            row.get("categoria"), row.get("setor"), row.get("criticidade"), row.get("regra_nome"),
            row.get("severidade"), row.get("estado"), row.get("valor_encontrado"), row.get("limite_aplicado"),
            row.get("primeira_deteccao_em"), row.get("ultima_deteccao_em"), row.get("resolvido_em"), row.get("explicacao"),
        ])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    widths = [28, 18, 16, 18, 22, 14, 34, 12, 12, 24, 24, 20, 20, 20, 70]
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + index) if index <= 26 else "A"].width = width

    meta = wb.create_sheet("Filtros")
    meta.append(["Filtro", "Valor"])
    for key, value in filters.items():
        meta.append([key, value or "Todos"])
    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()
