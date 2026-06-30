import sqlite3

from flask import flash, jsonify, redirect, render_template, request, url_for

from app_core.auth import admin_required, current_user
from app_core.database import get_db
from app_core.events import log_event
from app_core.inventory_automation import (
    cancel_inventory_run,
    delete_inventory_executions,
    collector_environment_status,
    get_active_inventory_execution,
    get_inventory_settings,
    list_inventory_execution_items,
    list_inventory_executions,
    next_scheduled_run,
    request_inventory_run,
    save_inventory_settings,
)
from app_core.inventory_governance import inventory_change_summary
from app_core.inventory_health import health_summary


def _form_bool(name: str) -> bool:
    return request.form.get(name) == "on"


def register_routes(app) -> None:
    @app.route("/inventario")
    @admin_required
    def inventario():
        settings = get_inventory_settings()
        executions = list_inventory_executions(40)
        active_execution = get_active_inventory_execution()
        active_items = (
            list_inventory_execution_items(int(active_execution["id"]))
            if active_execution
            else []
        )
        environment = collector_environment_status()
        return render_template(
            "inventario.html",
            settings=settings,
            executions=executions,
            active_execution=active_execution,
            active_items=active_items,
            environment=environment,
            next_run=next_scheduled_run(settings),
            approval_summary=inventory_change_summary(),
            health_summary_data=health_summary(),
        )

    @app.route("/inventario/configuracao", methods=["POST"])
    @admin_required
    def inventario_configuracao_salvar():
        user = current_user()
        values = {
            "ativo": _form_bool("ativo"),
            "horarios_json": request.form.get("horarios_json", ""),
            "dias_semana": request.form.getlist("dias_semana"),
            "create_new": _form_bool("create_new"),
            "update_nome": _form_bool("update_nome"),
            "update_ip": _form_bool("update_ip"),
            "update_responsavel": _form_bool("update_responsavel"),
            "update_sistema": _form_bool("update_sistema"),
            "update_tecnicos": _form_bool("update_tecnicos"),
            "import_users": _form_bool("import_users"),
            "somente_ip_valido": _form_bool("somente_ip_valido"),
            "default_setor": request.form.get("default_setor", ""),
            "default_celula": request.form.get("default_celula", ""),
            "default_criticidade": request.form.get("default_criticidade", "Normal"),
            "default_porta": request.form.get("default_porta", "5900"),
            "default_ativo": _form_bool("default_ativo"),
        }
        try:
            save_inventory_settings(values, int(user["id"]) if user else None)
            flash("Configuração da coleta automática salva.", "success")
        except (TypeError, ValueError, RuntimeError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("inventario"))

    @app.route("/inventario/executar", methods=["POST"])
    @admin_required
    def inventario_executar():
        user = current_user()
        created, message, _ = request_inventory_run(
            "manual",
            user_id=int(user["id"]) if user else None,
            username=str(user["username"]) if user else None,
        )
        flash(message, "success" if created else "warning")
        return redirect(url_for("inventario"))

    @app.route("/inventario/executar/<int:execution_id>/cancelar", methods=["POST"])
    @admin_required
    def inventario_cancelar(execution_id: int):
        user = current_user()
        cancelled, message = cancel_inventory_run(
            execution_id,
            int(user["id"]) if user else None,
        )
        flash(message, "success" if cancelled else "warning")
        return redirect(url_for("inventario"))

    @app.route("/inventario/historico/excluir", methods=["POST"])
    @admin_required
    def inventario_historico_excluir():
        user = current_user()
        scope = str(request.form.get("escopo") or "selecionados").strip().lower()
        raw_ids = request.form.getlist("execucao_id")
        ids = [int(value) for value in raw_ids if str(value).isdigit() and int(value) > 0]
        if scope not in {"selecionados", "todos"}:
            flash("Escopo inválido para exclusão do histórico.", "error")
            return redirect(url_for("inventario"))
        if scope == "selecionados" and not ids:
            flash("Selecione pelo menos uma execução para excluir.", "warning")
            return redirect(url_for("inventario"))

        try:
            deleted, skipped = delete_inventory_executions(ids, delete_all=scope == "todos")
        except sqlite3.Error:
            app.logger.exception("Falha ao excluir histórico do Inventário TI")
            flash("Não foi possível excluir o histórico. Consulte o log técnico do servidor.", "error")
            return redirect(url_for("inventario"))

        try:
            with get_db() as conn:
                log_event(
                    conn,
                    None,
                    "Inventário TI",
                    "limpeza_inventario",
                    (
                        f"Administrador removeu {deleted} execução(ões) do histórico do Inventário TI. "
                        f"Escopo: {scope}; protegidas/ignoradas: {skipped}."
                    ),
                    usuario_id=int(user["id"]) if user else None,
                    usuario_username=str(user["username"]) if user else None,
                )
                conn.commit()
        except sqlite3.Error:
            app.logger.exception("Histórico excluído, mas a auditoria da limpeza do Inventário TI falhou")

        if deleted:
            suffix = f" {skipped} execução(ões) ativa(s) ou inválida(s) foram preservadas." if skipped else ""
            flash(f"{deleted} execução(ões) excluída(s) do histórico.{suffix}", "success")
        else:
            suffix = f" {skipped} execução(ões) ativa(s) foram preservadas." if skipped else ""
            flash(f"Nenhuma execução finalizada pôde ser excluída.{suffix}", "warning")
        return redirect(url_for("inventario"))

    @app.route("/inventario/status")
    @admin_required
    def inventario_status():
        executions = list_inventory_executions(1)
        latest = executions[0] if executions else None
        active = get_active_inventory_execution()
        def compact(item):
            if not item:
                return None
            total = int(item.get("total_alvos") or 0)
            successes = int(item.get("coleta_sucessos") or 0)
            failures = int(item.get("coleta_falhas") or 0)
            completed = successes + failures
            return {
                "id": item.get("id"),
                "status": item.get("status"),
                "mensagem": item.get("mensagem"),
                "iniciado_em": item.get("iniciado_em"),
                "finalizado_em": item.get("finalizado_em"),
                "total_alvos": total,
                "coleta_sucessos": successes,
                "coleta_falhas": failures,
                "concluidos": completed,
                "percentual": round((completed / total) * 100, 1) if total else 0,
            }

        active_compact = compact(active)
        active_items = (
            list_inventory_execution_items(int(active["id"]))
            if active
            else []
        )

        return jsonify(
            {
                "ok": True,
                "active": active_compact,
                "items": active_items,
                "latest": compact(latest),
                "signature": (
                    f"{latest.get('id')}:{latest.get('status')}:{latest.get('finalizado_em') or ''}"
                    if latest
                    else "empty"
                ),
            }
        )