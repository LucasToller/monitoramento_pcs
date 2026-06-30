from datetime import datetime

from flask import flash, g, redirect, render_template, request, url_for

from app_core.auth import admin_required, login_required, user_home_url
from app_core.config import (
    WALLBOARD_SESSION_HEARTBEAT_SECONDS,
    WALLBOARD_SESSION_TIMEOUT_SECONDS,
)
from app_core.database import get_db
from app_core.events import log_event
from app_core.group_access import (
    filter_rows_by_group_scope,
    get_user_group_scope,
    resolve_scope_mode,
    scope_allows_computer,
)
from app_core.monitoring import (
    apply_request_filters,
    build_wallboard_rotation,
    get_filter_options,
    pc_counts,
    status_info,
)
from app_core.operational_settings import get_operational_values
from app_core.services.computer_data import DEVICE_TYPES
from app_core.services.reports import (
    EVENT_COLUMNS,
    build_event_report_rows,
    make_csv_report,
    make_event_xlsx,
    make_pdf_report,
)
from app_core.utils import download_response, safe_return_to, search_terms
from app_core.wallboard_preferences import (
    delete_wallboard_preferences,
    get_wallboard_preferences,
    preference_query_args,
    sanitize_wallboard_preferences,
    save_wallboard_preferences,
)

EVENT_ADMIN_TYPES = {
    "cadastro",
    "edicao",
    "exclusao",
    "exportacao",
    "importacao",
    "login",
    "logout",
    "senha",
    "usuario",
    "configuracao",
    "limpeza_eventos",
    "limpeza_ping",
    "limpeza_alertas",
}


def _event_filter_parts(values):
    filtros = {
        "q": (values.get("q") or "").strip(),
        "categoria": (values.get("categoria") or "").strip(),
        "setor": (values.get("setor") or "").strip(),
        "status": (values.get("status") or "").strip(),
        "tipo": (values.get("tipo") or "").strip(),
        "data_inicio": (values.get("data_inicio") or "").strip(),
        "data_fim": (values.get("data_fim") or "").strip(),
        "ordem": (values.get("ordem") or "recente").strip(),
    }

    clauses = []
    params = []

    event_search_sql = """
        NORMALIZE_SEARCH(
            COALESCE(e.computador_nome, '') || ' ' ||
            COALESCE(e.usuario_username, '') || ' ' ||
            COALESCE(e.tipo, '') || ' ' ||
            COALESCE(e.status_anterior, '') || ' ' ||
            COALESCE(e.status_novo, '') || ' ' ||
            COALESCE(e.descricao, '') || ' ' ||
            COALESCE(c.nome, '') || ' ' ||
            COALESCE(c.host, '') || ' ' ||
            COALESCE(c.ip, '') || ' ' ||
            COALESCE(c.categoria, '') || ' ' ||
            COALESCE(c.setor, '') || ' ' ||
            COALESCE(c.celula, '') || ' ' ||
            COALESCE(c.sistema_operacional, '') || ' ' ||
            COALESCE(c.tipo_dispositivo, '') || ' ' ||
            COALESCE(c.responsavel, '')
        )
    """
    for term in search_terms(filtros["q"]):
        clauses.append(f"{event_search_sql} LIKE ?")
        params.append(f"%{term}%")

    if filtros["categoria"]:
        clauses.append("LOWER(COALESCE(c.categoria, '')) = LOWER(?)")
        params.append(filtros["categoria"])

    if filtros["setor"]:
        clauses.append("LOWER(COALESCE(c.setor, '')) = LOWER(?)")
        params.append(filtros["setor"])

    if filtros["tipo"]:
        clauses.append("LOWER(COALESCE(e.tipo, '')) = LOWER(?)")
        params.append(filtros["tipo"])

    if filtros["data_inicio"]:
        clauses.append("e.criado_em >= ?")
        params.append(f"{filtros['data_inicio']} 00:00:00")

    if filtros["data_fim"]:
        clauses.append("e.criado_em <= ?")
        params.append(f"{filtros['data_fim']} 23:59:59")

    status = filtros["status"]
    if status == "disabled":
        clauses.append("(COALESCE(c.ativo, 1) = 0 OR COALESCE(c.ping_ativo, 1) = 0)")
    elif status == "critical":
        clauses.append("COALESCE(c.ativo, 1) = 1 AND COALESCE(c.status, '') = 'offline'")
    elif status == "warning":
        clauses.append("COALESCE(c.ativo, 1) = 1 AND COALESCE(c.status, '') = 'online' AND COALESCE(c.vnc_status, '') <> 'ok'")
    elif status == "ok":
        clauses.append("COALESCE(c.ativo, 1) = 1 AND COALESCE(c.status, '') = 'online' AND COALESCE(c.vnc_status, '') = 'ok'")
    elif status == "unknown":
        clauses.append("COALESCE(c.ativo, 1) = 1 AND COALESCE(c.status, '') NOT IN ('online', 'offline')")

    where_sql = " WHERE " + " AND ".join(f"({item})" for item in clauses) if clauses else ""
    return filtros, where_sql, params


def _event_order_sql(value: str) -> str:
    return {
        "antigo": "e.id ASC",
        "computador": "LOWER(COALESCE(e.computador_nome, '')) ASC, e.id DESC",
        "setor": "LOWER(COALESCE(c.setor, '')) ASC, LOWER(COALESCE(e.computador_nome, '')) ASC, e.id DESC",
        "tipo": "LOWER(COALESCE(e.tipo, '')) ASC, e.id DESC",
        "status": "COALESCE(c.ativo, 1) ASC, COALESCE(c.status, '') ASC, COALESCE(c.vnc_status, '') ASC, e.id DESC",
    }.get(value, "e.id DESC")


def _fetch_event_rows(conn, where_sql: str, params, order_sql: str, limit: int | None = None):
    limit_sql = f" LIMIT {int(limit)}" if limit else ""
    return conn.execute(
        f"""
        SELECT
            e.*,
            c.setor AS pc_setor,
            c.categoria AS pc_categoria,
            c.celula AS pc_celula,
            c.status AS pc_status,
            c.vnc_status AS pc_vnc_status,
            c.ativo AS pc_ativo,
            c.ping_ativo AS pc_ping_ativo,
            c.criticidade AS pc_criticidade,
            c.sistema_operacional AS pc_sistema_operacional
        FROM eventos e
        LEFT JOIN computadores c ON c.id = e.computador_id
        {where_sql}
        ORDER BY {order_sql}
        {limit_sql}
        """,
        params,
    ).fetchall()

def _values_from_rows(rows, field: str) -> list[str]:
    return sorted(
        {str(row[field] or "").strip() for row in rows if str(row[field] or "").strip()},
        key=str.casefold,
    )


def _sanitize_preferences_for_user(conn, user, values) -> dict[str, str]:
    rows = conn.execute("SELECT * FROM computadores WHERE ativo = 1").fetchall()
    wallboard_default_mode = get_operational_values(
        conn,
        ["WALLBOARD_DEFAULT_MODE"],
    )["WALLBOARD_DEFAULT_MODE"]
    if user["perfil"] == "admin":
        options = get_filter_options(conn)
        return sanitize_wallboard_preferences(
            values,
            available_categories=options["categorias"],
            available_sectors=options["setores"],
            allowed_modes={"compacto", "vnc"},
            fallback_mode=wallboard_default_mode,
        )

    scope = get_user_group_scope(conn, int(user["id"]))
    mode = resolve_scope_mode(scope, values.get("modo"))
    scoped_rows = filter_rows_by_group_scope(rows, scope, mode=mode)
    return sanitize_wallboard_preferences(
        values,
        available_categories=_values_from_rows(scoped_rows, "categoria"),
        available_sectors=_values_from_rows(scoped_rows, "setor"),
        allowed_modes=scope.get("allowed_modes") or {mode},
        fallback_mode=mode,
        fallback_order=scope.get("defaults", {}).get("ordem", "problemas"),
    )


def register_routes(app) -> None:
    @app.route("/")
    @login_required
    def index():
        return redirect(user_home_url(g.user["perfil"]))

    @app.route("/dashboard")
    @admin_required
    def dashboard():
        with get_db() as conn:
            rows = conn.execute("SELECT * FROM computadores").fetchall()
            options = get_filter_options(conn)
        computadores, filtros = apply_request_filters(rows)
        return render_template(
            "dashboard.html",
            computadores=computadores,
            counts=pc_counts(computadores),
            status_info=status_info,
            filtros=filtros,
            categorias=options["categorias"],
            setores=options["setores"],
            tipos_dispositivo=DEVICE_TYPES,
        )

    @app.route("/wallboard")
    @login_required
    def wallboard():
        with get_db() as conn:
            rows = conn.execute("SELECT * FROM computadores WHERE ativo = 1").fetchall()
            saved_preferences = get_wallboard_preferences(conn, int(g.user["id"]))
            runtime_settings = get_operational_values(
                conn,
                [
                    "WALLBOARD_DEFAULT_MODE",
                    "WALLBOARD_REFRESH_SECONDS",
                    "WALLBOARD_ROTATION_SECONDS",
                    "WALLBOARD_VNC_MAX_ACTIVE",
                    "WALLBOARD_VNC_LOAD_BATCH_SIZE",
                    "WALLBOARD_VNC_LOAD_DELAY_MS",
                    "WEBSOCKIFY_MAX_CONCURRENT_STARTS",
                    "WALLBOARD_HIDDEN_PAUSE_SECONDS",
                    "WALLBOARD_HIDDEN_REFRESH_SECONDS",
                    "WALLBOARD_REFRESH_JITTER_MS",
                    "WALLBOARD_DUPLICATE_DETECTION_ENABLED",
                ],
            )
            if g.user["perfil"] == "admin":
                scope = None
                options = get_filter_options(conn)
            else:
                scope = get_user_group_scope(conn, int(g.user["id"]))

        preferences_saved = saved_preferences is not None

        if scope is None:
            default_filters = None
            if saved_preferences:
                default_filters = sanitize_wallboard_preferences(
                    saved_preferences,
                    available_categories=options["categorias"],
                    available_sectors=options["setores"],
                    allowed_modes={"compacto", "vnc"},
                    fallback_mode=runtime_settings["WALLBOARD_DEFAULT_MODE"],
                )
            computadores, filtros = apply_request_filters(rows, default_filters=default_filters)
            modo = filtros["modo"] or runtime_settings["WALLBOARD_DEFAULT_MODE"]
            if modo not in {"compacto", "vnc"}:
                modo = "compacto"
            filtros["modo"] = modo
            allowed_modes = {"compacto", "vnc"}
            viewer_group_names = []
            vnc_allowed_pc_ids = {int(row["id"]) for row in computadores}
            access_notice = ""
            preference_default_label = "Padrão pessoal" if preferences_saved else "Padrão do sistema"
        else:
            if "modo" in request.args:
                requested_mode = request.args.get("modo")
            elif saved_preferences:
                requested_mode = saved_preferences.get("modo")
            else:
                requested_mode = scope["defaults"].get("modo")

            modo = resolve_scope_mode(scope, requested_mode)
            scoped_rows = filter_rows_by_group_scope(rows, scope, mode=modo)
            options = {
                "categorias": _values_from_rows(scoped_rows, "categoria"),
                "setores": _values_from_rows(scoped_rows, "setor"),
            }
            defaults = dict(scope["defaults"])
            if saved_preferences:
                defaults.update(
                    sanitize_wallboard_preferences(
                        saved_preferences,
                        available_categories=options["categorias"],
                        available_sectors=options["setores"],
                        allowed_modes=scope["allowed_modes"] or {modo},
                        fallback_mode=modo,
                        fallback_order=defaults.get("ordem", "problemas"),
                    )
                )
            defaults["modo"] = modo
            computadores, filtros = apply_request_filters(
                scoped_rows,
                allowed_sector_keys={value.casefold() for value in options["setores"]},
                allowed_category_keys={value.casefold() for value in options["categorias"]},
                default_filters=defaults,
            )
            filtros["modo"] = modo
            allowed_modes = scope["allowed_modes"] or {modo}
            viewer_group_names = scope["group_names"]
            vnc_allowed_pc_ids = {
                int(row["id"])
                for row in computadores
                if scope_allows_computer(scope, row, mode="vnc")
            }
            if not scope["has_active_group"]:
                access_notice = "Seu usuário ainda não está associado a um grupo de acesso ativo."
            elif not scope["allowed_sector_keys"]:
                access_notice = "Os grupos associados ao seu usuário ainda não possuem setores liberados."
            elif not scoped_rows:
                access_notice = "Nenhum computador está liberado para as categorias e o modo definidos nos seus grupos."
            else:
                access_notice = ""
            preference_default_label = "Padrão pessoal" if preferences_saved else "Padrão dos grupos"

        rotation = build_wallboard_rotation(
            options["setores"],
            filtros,
            modo,
            rotation_seconds=int(runtime_settings["WALLBOARD_ROTATION_SECONDS"]),
        )
        return render_template(
            "wallboard.html",
            computadores=computadores,
            counts=pc_counts(computadores),
            status_info=status_info,
            filtros=filtros,
            categorias=options["categorias"],
            setores=options["setores"],
            modo=modo,
            rotation=rotation,
            rotation_seconds=rotation["seconds"] if rotation["enabled"] else 0,
            refresh_seconds=int(runtime_settings["WALLBOARD_REFRESH_SECONDS"]),
            vnc_max_active=int(runtime_settings["WALLBOARD_VNC_MAX_ACTIVE"]),
            vnc_load_batch_size=int(runtime_settings["WALLBOARD_VNC_LOAD_BATCH_SIZE"]),
            vnc_load_delay_ms=int(runtime_settings["WALLBOARD_VNC_LOAD_DELAY_MS"]),
            vnc_max_concurrent_loads=int(runtime_settings["WEBSOCKIFY_MAX_CONCURRENT_STARTS"]),
            viewer_allowed_modes=allowed_modes,
            viewer_group_names=viewer_group_names,
            vnc_allowed_pc_ids=vnc_allowed_pc_ids,
            access_notice=access_notice,
            wallboard_preferences_saved=preferences_saved,
            wallboard_preference_label=preference_default_label,
            wallboard_session_heartbeat_seconds=WALLBOARD_SESSION_HEARTBEAT_SECONDS,
            wallboard_session_timeout_seconds=WALLBOARD_SESSION_TIMEOUT_SECONDS,
            wallboard_hidden_pause_seconds=int(runtime_settings["WALLBOARD_HIDDEN_PAUSE_SECONDS"]),
            wallboard_hidden_refresh_seconds=int(runtime_settings["WALLBOARD_HIDDEN_REFRESH_SECONDS"]),
            wallboard_refresh_jitter_ms=int(runtime_settings["WALLBOARD_REFRESH_JITTER_MS"]),
            wallboard_duplicate_detection_enabled=bool(runtime_settings["WALLBOARD_DUPLICATE_DETECTION_ENABLED"]),
            wallboard_user_id=int(g.user["id"]),
        )

    @app.route("/wallboard/preferencias/salvar", methods=["POST"])
    @login_required
    def wallboard_preferencias_salvar():
        with get_db() as conn:
            preferences = _sanitize_preferences_for_user(conn, g.user, request.form)
            save_wallboard_preferences(conn, int(g.user["id"]), preferences)
            log_event(
                conn,
                None,
                "Wallboard",
                "preferencia_wallboard",
                "Preferências pessoais do Wallboard atualizadas.",
            )
            conn.commit()

        flash("Preferências do Wallboard salvas para o seu usuário.", "success")
        query = preference_query_args(
            preferences,
            rotation_enabled=request.form.get("rotacao") == "1",
        )
        return redirect(url_for("wallboard", **query))

    @app.route("/wallboard/preferencias/limpar", methods=["POST"])
    @login_required
    def wallboard_preferencias_limpar():
        with get_db() as conn:
            removed = delete_wallboard_preferences(conn, int(g.user["id"]))
            if removed:
                log_event(
                    conn,
                    None,
                    "Wallboard",
                    "preferencia_wallboard",
                    "Preferências pessoais do Wallboard removidas.",
                )
            conn.commit()

        flash(
            "Preferências pessoais removidas. O Wallboard voltou a usar o padrão disponível para o seu perfil.",
            "success",
        )
        return redirect(url_for("wallboard"))

    @app.route("/eventos")
    @admin_required
    def eventos():
        filtros_eventos, where_sql, params = _event_filter_parts(request.args)
        order_sql = _event_order_sql(filtros_eventos["ordem"])

        with get_db() as conn:
            options = get_filter_options(conn)
            tipos_evento = [
                row["tipo"]
                for row in conn.execute(
                    "SELECT DISTINCT tipo FROM eventos WHERE COALESCE(tipo, '') <> '' ORDER BY LOWER(tipo)"
                ).fetchall()
            ]

            aggregate = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN e.tipo = 'status' THEN 1 ELSE 0 END) AS status_changes,
                    SUM(CASE WHEN LOWER(COALESCE(e.tipo, '')) LIKE '%vnc%' THEN 1 ELSE 0 END) AS vnc_events,
                    SUM(CASE WHEN e.tipo IN ({','.join('?' for _ in EVENT_ADMIN_TYPES)}) THEN 1 ELSE 0 END) AS admin_actions
                FROM eventos e
                LEFT JOIN computadores c ON c.id = e.computador_id
                {where_sql}
                """,
                [*EVENT_ADMIN_TYPES, *params],
            ).fetchone()

            eventos_rows = _fetch_event_rows(conn, where_sql, params, order_sql, limit=1000)

        kpis = {
            "total": int(aggregate["total"] or 0),
            "status_changes": int(aggregate["status_changes"] or 0),
            "vnc_events": int(aggregate["vnc_events"] or 0),
            "admin_actions": int(aggregate["admin_actions"] or 0),
            "loaded": len(eventos_rows),
        }
        return render_template(
            "eventos.html",
            eventos=eventos_rows,
            kpis=kpis,
            filtros_eventos=filtros_eventos,
            tipos_evento=tipos_evento,
            status_info=status_info,
            categorias=options["categorias"],
            setores=options["setores"],
            return_to=request.full_path.rstrip("?"),
        )

    @app.route("/eventos/exportar/<fmt>")
    @admin_required
    def eventos_exportar(fmt: str):
        filtros, where_sql, params = _event_filter_parts(request.args)
        order_sql = _event_order_sql(filtros["ordem"])
        with get_db() as conn:
            event_rows = _fetch_event_rows(conn, where_sql, params, order_sql)
        data = build_event_report_rows(event_rows, status_info)
        metadata = {
            "Busca": filtros["q"] or "Todos",
            "Categoria": filtros["categoria"] or "Todas",
            "Setor": filtros["setor"] or "Todos",
            "Status": filtros["status"] or "Todos",
            "Tipo de evento": filtros["tipo"] or "Todos",
            "Data inicial": filtros["data_inicio"] or "Sem limite",
            "Data final": filtros["data_fim"] or "Sem limite",
            "Ordenação": filtros["ordem"],
            "Quantidade": len(data),
        }
        keys = [item[0] for item in EVENT_COLUMNS]
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        if fmt == "csv":
            payload = make_csv_report(data, EVENT_COLUMNS, keys)
            mimetype = "text/csv; charset=utf-8"
        elif fmt == "xlsx":
            payload = make_event_xlsx(data, metadata)
            mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt == "pdf":
            payload = make_pdf_report("Relatório de Eventos", data, EVENT_COLUMNS, keys, metadata)
            mimetype = "application/pdf"
        else:
            flash("Formato de exportação inválido.", "error")
            return redirect(url_for("eventos"))

        with get_db() as conn:
            log_event(conn, None, "Sistema", "exportacao", f"Exportação de eventos em {fmt}; {len(data)} registro(s).")
            conn.commit()
        return download_response(payload, f"eventos_{stamp}.{fmt}", mimetype)

    @app.route("/eventos/excluir", methods=["POST"])
    @admin_required
    def eventos_excluir():
        modo = (request.form.get("modo") or "").strip()
        confirmacao = (request.form.get("confirmacao") or "").strip().upper()
        return_to = safe_return_to(request.form.get("return_to"), "eventos")
        deleted = 0
        descricao_escopo = ""

        with get_db() as conn:
            if modo == "selecionados":
                if confirmacao != "EXCLUIR":
                    flash("Confirmação inválida para excluir os eventos selecionados.", "error")
                    return redirect(return_to)
                event_ids = []
                for value in request.form.getlist("event_ids"):
                    try:
                        event_id = int(value)
                    except (TypeError, ValueError):
                        continue
                    if event_id > 0 and event_id not in event_ids:
                        event_ids.append(event_id)
                if not event_ids:
                    flash("Selecione pelo menos um evento.", "error")
                    return redirect(return_to)
                placeholders = ",".join("?" for _ in event_ids)
                before = conn.total_changes
                conn.execute(f"DELETE FROM eventos WHERE id IN ({placeholders})", event_ids)
                deleted = conn.total_changes - before
                descricao_escopo = "seleção manual"

            elif modo == "filtrados":
                if confirmacao != "EXCLUIR FILTRADOS":
                    flash("Confirmação inválida para excluir os eventos filtrados.", "error")
                    return redirect(return_to)
                filtros, where_sql, params = _event_filter_parts(request.form)
                has_filter = any(filtros[key] for key in ("q", "categoria", "setor", "status", "tipo", "data_inicio", "data_fim"))
                if not has_filter:
                    flash("Aplique ao menos um filtro ou período antes de usar Excluir filtrados.", "error")
                    return redirect(return_to)
                before = conn.total_changes
                conn.execute(
                    f"""
                    DELETE FROM eventos
                    WHERE id IN (
                        SELECT e.id
                        FROM eventos e
                        LEFT JOIN computadores c ON c.id = e.computador_id
                        {where_sql}
                    )
                    """,
                    params,
                )
                deleted = conn.total_changes - before
                descricao_escopo = "filtros/período informados"

            elif modo == "todos":
                if confirmacao != "EXCLUIR TODOS":
                    flash("Digite EXCLUIR TODOS para confirmar a limpeza completa.", "error")
                    return redirect(return_to)
                before = conn.total_changes
                conn.execute("DELETE FROM eventos")
                deleted = conn.total_changes - before
                descricao_escopo = "todos os eventos"

            else:
                flash("Ação de exclusão de eventos inválida.", "error")
                return redirect(return_to)

            log_event(
                conn,
                None,
                "Sistema",
                "limpeza_eventos",
                f"Administrador removeu {deleted} evento(s). Escopo: {descricao_escopo}.",
            )
            conn.commit()

        flash(f"{deleted} evento(s) excluído(s). O registro desta operação foi preservado.", "success")
        return redirect(return_to)