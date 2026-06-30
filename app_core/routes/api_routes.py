import logging

from flask import Response, g, jsonify, request

from app_core.auth import admin_required, computer_access_required, login_required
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
    check_computer,
    row_to_api,
    row_to_wallboard_api,
    status_info,
)
from app_core.operational_settings import get_operational_values
from app_core.vnc_service import start_websockify_for_pc
from app_core.wallboard_preferences import get_wallboard_preferences, sanitize_wallboard_preferences
from app_core.wallboard_status import (
    begin_status_request,
    canonical_status_cache_key,
    encode_status_payload,
    finish_status_request,
    get_cached_status,
    store_cached_status,
)


logger = logging.getLogger("monitoramento.wallboard.status")


def _values_from_rows(rows, field: str) -> list[str]:
    return sorted(
        {str(row[field] or "").strip() for row in rows if str(row[field] or "").strip()},
        key=str.casefold,
    )


def register_routes(app) -> None:
    @app.route("/api/status")
    @login_required
    def api_status():
        started_at = begin_status_request()
        cache_hit = False
        not_modified = False
        payload_size = 0
        slow_threshold_ms = 1000

        try:
            user_id = int(g.user["id"])
            cache_key = canonical_status_cache_key(user_id, request.args)

            with get_db() as conn:
                runtime_settings = get_operational_values(
                    conn,
                    [
                        "WALLBOARD_DEFAULT_MODE",
                        "WALLBOARD_STATUS_CACHE_SECONDS",
                        "WALLBOARD_API_SLOW_MS",
                    ],
                )
                cache_seconds = float(runtime_settings["WALLBOARD_STATUS_CACHE_SECONDS"])
                slow_threshold_ms = int(runtime_settings["WALLBOARD_API_SLOW_MS"])
                cached = get_cached_status(cache_key, cache_seconds)

                if cached is not None:
                    cache_hit = True
                    payload_size = len(cached.payload)
                    not_modified = request.if_none_match.contains(cached.etag)
                    response = Response(status=304) if not_modified else Response(
                        cached.payload,
                        status=200,
                        mimetype="application/json",
                    )
                    response.set_etag(cached.etag)
                    response.headers["Cache-Control"] = "private, no-cache, must-revalidate"
                    response.headers["X-Wallboard-Cache"] = "HIT"
                    duration_ms = finish_status_request(
                        started_at,
                        success=True,
                        cache_hit=True,
                        not_modified=not_modified,
                        payload_bytes=payload_size,
                        slow_threshold_ms=slow_threshold_ms,
                    )
                    response.headers["X-Wallboard-Duration-Ms"] = f"{duration_ms:.2f}"
                    return response

                rows = conn.execute("SELECT * FROM computadores WHERE ativo = 1").fetchall()
                saved_preferences = get_wallboard_preferences(conn, user_id)
                wallboard_default_mode = runtime_settings["WALLBOARD_DEFAULT_MODE"]
                if g.user["perfil"] == "admin":
                    scope = None
                else:
                    scope = get_user_group_scope(conn, user_id)

            if scope is None:
                defaults = None
                if saved_preferences:
                    defaults = sanitize_wallboard_preferences(
                        saved_preferences,
                        available_categories=_values_from_rows(rows, "categoria"),
                        available_sectors=_values_from_rows(rows, "setor"),
                        allowed_modes={"compacto", "vnc"},
                        fallback_mode=wallboard_default_mode,
                    )
                filtered_rows, _ = apply_request_filters(rows, default_filters=defaults)
                items = [row_to_wallboard_api(row) for row in filtered_rows]
            else:
                if "modo" in request.args:
                    requested_mode = request.args.get("modo")
                elif saved_preferences:
                    requested_mode = saved_preferences.get("modo")
                else:
                    requested_mode = scope["defaults"].get("modo")

                mode = resolve_scope_mode(scope, requested_mode)
                scoped_rows = filter_rows_by_group_scope(rows, scope, mode=mode)
                categories = _values_from_rows(scoped_rows, "categoria")
                sectors = _values_from_rows(scoped_rows, "setor")
                defaults = dict(scope["defaults"])
                if saved_preferences:
                    defaults.update(
                        sanitize_wallboard_preferences(
                            saved_preferences,
                            available_categories=categories,
                            available_sectors=sectors,
                            allowed_modes=scope["allowed_modes"] or {mode},
                            fallback_mode=mode,
                            fallback_order=defaults.get("ordem", "problemas"),
                        )
                    )
                defaults["modo"] = mode
                filtered_rows, _ = apply_request_filters(
                    scoped_rows,
                    allowed_sector_keys={value.casefold() for value in sectors},
                    allowed_category_keys={value.casefold() for value in categories},
                    default_filters=defaults,
                )
                items = []
                for row in filtered_rows:
                    item = row_to_wallboard_api(row)
                    if not scope_allows_computer(scope, row, mode="vnc"):
                        item["vnc_ready"] = False
                    items.append(item)

            payload, etag = encode_status_payload(items)
            payload_size = len(payload)
            store_cached_status(cache_key, payload, etag)
            not_modified = request.if_none_match.contains(etag)
            response = Response(status=304) if not_modified else Response(
                payload,
                status=200,
                mimetype="application/json",
            )
            response.set_etag(etag)
            response.headers["Cache-Control"] = "private, no-cache, must-revalidate"
            response.headers["X-Wallboard-Cache"] = "MISS"
            duration_ms = finish_status_request(
                started_at,
                success=True,
                cache_hit=False,
                not_modified=not_modified,
                payload_bytes=payload_size,
                slow_threshold_ms=slow_threshold_ms,
            )
            response.headers["X-Wallboard-Duration-Ms"] = f"{duration_ms:.2f}"
            if duration_ms >= slow_threshold_ms:
                logger.warning(
                    "API de status lenta: %.2f ms; usuário=%s; itens=%s; cache=MISS",
                    duration_ms,
                    user_id,
                    len(items),
                )
            return response
        except Exception as exc:
            finish_status_request(
                started_at,
                success=False,
                cache_hit=cache_hit,
                not_modified=not_modified,
                payload_bytes=payload_size,
                slow_threshold_ms=slow_threshold_ms,
                error=str(exc),
            )
            logger.exception("Falha ao atualizar a API de status do Wallboard.")
            raise

    @app.route("/api/check/<int:pc_id>", methods=["POST"])
    @admin_required
    def api_check(pc_id: int):
        pc = check_computer(pc_id, sample_origin="manual", force_check=True)
        if not pc:
            return jsonify({"ok": False, "error": "Computador não encontrado."}), 404
        info = status_info(pc["status"], pc["vnc_status"], pc["ativo"], 1)
        with get_db() as conn:
            log_event(conn, pc_id, pc["nome"], "teste_manual", f"Teste manual executado. Resultado: {info['label']}.")
            conn.commit()
        return jsonify({"ok": True, "message": f"Teste concluído: {pc['nome']} - {info['label']}.", "computador": row_to_api(pc)})

    @app.route("/api/vnc/start/<int:pc_id>", methods=["POST"])
    @computer_access_required(require_vnc=True)
    def api_vnc_start(pc_id: int):
        pc = check_computer(pc_id, record_ping_sample=False, force_check=True)
        if not pc:
            return jsonify({"ok": False, "error": "Computador não encontrado."}), 404
        info = status_info(pc["status"], pc["vnc_status"], pc["ativo"], 1)
        if not info["vnc_ready"]:
            return jsonify({"ok": False, "error": info["label"]}), 409
        result = start_websockify_for_pc(
            pc_id,
            user_id=int(g.user["id"]),
            source="api",
        )
        if not result.ok or not result.port:
            status = 429 if result.capacity_limited else 500
            return jsonify(
                {
                    "ok": False,
                    "error": result.message or "Não foi possível iniciar o Websockify.",
                    "detail": result.detail,
                    "reason": result.reason,
                }
            ), status
        return jsonify({"ok": True, "websockify_port": result.port})