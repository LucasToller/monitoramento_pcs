from __future__ import annotations

import logging

from flask import flash, g, jsonify, redirect, render_template, request, url_for

from app_core import config as env_config
from app_core.auth import admin_required
from app_core.capacity_dashboard import build_capacity_dashboard
from app_core.database import get_db, purge_old_events
from app_core.events import log_event
from app_core.operational_settings import (
    SETTING_DEFINITIONS,
    build_settings_view,
    format_changes_for_event,
    get_capacity_profile,
    group_settings_for_view,
    reset_operational_settings,
    save_operational_settings,
    validate_submitted_settings,
)

logger = logging.getLogger("monitoramento.configuracoes")


def _format_env_value(value):
    if isinstance(value, bool):
        return "Ativado" if value else "Desativado"
    return str(value)


def _environment_sections() -> list[dict]:
    return [
        {
            "title": "Servidor e identificação",
            "description": "Definem endereço, porta e identidade geral da aplicação.",
            "items": [
                ("APP_HOST", env_config.APP_HOST),
                ("APP_PORT", env_config.APP_PORT),
                ("PUBLIC_SERVER_HOST", env_config.PUBLIC_SERVER_HOST),
                ("APP_TITLE", env_config.APP_TITLE),
                ("ORG_LABEL", env_config.ORG_LABEL),
                ("SERVER_SINGLE_INSTANCE_ENABLED", env_config.SERVER_SINGLE_INSTANCE_ENABLED),
                ("HEALTH_MONITOR_STALE_SECONDS", env_config.HEALTH_MONITOR_STALE_SECONDS),
            ],
        },
        {
            "title": "Banco, arquivos e infraestrutura",
            "description": "Caminhos e portas estruturais que não devem ser alterados durante a execução.",
            "items": [
                ("DATABASE", env_config.DB_PATH),
                ("LOGS", env_config.LOG_DIR),
                ("BACKUP_DIR", env_config.BACKUP_DIR),
                ("BACKUP_KEEP_LAST", env_config.BACKUP_KEEP_LAST),
                ("WEBSOCKIFY_BASE_PORT", env_config.WEBSOCKIFY_BASE_PORT),
                ("WEBSOCKIFY_PORT_RANGE_SIZE", env_config.WEBSOCKIFY_PORT_RANGE_SIZE),
            ],
        },
        {
            "title": "Segurança e proxy",
            "description": "Parâmetros protegidos e vinculados à inicialização do Flask ou do reverse proxy.",
            "items": [
                ("SESSION_COOKIE_SECURE", env_config.SESSION_COOKIE_SECURE),
                ("PREFERRED_URL_SCHEME", env_config.PREFERRED_URL_SCHEME),
                ("USE_PROXY_FIX", env_config.USE_PROXY_FIX),
                ("SECURITY_HEADERS_ENABLED", env_config.SECURITY_HEADERS_ENABLED),
                ("SECURITY_CSP_ENABLED", env_config.SECURITY_CSP_ENABLED),
                ("SECURITY_HSTS_ENABLED", env_config.SECURITY_HSTS_ENABLED),
            ],
        },
    ]


def _render_configurations(errors=None, submitted_values=None):
    with get_db() as conn:
        items = build_settings_view(conn, submitted_values=submitted_values)

    customized_count = sum(1 for item in items if item["customized"])
    environment_sections = _environment_sections()
    for section in environment_sections:
        section["items"] = [
            {"key": key, "value": _format_env_value(value)}
            for key, value in section["items"]
        ]

    try:
        capacity_dashboard = build_capacity_dashboard()
    except Exception:
        logger.exception("Falha ao montar o painel inicial de capacidade.")
        capacity_dashboard = {"ok": False, "updated_at": "Indisponível"}

    return render_template(
        "configuracoes.html",
        setting_groups=group_settings_for_view(items),
        settings_errors=errors or {},
        editable_count=len(SETTING_DEFINITIONS),
        customized_count=customized_count,
        env_count=len(SETTING_DEFINITIONS) - customized_count,
        environment_sections=environment_sections,
        capacity_dashboard=capacity_dashboard,
        expanded_capacity_profile=get_capacity_profile("expanded"),
    )


def register_routes(app) -> None:
    @app.route("/api/configuracoes/capacidade")
    @admin_required
    def api_configuracoes_capacidade():
        try:
            response = jsonify(build_capacity_dashboard())
            response.headers["Cache-Control"] = "no-store, max-age=0"
            return response
        except Exception:
            logger.exception("Falha ao atualizar o painel de utilização e capacidade.")
            return jsonify({"ok": False, "error": "Não foi possível atualizar o painel de capacidade."}), 500

    @app.route("/configuracoes", methods=["GET", "POST"])
    @admin_required
    def configuracoes():
        if request.method == "GET":
            return _render_configurations()

        action = (request.form.get("action") or "save").strip().lower()
        if action == "apply_capacity_expanded":
            profile = get_capacity_profile("expanded")
            with get_db() as conn:
                changes = save_operational_settings(conn, profile, int(g.user["id"]))
                if changes:
                    log_event(
                        conn,
                        None,
                        "Configurações",
                        "configuracao",
                        "Perfil ampliado de capacidade aplicado. " + format_changes_for_event(changes),
                    )
                conn.commit()

            if changes:
                flash(
                    "Perfil ampliado aplicado: até "
                    f"{int(profile['VNC_GLOBAL_MAX_CLIENTS'])} clientes VNC e "
                    f"{int(profile['WEBSOCKIFY_MAX_ACTIVE_PROXIES'])} proxies, "
                    "mantendo a abertura controlada em lotes.",
                    "success",
                )
            else:
                flash("O perfil ampliado já estava aplicado.", "info")
            return redirect(url_for("configuracoes"))

        if action == "reset_all":
            with get_db() as conn:
                removed = reset_operational_settings(conn)
                log_event(
                    conn,
                    None,
                    "Configurações",
                    "configuracao",
                    f"Padrões operacionais restaurados para os valores do .env. Sobrescritas removidas: {removed}.",
                )
                purged = purge_old_events(conn)
                conn.commit()

            message = f"Padrões do .env restaurados. {removed} configuração(ões) personalizada(s) removida(s)."
            if purged:
                message += f" {purged} evento(s) fora da retenção atual foram removidos."
            flash(message, "success")
            return redirect(url_for("configuracoes"))

        cleaned, errors = validate_submitted_settings(request.form)
        if errors:
            flash("Revise os campos destacados antes de salvar.", "error")
            return _render_configurations(errors=errors, submitted_values=request.form)

        with get_db() as conn:
            changes = save_operational_settings(conn, cleaned, int(g.user["id"]))
            if changes:
                log_event(
                    conn,
                    None,
                    "Configurações",
                    "configuracao",
                    "Configurações operacionais atualizadas. " + format_changes_for_event(changes),
                )

            purged = 0
            if {change["key"] for change in changes} & {
                "EVENT_RETENTION_DAYS",
                "EVENT_RETENTION_MAX_ROWS",
            }:
                purged = purge_old_events(conn)
            conn.commit()

        if not changes:
            flash("Nenhuma configuração operacional foi alterada.", "info")
        else:
            message = f"{len(changes)} configuração(ões) operacional(is) atualizada(s). Aplicação imediata."
            if purged:
                message += f" {purged} evento(s) fora dos novos limites foram removidos."
            flash(message, "success")
        return redirect(url_for("configuracoes"))