import socket
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

from flask import request, url_for

from app_core.config import (
    CHECK_INTERVAL_SECONDS,
    PING_HISTORY_INTERVAL_SECONDS,
    PING_HISTORY_MAX_WORKERS,
    PING_HISTORY_PURGE_INTERVAL_SECONDS,
    PING_TIMEOUT_MS,
    TCP_TIMEOUT_SECONDS,
    WALLBOARD_ROTATION_SECONDS,
)
from app_core.database import get_db
from app_core.events import log_event, log_file
from app_core.operational_settings import get_operational_values
from app_core.ping_history import execute_ping, purge_ping_samples, save_ping_sample
from app_core.runtime_health import (
    mark_monitor_cycle_finished,
    mark_monitor_cycle_started,
    mark_monitor_cycle_targets,
)
from app_core.utils import matches_search_text, normalize_search_text, now_str


def tcp_check(host: str, port: int, timeout: float = TCP_TIMEOUT_SECONDS) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ping_check(host: str, timeout_ms: int = PING_TIMEOUT_MS) -> bool:
    """Compatibilidade com chamadas antigas que precisam apenas de online/offline."""
    return execute_ping(host, timeout_ms).success


def status_info(status: str, vnc_status: str, ativo: int = 1, ping_ativo: int = 1) -> dict:
    if not ativo:
        return {"code": "disabled", "label": "Desativado", "severity": "disabled", "vnc_ready": False}
    if not ping_ativo or status == "nao_monitorado" or vnc_status == "nao_monitorado":
        return {
            "code": "ping_disabled",
            "label": "Ping desativado",
            "severity": "disabled",
            "vnc_ready": False,
        }
    if status == "online" and vnc_status == "ok":
        return {"code": "online_vnc_ok", "label": "Online / VNC OK", "severity": "ok", "vnc_ready": True}
    if status == "online" and vnc_status != "ok":
        return {"code": "online_vnc_fail", "label": "Online / VNC indisponível", "severity": "warning", "vnc_ready": False}
    if status == "offline":
        return {"code": "offline", "label": "Offline", "severity": "critical", "vnc_ready": False}
    return {"code": "unknown", "label": "Sem check ainda", "severity": "unknown", "vnc_ready": False}


def access_mode_label(modo_acesso):
    modo = (modo_acesso or "auto").strip().lower()

    labels = {
        "auto": "Automático",
        "host": "Host/Nome do PC",
        "ip": "IP",
    }

    return labels.get(modo, "Automático")


def target_address(pc) -> str:
    try:
        host = (pc["host"] or "").strip()
        ip = (pc["ip"] or "").strip()
        modo_acesso = ((pc["modo_acesso"] if "modo_acesso" in pc.keys() else "auto") or "auto").strip().lower()
    except Exception:
        host = (pc.get("host") or "").strip()
        ip = (pc.get("ip") or "").strip()
        modo_acesso = (pc.get("modo_acesso") or "auto").strip().lower()

    if modo_acesso == "ip":
        return ip
    if modo_acesso == "host":
        return host
    return host or ip


def check_computer(
    pc_id: int,
    ping_timeout_ms: int | None = None,
    tcp_timeout_seconds: float | None = None,
    *,
    sample_origin: str = "automatico",
    record_ping_sample: bool = True,
    history_enabled: bool | None = None,
    force_check: bool = False,
) -> Optional[sqlite3.Row]:
    with get_db() as conn:
        if ping_timeout_ms is None or tcp_timeout_seconds is None:
            runtime_settings = get_operational_values(
                conn,
                ["PING_TIMEOUT_MS", "TCP_TIMEOUT_SECONDS", "PING_HISTORY_ENABLED"],
            )
            ping_timeout_ms = int(runtime_settings["PING_TIMEOUT_MS"])
            tcp_timeout_seconds = float(runtime_settings["TCP_TIMEOUT_SECONDS"])
            if history_enabled is None:
                history_enabled = bool(runtime_settings["PING_HISTORY_ENABLED"])
        elif history_enabled is None:
            history_enabled = bool(
                get_operational_values(conn, ["PING_HISTORY_ENABLED"])["PING_HISTORY_ENABLED"]
            )
        pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
        if not pc:
            return None
        if not pc["ativo"]:
            conn.execute(
                """
                UPDATE computadores
                SET status = 'desativado', vnc_status = 'desativado', ultimo_check = ?, atualizado_em = ?
                WHERE id = ?
                """,
                (now_str(), now_str(), pc_id),
            )
            conn.commit()
            return conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()

        ping_enabled = bool(pc["ping_ativo"]) if "ping_ativo" in pc.keys() else True
        if not ping_enabled and not force_check:
            current_time = now_str()
            conn.execute(
                """
                UPDATE computadores
                SET status = 'nao_monitorado', vnc_status = 'nao_monitorado', atualizado_em = ?
                WHERE id = ?
                """,
                (current_time, pc_id),
            )
            conn.commit()
            return conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()

        previous_status = pc["status"]
        previous_vnc_status = pc["vnc_status"]
        target = target_address(pc)
        ping_result = execute_ping(target, int(ping_timeout_ms))
        online = ping_result.success
        vnc_ok = (
            tcp_check(target, int(pc["porta_vnc"]), float(tcp_timeout_seconds))
            if online and target
            else False
        )
        new_status = "online" if online else "offline"
        new_vnc_status = "ok" if vnc_ok else "indisponivel"
        current_time = now_str()

        if online:
            conn.execute(
                """
                UPDATE computadores
                SET status = ?, vnc_status = ?, ultimo_check = ?, ultimo_online = ?, atualizado_em = ?
                WHERE id = ?
                """,
                (new_status, new_vnc_status, current_time, current_time, current_time, pc_id),
            )
        else:
            conn.execute(
                """
                UPDATE computadores
                SET status = ?, vnc_status = ?, ultimo_check = ?, atualizado_em = ?
                WHERE id = ?
                """,
                (new_status, new_vnc_status, current_time, current_time, pc_id),
            )

        if record_ping_sample and history_enabled:
            save_ping_sample(
                conn,
                computer_id=pc_id,
                computer_name=pc["nome"],
                address=target,
                origin=sample_origin,
                result=ping_result,
                created_at=current_time,
            )

        if previous_status != new_status:
            log_event(conn, pc_id, pc["nome"], "status", f"Status alterado de {previous_status} para {new_status}.", previous_status, new_status)
        if previous_vnc_status != new_vnc_status:
            log_event(conn, pc_id, pc["nome"], "vnc", f"VNC alterado de {previous_vnc_status} para {new_vnc_status}.", previous_vnc_status, new_vnc_status)
        conn.commit()
        return conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()


def _ping_history_target(pc) -> dict:
    return {
        "id": int(pc["id"]),
        "name": pc["nome"] or "",
        "address": target_address(pc),
    }


def _execute_history_ping(target: dict, timeout_ms: int) -> tuple[dict, object]:
    return target, execute_ping(target["address"], timeout_ms)


def ping_history_loop() -> None:
    """Coleta amostras de ping continuamente, separada do ciclo de status.

    O ciclo principal continua responsável por atualizar online/offline e VNC.
    Esta rotina executa somente o ICMP e grava todas as respostas em uma única
    transação por rodada, evitando uma conexão SQLite por computador. O limite
    de paralelismo é independente do ciclo de status e o intervalo configurado
    é aplicado depois de cada rodada completa, preservando recursos para o
    Wallboard mesmo quando a rodada demora mais que o intervalo.
    """

    last_ping_purge = 0.0
    last_slow_round_log = 0.0

    while True:
        round_started = time.monotonic()
        interval_seconds = PING_HISTORY_INTERVAL_SECONDS

        try:
            with get_db() as conn:
                runtime_settings = get_operational_values(
                    conn,
                    [
                        "PING_HISTORY_ENABLED",
                        "PING_HISTORY_INTERVAL_SECONDS",
                        "PING_TIMEOUT_MS",
                        "PING_HISTORY_MAX_WORKERS",
                        "PING_HISTORY_RETENTION_DAYS",
                        "PING_HISTORY_MAX_ROWS",
                    ],
                )
                targets = [
                    _ping_history_target(row)
                    for row in conn.execute(
                        """
                        SELECT id, nome, host, ip, modo_acesso
                        FROM computadores
                        WHERE ativo = 1 AND COALESCE(ping_ativo, 1) = 1
                        ORDER BY id
                        """
                    ).fetchall()
                ]

            history_enabled = bool(runtime_settings["PING_HISTORY_ENABLED"])
            interval_seconds = max(2, int(runtime_settings["PING_HISTORY_INTERVAL_SECONDS"]))

            if history_enabled and targets:
                timeout_ms = int(runtime_settings["PING_TIMEOUT_MS"])
                max_workers = max(1, int(runtime_settings["PING_HISTORY_MAX_WORKERS"]))
                workers = min(max_workers, len(targets))
                samples = []

                with ThreadPoolExecutor(max_workers=workers) as executor:
                    futures = {
                        executor.submit(_execute_history_ping, target, timeout_ms): target
                        for target in targets
                    }
                    for future in as_completed(futures):
                        target = futures[future]
                        try:
                            samples.append(future.result())
                        except Exception as exc:
                            log_file(
                                f"ERRO HISTÓRICO PING PC {target['id']}: {exc}",
                                "monitor.log",
                            )

                if samples:
                    created_at = now_str()
                    with get_db() as conn:
                        for target, result in samples:
                            save_ping_sample(
                                conn,
                                computer_id=target["id"],
                                computer_name=target["name"],
                                address=target["address"],
                                origin="continuo",
                                result=result,
                                created_at=created_at,
                            )
                        conn.commit()

            purge_interval = max(300, int(PING_HISTORY_PURGE_INTERVAL_SECONDS))
            now_monotonic = time.monotonic()
            if now_monotonic - last_ping_purge >= purge_interval:
                with get_db() as conn:
                    removed = purge_ping_samples(
                        conn,
                        retention_days=int(runtime_settings["PING_HISTORY_RETENTION_DAYS"]),
                        max_rows=int(runtime_settings["PING_HISTORY_MAX_ROWS"]),
                    )
                    conn.commit()
                last_ping_purge = now_monotonic
                if removed:
                    log_file(
                        f"HISTÓRICO PING: {removed} amostra(s) antiga(s) removida(s).",
                        "monitor.log",
                    )
        except Exception as exc:
            log_file(f"ERRO COLETA CONTÍNUA DE PING: {exc}", "monitor.log")

        # O intervalo é uma pausa real após a rodada. Antes, quando os 119 PCs
        # levavam mais que os dois segundos configurados, a próxima rodada era
        # iniciada imediatamente e a coleta ocupava o servidor sem folga.
        elapsed = time.monotonic() - round_started
        now_monotonic = time.monotonic()
        if elapsed > interval_seconds and now_monotonic - last_slow_round_log >= 300:
            log_file(
                "HISTÓRICO PING: rodada concluída em "
                f"{elapsed:.2f}s; aguardando {interval_seconds}s antes da próxima.",
                "monitor.log",
            )
            last_slow_round_log = now_monotonic
        time.sleep(interval_seconds)


def monitor_loop() -> None:
    """Executa o monitoramento contínuo dos estados dos PCs ativos.

    O histórico detalhado de ping é coletado por ``ping_history_loop`` em um
    intervalo independente. Este ciclo permanece responsável por status, porta
    VNC e eventos, evitando duplicar amostras automáticas no banco.
    """

    while True:
        start_time = time.monotonic()
        interval_seconds = CHECK_INTERVAL_SECONDS
        checked_count = 0
        error_count = 0
        cycle_error = None
        mark_monitor_cycle_started()

        try:
            with get_db() as conn:
                runtime_settings = get_operational_values(
                    conn,
                    [
                        "CHECK_INTERVAL_SECONDS",
                        "PING_TIMEOUT_MS",
                        "TCP_TIMEOUT_SECONDS",
                        "MONITOR_MAX_WORKERS",
                    ],
                )
                ids = [
                    row["id"]
                    for row in conn.execute(
                        "SELECT id FROM computadores WHERE ativo = 1 AND COALESCE(ping_ativo, 1) = 1 ORDER BY id"
                    ).fetchall()
                ]

            mark_monitor_cycle_targets(len(ids))
            interval_seconds = int(runtime_settings["CHECK_INTERVAL_SECONDS"])
            ping_timeout_ms = int(runtime_settings["PING_TIMEOUT_MS"])
            tcp_timeout_seconds = float(runtime_settings["TCP_TIMEOUT_SECONDS"])
            max_workers = max(1, int(runtime_settings["MONITOR_MAX_WORKERS"]))

            if ids:
                workers = min(max_workers, len(ids))
                with ThreadPoolExecutor(max_workers=workers) as executor:
                    futures = {
                        executor.submit(
                            check_computer,
                            pc_id,
                            ping_timeout_ms,
                            tcp_timeout_seconds,
                            sample_origin="automatico",
                            record_ping_sample=False,
                            history_enabled=False,
                        ): pc_id
                        for pc_id in ids
                    }
                    for future in as_completed(futures):
                        pc_id = futures[future]
                        try:
                            future.result()
                            checked_count += 1
                        except Exception as exc:
                            error_count += 1
                            log_file(f"ERRO MONITOR PC {pc_id}: {exc}", "monitor.log")
        except Exception as exc:
            error_count += 1
            cycle_error = f"{type(exc).__name__}: {exc}"
            log_file(f"ERRO MONITOR: {exc}", "monitor.log")
        finally:
            elapsed = time.monotonic() - start_time
            mark_monitor_cycle_finished(
                duration_seconds=elapsed,
                checked=checked_count,
                errors=error_count,
                error_message=cycle_error,
            )

        sleep_seconds = max(1, interval_seconds - elapsed)
        time.sleep(sleep_seconds)


def row_to_api(pc: sqlite3.Row) -> dict:
    info = status_info(pc["status"], pc["vnc_status"], pc["ativo"], pc["ping_ativo"] if "ping_ativo" in pc.keys() else 1)
    data = dict(pc)
    data.update({"status_label": info["label"], "status_code": info["code"], "severity": info["severity"], "vnc_ready": info["vnc_ready"], "target": target_address(pc)})
    return data


def row_to_wallboard_api(pc: sqlite3.Row) -> dict:
    """Retorna somente os campos utilizados pelo JavaScript do Wallboard."""
    info = status_info(pc["status"], pc["vnc_status"], pc["ativo"], pc["ping_ativo"] if "ping_ativo" in pc.keys() else 1)
    categoria = (pc["categoria"] or "Produção").strip()
    return {
        "id": int(pc["id"]),
        "nome": pc["nome"] or "-",
        "status_label": info["label"],
        "severity": info["severity"],
        "vnc_ready": bool(info["vnc_ready"]),
        "categoria": categoria,
        "local_label": "Célula" if categoria == "Produção" else "Local",
        "celula": pc["celula"] or "-",
        "host": pc["host"] or "-",
        "target": target_address(pc) or "-",
        "sistema_operacional": pc["sistema_operacional"] or "-",
        "porta_vnc": int(pc["porta_vnc"] or 5900),
    }


def pc_counts(rows) -> dict:
    counts = {"total": 0, "ok": 0, "warning": 0, "critical": 0, "unknown": 0, "disabled": 0}
    for pc in rows:
        counts["total"] += 1
        severity = status_info(pc["status"], pc["vnc_status"], pc["ativo"], pc["ping_ativo"] if "ping_ativo" in pc.keys() else 1)["severity"]
        counts[severity] = counts.get(severity, 0) + 1
    return counts


def sort_pcs(rows, ordem: str = "problemas"):
    status_order = {"critical": 0, "warning": 1, "unknown": 2, "ok": 3, "disabled": 4}
    criticidade_order = {"crítica": 0, "critica": 0, "alta": 1, "normal": 2, "baixa": 3}

    def safe_value(pc, key: str) -> str:
        try:
            value = pc[key] if key in pc.keys() else ""
        except Exception:
            value = pc.get(key, "")
        return (value or "").strip().lower()

    def status_rank(pc):
        return status_order.get(status_info(pc["status"], pc["vnc_status"], pc["ativo"], pc["ping_ativo"] if "ping_ativo" in pc.keys() else 1)["severity"], 9)

    def criticidade_rank(pc):
        return criticidade_order.get(safe_value(pc, "criticidade") or "normal", 9)

    ordem = (ordem or "problemas").strip().lower()

    if ordem == "criticos":
        return sorted(rows, key=lambda pc: (criticidade_rank(pc), status_rank(pc), safe_value(pc, "nome")))
    if ordem == "az":
        return sorted(rows, key=lambda pc: safe_value(pc, "nome"))
    if ordem == "za":
        return sorted(rows, key=lambda pc: safe_value(pc, "nome"), reverse=True)
    if ordem == "setor":
        return sorted(rows, key=lambda pc: (safe_value(pc, "setor"), safe_value(pc, "nome")))
    if ordem == "categoria":
        return sorted(rows, key=lambda pc: (safe_value(pc, "categoria"), safe_value(pc, "setor"), safe_value(pc, "nome")))
    if ordem == "sistema":
        return sorted(rows, key=lambda pc: (safe_value(pc, "sistema_operacional"), safe_value(pc, "nome")))
    if ordem == "check_recente":
        return sorted(rows, key=lambda pc: safe_value(pc, "ultimo_check"), reverse=True)
    if ordem == "check_antigo":
        return sorted(rows, key=lambda pc: safe_value(pc, "ultimo_check"))

    return sorted(rows, key=lambda pc: (status_rank(pc), safe_value(pc, "setor"), safe_value(pc, "nome")))


def apply_request_filters(rows, allowed_sector_keys=None, allowed_category_keys=None, default_filters=None):
    default_filters = default_filters or {}

    def request_value(name: str, fallback: str = "") -> str:
        if name in request.args:
            return request.args.get(name, "").strip()
        return str(default_filters.get(name, fallback) or fallback).strip()

    def clean_values(raw_values) -> list[str]:
        if raw_values is None:
            return []
        if isinstance(raw_values, str):
            raw_values = [raw_values]
        result = []
        seen = set()
        for item in raw_values:
            value = str(item or "").strip()
            key = value.casefold()
            if value and key not in seen:
                seen.add(key)
                result.append(value)
        return result

    q = request_value("q", "")
    categoria = request_value("categoria", "")
    if "setor" in request.args:
        requested_sectors = clean_values(request.args.getlist("setor"))
    else:
        requested_sectors = clean_values(default_filters.get("setores"))
        if not requested_sectors:
            requested_sectors = clean_values(default_filters.get("setor"))
    status = request_value("status", "")
    tipo_dispositivo = request_value("tipo_dispositivo", "")
    modo = request_value("modo", "").lower()
    ordem = request_value("ordem", "problemas").lower() or "problemas"

    available_sectors = {}
    for pc in rows:
        value = str(pc["setor"] or "").strip()
        if value:
            available_sectors.setdefault(value.casefold(), value)

    normalized_allowed_sectors = None
    if allowed_sector_keys is not None:
        normalized_allowed_sectors = {
            str(item or "").strip().casefold()
            for item in allowed_sector_keys
            if str(item or "").strip()
        }

    selected_sectors = []
    selected_sector_keys = set()
    for value in requested_sectors:
        key = value.casefold()
        if key not in available_sectors:
            continue
        if normalized_allowed_sectors is not None and key not in normalized_allowed_sectors:
            continue
        if key in selected_sector_keys:
            continue
        selected_sector_keys.add(key)
        selected_sectors.append(available_sectors[key])

    normalized_allowed_categories = None
    if allowed_category_keys is not None:
        normalized_allowed_categories = {
            str(item or "").strip().casefold()
            for item in allowed_category_keys
            if str(item or "").strip()
        }
        if categoria and categoria.casefold() not in normalized_allowed_categories:
            categoria = ""

    filtered = []
    for pc in rows:
        info = status_info(pc["status"], pc["vnc_status"], pc["ativo"], pc["ping_ativo"] if "ping_ativo" in pc.keys() else 1)
        pc_categoria = (pc["categoria"] if "categoria" in pc.keys() else "") or ""
        pc_setor = pc["setor"] or ""
        pc_sector_key = pc_setor.strip().casefold()

        if normalized_allowed_sectors is not None and pc_sector_key not in normalized_allowed_sectors:
            continue
        if normalized_allowed_categories is not None and pc_categoria.strip().casefold() not in normalized_allowed_categories:
            continue

        searchable = " ".join(
            str(value or "")
            for value in (
                pc["nome"],
                pc["host"],
                pc["ip"],
                pc_setor,
                pc["celula"],
                pc_categoria,
                pc["sistema_operacional"],
                pc["tipo_dispositivo"] if "tipo_dispositivo" in pc.keys() else "",
                pc["criticidade"],
                pc["responsavel"],
            )
        )

        if not matches_search_text(searchable, q):
            continue
        if categoria and normalize_search_text(pc_categoria) != normalize_search_text(categoria):
            continue
        if selected_sector_keys and pc_sector_key not in selected_sector_keys:
            continue
        if status and info["severity"] != status:
            continue
        pc_tipo_dispositivo = (pc["tipo_dispositivo"] if "tipo_dispositivo" in pc.keys() else "Não informado") or "Não informado"
        if tipo_dispositivo and normalize_search_text(pc_tipo_dispositivo) != normalize_search_text(tipo_dispositivo):
            continue
        filtered.append(pc)

    return sort_pcs(filtered, ordem), {
        "q": q,
        "categoria": categoria,
        "setores": selected_sectors,
        # Compatibilidade com telas que continuam usando seleção de setor único.
        "setor": selected_sectors[0] if len(selected_sectors) == 1 else "",
        "status": status,
        "tipo_dispositivo": tipo_dispositivo,
        "modo": modo,
        "ordem": ordem,
    }


def get_filter_options(conn: sqlite3.Connection) -> dict:
    categorias = [
        row["categoria"]
        for row in conn.execute(
            "SELECT DISTINCT categoria FROM computadores WHERE categoria IS NOT NULL AND TRIM(categoria) <> '' ORDER BY categoria"
        ).fetchall()
    ]
    setores = [
        row["setor"]
        for row in conn.execute(
            "SELECT DISTINCT setor FROM computadores WHERE setor IS NOT NULL AND TRIM(setor) <> '' ORDER BY setor"
        ).fetchall()
    ]
    tipos_dispositivo = [
        row["tipo_dispositivo"]
        for row in conn.execute(
            "SELECT DISTINCT tipo_dispositivo FROM computadores WHERE tipo_dispositivo IS NOT NULL AND TRIM(tipo_dispositivo) <> '' ORDER BY tipo_dispositivo"
        ).fetchall()
    ]
    sistemas = [
        row["sistema_operacional"]
        for row in conn.execute(
            "SELECT DISTINCT sistema_operacional FROM computadores WHERE sistema_operacional IS NOT NULL AND TRIM(sistema_operacional) <> '' ORDER BY sistema_operacional"
        ).fetchall()
    ]
    return {"categorias": categorias, "setores": setores, "sistemas": sistemas, "tipos_dispositivo": tipos_dispositivo}


def build_query_url(endpoint: str, **params) -> str:
    clean = {key: value for key, value in params.items() if value not in (None, "", False)}
    return url_for(endpoint, **clean)


def build_wallboard_rotation(
    setores,
    filtros,
    modo: str,
    rotation_seconds: int | None = None,
) -> dict:
    # A rotação só deve trocar filtros/telas quando for explicitamente solicitada pela URL.
    # O intervalo de monitoramento deve apenas atualizar status dos PCs, sem alterar filtros.
    enabled = request.args.get("rotacao", "").strip().lower() in {"1", "true", "sim", "on"}
    seconds = WALLBOARD_ROTATION_SECONDS if rotation_seconds is None else int(rotation_seconds)
    if not enabled or seconds < 10:
        return {"enabled": False, "seconds": seconds, "next_url": "", "label": "Desativada"}

    current_q = filtros.get("q", "")
    current_categoria = filtros.get("categoria", "")
    selected_sectors = list(filtros.get("setores") or [])
    if not selected_sectors and filtros.get("setor"):
        selected_sectors = [filtros["setor"]]
    current_status = filtros.get("status", "")
    current_tipo_dispositivo = filtros.get("tipo_dispositivo", "")
    current_ordem = filtros.get("ordem", "problemas")

    if selected_sectors:
        # Uma combinação escolhida pelo usuário permanece fixa. A rotação alterna
        # apenas os estados, sem ampliar nem trocar os setores selecionados.
        sector_label = selected_sectors[0] if len(selected_sectors) == 1 else f"{len(selected_sectors)} setores"
        pages = [
            {"label": sector_label, "setores": selected_sectors, "status": ""},
            {"label": f"{sector_label} · Problemas", "setores": selected_sectors, "status": "critical"},
            {"label": f"{sector_label} · VNC falhando", "setores": selected_sectors, "status": "warning"},
        ]
    else:
        pages = [{"label": "Todos", "setores": [], "status": ""}]
        pages += [{"label": setor, "setores": [setor], "status": ""} for setor in setores]
        pages.append({"label": "Problemas", "setores": [], "status": "critical"})
        pages.append({"label": "VNC falhando", "setores": [], "status": "warning"})

    current_index = 0
    current_sector_keys = {str(value).strip().casefold() for value in selected_sectors if str(value).strip()}
    for idx, page in enumerate(pages):
        page_sector_keys = {str(value).strip().casefold() for value in page["setores"] if str(value).strip()}
        if page_sector_keys == current_sector_keys and page["status"] == current_status:
            current_index = idx
            break

    next_page = pages[(current_index + 1) % len(pages)]
    return {
        "enabled": True,
        "seconds": seconds,
        "next_url": build_query_url(
            "wallboard",
            q=current_q,
            categoria=current_categoria,
            setor=next_page["setores"],
            status=next_page["status"],
            tipo_dispositivo=current_tipo_dispositivo,
            modo=modo,
            ordem=current_ordem,
            rotacao="1",
        ),
        "label": f"Próxima tela: {next_page['label']}",
    }