from __future__ import annotations

import sqlite3
from datetime import datetime

from flask import flash, redirect, render_template, request, url_for

from app_core.auth import admin_required, current_user
from app_core.database import get_db
from app_core.events import log_event
from app_core.inventory_governance import (
    ADMIN_FIELD_META,
    decide_inventory_changes,
    inventory_change_summary,
    list_inventory_changes,
)
from app_core.inventory_health import (
    RULES,
    SEVERITIES,
    evaluate_inventory_health,
    get_inventory_health_settings,
    health_distribution,
    health_filter_options,
    health_summary,
    health_trend,
    list_health_occurrences,
    make_health_csv,
    make_health_xlsx,
    normalize_health_filters,
    recent_collection_failures,
    resolve_health_occurrences,
    save_inventory_health_settings,
)
from app_core.utils import download_response


def _form_bool(name: str) -> bool:
    return request.form.get(name) == "on"


def register_routes(app) -> None:
    @app.route("/inventario/aprovacoes")
    @admin_required
    def inventario_aprovacoes():
        filters = {
            "status": str(request.args.get("status") or "pendente").strip().lower(),
            "campo": str(request.args.get("campo") or "").strip(),
            "busca": str(request.args.get("busca") or "").strip(),
        }
        changes = list_inventory_changes(
            status=filters["status"],
            field=filters["campo"],
            search=filters["busca"],
        )
        return render_template(
            "inventario_aprovacoes.html",
            alteracoes=changes,
            resumo=inventory_change_summary(),
            filtros=filters,
            campos=ADMIN_FIELD_META,
        )

    @app.route("/inventario/aprovacoes/decidir", methods=["POST"])
    @admin_required
    def inventario_aprovacoes_decidir():
        user = current_user()
        action = str(request.form.get("acao") or "").strip().lower()
        try:
            result = decide_inventory_changes(
                request.form.getlist("alteracao_id"),
                decision=action,
                user_id=int(user["id"]) if user else None,
                username=str(user["username"]) if user else None,
            )
            if action == "aprovar":
                message = f"{result['aprovadas']} alteração(ões) aprovada(s)."
            else:
                message = f"{result['rejeitadas']} alteração(ões) rejeitada(s)."
            if result["ignoradas"] or result["falhas"]:
                message += f" {result['ignoradas']} ignorada(s) e {result['falhas']} falha(s)."
            flash(message, "success" if not result["falhas"] else "warning")
        except (TypeError, ValueError) as exc:
            flash(str(exc), "error")
        except sqlite3.Error:
            app.logger.exception("Falha ao decidir alterações administrativas do Inventário TI")
            flash("Não foi possível aplicar a decisão. Consulte o log técnico do servidor.", "error")
        return redirect(url_for("inventario_aprovacoes"))

    @app.route("/inventario/saude")
    @admin_required
    def inventario_saude():
        filters = normalize_health_filters(request.args)
        return render_template(
            "inventario_saude.html",
            configuracao=get_inventory_health_settings(),
            resumo=health_summary(),
            ocorrencias=list_health_occurrences(filters),
            filtros=filters,
            opcoes=health_filter_options(),
            regras=RULES,
            severidades=SEVERITIES,
            distribuicao=health_distribution(),
            tendencia=health_trend(14),
            falhas_coleta=recent_collection_failures(20),
        )

    @app.route("/inventario/saude/configuracao", methods=["POST"])
    @admin_required
    def inventario_saude_configuracao():
        user = current_user()
        values = {
            "ativo": _form_bool("ativo"),
            "regra_disco_ativo": _form_bool("regra_disco_ativo"),
            "disco_livre_min_gb": request.form.get("disco_livre_min_gb", "20"),
            "disco_livre_min_pct": request.form.get("disco_livre_min_pct", "15"),
            "severidade_disco": request.form.get("severidade_disco", "Alta"),
            "regra_memoria_ativo": _form_bool("regra_memoria_ativo"),
            "memoria_min_gb": request.form.get("memoria_min_gb", "8"),
            "severidade_memoria": request.form.get("severidade_memoria", "Média"),
            "regra_inicializacao_ativo": _form_bool("regra_inicializacao_ativo"),
            "inicializacao_max_segundos": request.form.get("inicializacao_max_segundos", "120"),
            "severidade_inicializacao": request.form.get("severidade_inicializacao", "Média"),
            "regra_tempo_ligado_ativo": _form_bool("regra_tempo_ligado_ativo"),
            "tempo_ligado_max_dias": request.form.get("tempo_ligado_max_dias", "30"),
            "severidade_tempo_ligado": request.form.get("severidade_tempo_ligado", "Média"),
            "regra_inventario_ativo": _form_bool("regra_inventario_ativo"),
            "inventario_max_dias": request.form.get("inventario_max_dias", "7"),
            "severidade_inventario": request.form.get("severidade_inventario", "Alta"),
            "regra_so_ativo": _form_bool("regra_so_ativo"),
            "sistemas_permitidos": request.form.get("sistemas_permitidos", ""),
            "severidade_so": request.form.get("severidade_so", "Alta"),
            "regra_dados_ausentes_ativo": _form_bool("regra_dados_ausentes_ativo"),
            "severidade_dados_ausentes": request.form.get("severidade_dados_ausentes", "Média"),
        }
        try:
            save_inventory_health_settings(values, int(user["id"]) if user else None)
        except (TypeError, ValueError, RuntimeError) as exc:
            flash(str(exc), "error")
            return redirect(url_for("inventario_saude"))
        except sqlite3.Error:
            app.logger.exception("Falha ao salvar configuração de saúde do Inventário TI")
            flash("Não foi possível salvar a configuração. Consulte o log técnico do servidor.", "error")
            return redirect(url_for("inventario_saude"))

        try:
            result = evaluate_inventory_health()
            with get_db() as conn:
                log_event(
                    conn,
                    None,
                    "Inventário TI",
                    "inventario_saude_configuracao",
                    (
                        "Configuração das regras de saúde técnica atualizada. "
                        f"Reavaliação: {result['abertas']} nova(s), {result['resolvidas']} resolvida(s)."
                    ),
                    usuario_id=int(user["id"]) if user else None,
                    usuario_username=str(user["username"]) if user else None,
                )
                conn.commit()
            flash("Configuração salva e computadores reavaliados.", "success")
        except (RuntimeError, sqlite3.Error):
            app.logger.exception("Configuração salva, mas a reavaliação da saúde técnica falhou")
            flash(
                "A configuração foi salva, mas a reavaliação não foi concluída. Consulte o log técnico do servidor.",
                "warning",
            )
        return redirect(url_for("inventario_saude"))

    @app.route("/inventario/saude/reavaliar", methods=["POST"])
    @admin_required
    def inventario_saude_reavaliar():
        user = current_user()
        try:
            result = evaluate_inventory_health()
            with get_db() as conn:
                log_event(
                    conn,
                    None,
                    "Inventário TI",
                    "inventario_saude",
                    (
                        f"Saúde técnica reavaliada: {result['computadores']} computador(es), "
                        f"{result['abertas']} nova(s), {result['atualizadas']} atualizada(s) e "
                        f"{result['resolvidas']} resolvida(s)."
                    ),
                    usuario_id=int(user["id"]) if user else None,
                    usuario_username=str(user["username"]) if user else None,
                )
                conn.commit()
            flash(
                (
                    f"Reavaliação concluída: {result['abertas']} nova(s), "
                    f"{result['atualizadas']} atualizada(s) e {result['resolvidas']} resolvida(s)."
                ),
                "success",
            )
        except (RuntimeError, sqlite3.Error):
            app.logger.exception("Falha ao reavaliar saúde técnica do Inventário TI")
            flash("A reavaliação não foi concluída. Consulte o log técnico do servidor.", "error")
        return redirect(url_for("inventario_saude"))

    @app.route("/inventario/saude/resolver", methods=["POST"])
    @admin_required
    def inventario_saude_resolver():
        user = current_user()
        try:
            total = resolve_health_occurrences(
                request.form.getlist("ocorrencia_id"),
                user_id=int(user["id"]) if user else None,
                username=str(user["username"]) if user else None,
            )
            flash(f"{total} ocorrência(s) marcada(s) como resolvida(s).", "success")
        except ValueError as exc:
            flash(str(exc), "error")
        except sqlite3.Error:
            app.logger.exception("Falha ao resolver ocorrências de saúde do Inventário TI")
            flash("Não foi possível resolver as ocorrências. Consulte o log técnico do servidor.", "error")
        return redirect(url_for("inventario_saude"))

    @app.route("/inventario/saude/exportar/<fmt>")
    @admin_required
    def inventario_saude_exportar(fmt: str):
        filters = normalize_health_filters(request.args)
        rows = list_health_occurrences(filters, limit=5000)
        fmt = str(fmt or "").strip().lower()
        if fmt == "csv":
            payload = make_health_csv(rows)
            extension = "csv"
            mimetype = "text/csv; charset=utf-8"
        elif fmt == "xlsx":
            payload = make_health_xlsx(rows, filters)
            extension = "xlsx"
            mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            flash("Formato de exportação inválido.", "error")
            return redirect(url_for("inventario_saude", **filters))

        user = current_user()
        with get_db() as conn:
            log_event(
                conn,
                None,
                "Inventário TI",
                "exportacao",
                f"Painel de saúde técnica exportado em {fmt} com {len(rows)} ocorrência(s).",
                usuario_id=int(user["id"]) if user else None,
                usuario_username=str(user["username"]) if user else None,
            )
            conn.commit()
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        return download_response(payload, f"saude_inventario_{stamp}.{extension}", mimetype)
