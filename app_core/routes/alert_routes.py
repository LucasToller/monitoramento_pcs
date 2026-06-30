from __future__ import annotations

from datetime import datetime, timedelta
import threading

from flask import flash, g, redirect, render_template, request, url_for

from app_core.alert_engine import (
    PROBLEM_TYPES,
    WEEKDAYS,
    close_rule_incidents,
    encode_text_list,
    encode_weekdays,
    expire_alert_silences,
    get_alert_dashboard,
    record_delivery_attempt,
    rule_to_dict,
    run_alert_engine_once,
    test_alert_rule,
)
from app_core.auth import admin_required
from app_core.database import get_db
from app_core.email_alerts import (
    build_email_channel_view,
    decode_email_list,
    deliver_pending_email_notifications,
    encode_email_list,
    get_email_channel_config,
    normalize_email_list,
    safe_smtp_error,
    save_email_channel_config,
    send_email_message,
    validate_email_config_form,
)
from app_core.events import log_event
from app_core.teams_alerts import (
    build_teams_channel_view,
    deliver_pending_teams_notifications,
    get_teams_channel_config,
    save_teams_channel_config,
    validate_teams_config_form,
)
from app_core.utils import now_str


def _parse_int(name: str, minimum: int, maximum: int, errors: dict[str, str]) -> int | None:
    raw = (request.form.get(name) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        errors[name] = "Informe um número inteiro válido."
        return None
    if value < minimum or value > maximum:
        errors[name] = f"Informe um valor entre {minimum} e {maximum}."
        return None
    return value


def _parse_float(name: str, minimum: float, maximum: float, errors: dict[str, str]) -> float | None:
    raw = (request.form.get(name) or "").strip().replace(",", ".")
    try:
        value = float(raw)
    except ValueError:
        errors[name] = "Informe um número válido."
        return None
    if value < minimum or value > maximum:
        errors[name] = f"Informe um valor entre {minimum:g} e {maximum:g}."
        return None
    return value


def _valid_time(value: str) -> bool:
    try:
        datetime.strptime(value, "%H:%M")
        return True
    except ValueError:
        return False


def _rule_form_context(rule=None, errors=None):
    with get_db() as conn:
        groups = conn.execute(
            "SELECT id, nome, ativo FROM alerta_grupos_destinatarios ORDER BY ativo DESC, nome"
        ).fetchall()
        categories = [row[0] for row in conn.execute(
            "SELECT DISTINCT categoria FROM computadores WHERE TRIM(COALESCE(categoria, '')) <> '' ORDER BY categoria"
        ).fetchall()]
        sectors = [row[0] for row in conn.execute(
            "SELECT DISTINCT setor FROM computadores WHERE TRIM(COALESCE(setor, '')) <> '' ORDER BY setor"
        ).fetchall()]
    return {
        "rule": rule_to_dict(rule) if rule is not None else None,
        "groups": groups,
        "categories": categories,
        "sectors": sectors,
        "criticalities": ["Crítica", "Alta", "Normal", "Baixa"],
        "problem_types": PROBLEM_TYPES,
        "weekdays": WEEKDAYS,
        "errors": errors or {},
    }


def _save_rule(rule_id: int | None = None):
    errors: dict[str, str] = {}
    name = (request.form.get("nome") or "").strip()
    problem_type = (request.form.get("tipo_problema") or "").strip()
    group_raw = (request.form.get("grupo_destinatario_id") or "").strip()
    active = 1 if request.form.get("ativo") == "on" else 0
    if not name:
        errors["nome"] = "Informe o nome da regra."
    elif len(name) > 120:
        errors["nome"] = "Use no máximo 120 caracteres."
    if problem_type not in PROBLEM_TYPES:
        errors["tipo_problema"] = "Selecione um tipo de problema válido."
    try:
        group_id = int(group_raw)
    except ValueError:
        group_id = 0
        errors["grupo_destinatario_id"] = "Selecione um grupo de destinatários."

    minimum_failures = _parse_int("minimo_falhas", 1, 10000, errors)
    minimum_duration = _parse_int("duracao_minima_segundos", 0, 86400, errors)
    resend_minutes = _parse_int("intervalo_reenvio_minutos", 1, 10080, errors)
    observation_minutes = _parse_int("janela_observacao_minutos", 1, 1440, errors)

    threshold = None
    if problem_type in PROBLEM_TYPES and PROBLEM_TYPES[problem_type]["uses_threshold"]:
        maximum = 100.0 if problem_type == "perda_pacotes_elevada" else 10000.0
        threshold = _parse_float("limite_valor", 0.1, maximum, errors)

    start_time = (request.form.get("horario_inicio") or "00:00").strip()
    end_time = (request.form.get("horario_fim") or "23:59").strip()
    if not _valid_time(start_time):
        errors["horario_inicio"] = "Informe um horário válido."
    if not _valid_time(end_time):
        errors["horario_fim"] = "Informe um horário válido."

    weekdays = request.form.getlist("dias_semana")
    if not weekdays:
        errors["dias_semana"] = "Selecione pelo menos um dia da semana."

    criticalities = request.form.getlist("criticidades")
    categories = request.form.getlist("categorias")
    sectors = request.form.getlist("setores")

    with get_db() as conn:
        if group_id and conn.execute(
            "SELECT 1 FROM alerta_grupos_destinatarios WHERE id = ?", (group_id,)
        ).fetchone() is None:
            errors["grupo_destinatario_id"] = "Grupo de destinatários não encontrado."
        duplicate = conn.execute(
            "SELECT id FROM alerta_regras WHERE LOWER(nome) = LOWER(?) AND id <> COALESCE(?, 0)",
            (name, rule_id),
        ).fetchone() if name else None
        if duplicate:
            errors["nome"] = "Já existe uma regra com este nome."

        if errors:
            rule = conn.execute("SELECT * FROM alerta_regras WHERE id = ?", (rule_id,)).fetchone() if rule_id else None
            return render_template("alerta_regra_form.html", **_rule_form_context(rule, errors)), 400

        timestamp = now_str()
        values = (
            name,
            problem_type,
            active,
            group_id,
            encode_text_list(criticalities),
            encode_text_list(categories),
            encode_text_list(sectors),
            minimum_failures,
            minimum_duration,
            resend_minutes,
            observation_minutes,
            threshold,
            start_time,
            end_time,
            encode_weekdays(weekdays),
            timestamp,
            int(g.user["id"]),
        )
        if rule_id is None:
            cursor = conn.execute(
                """
                INSERT INTO alerta_regras (
                    nome, tipo_problema, ativo, grupo_destinatario_id, criticidades,
                    categorias, setores, minimo_falhas, duracao_minima_segundos,
                    intervalo_reenvio_minutos, janela_observacao_minutos, limite_valor,
                    horario_inicio, horario_fim, dias_semana, criado_em, atualizado_em,
                    atualizado_por
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (*values[:-2], timestamp, timestamp, values[-1]),
            )
            rule_id = int(cursor.lastrowid)
            description = f"Regra de alerta criada: {name}."
        else:
            previous = conn.execute("SELECT ativo FROM alerta_regras WHERE id = ?", (rule_id,)).fetchone()
            if previous is None:
                flash("Regra de alerta não encontrada.", "error")
                return redirect(url_for("alertas"))
            conn.execute(
                """
                UPDATE alerta_regras
                SET nome = ?, tipo_problema = ?, ativo = ?, grupo_destinatario_id = ?,
                    criticidades = ?, categorias = ?, setores = ?, minimo_falhas = ?,
                    duracao_minima_segundos = ?, intervalo_reenvio_minutos = ?,
                    janela_observacao_minutos = ?, limite_valor = ?, horario_inicio = ?,
                    horario_fim = ?, dias_semana = ?, atualizado_em = ?, atualizado_por = ?
                WHERE id = ?
                """,
                (*values, rule_id),
            )
            closed = close_rule_incidents(
                conn,
                rule_id,
                "Regra atualizada pelo administrador; uma nova avaliação será iniciada.",
            )
            description = (
                f"Regra de alerta atualizada: {name}. "
                f"Incidentes em andamento encerrados para reavaliação: {closed}."
            )
        log_event(conn, None, "Alertas", "alerta_configuracao", description)
        conn.commit()

    flash("Regra de alerta salva.", "success")
    return redirect(url_for("alertas"))


def _group_form_context(group=None, errors=None):
    data = dict(group) if group is not None else None
    if data:
        data["emails_para_lista"] = decode_email_list(data.get("emails_para"))
        data["emails_cc_lista"] = decode_email_list(data.get("emails_cc"))
    return {"group": data, "errors": errors or {}}


def _save_group(group_id: int | None = None):
    errors: dict[str, str] = {}
    name = (request.form.get("nome") or "").strip()
    description = (request.form.get("descricao") or "").strip()
    active = 1 if request.form.get("ativo") == "on" else 0
    teams_active = 1 if request.form.get("teams_ativo") == "on" else 0

    if not name:
        errors["nome"] = "Informe o nome do grupo."
    elif len(name) > 80:
        errors["nome"] = "Use no máximo 80 caracteres."
    if len(description) > 500:
        errors["descricao"] = "Use no máximo 500 caracteres."

    try:
        emails_to = normalize_email_list(request.form.get("emails_para") or "")
    except ValueError as exc:
        emails_to = []
        errors["emails_para"] = str(exc)
    try:
        emails_cc = normalize_email_list(request.form.get("emails_cc") or "")
    except ValueError as exc:
        emails_cc = []
        errors["emails_cc"] = str(exc)

    duplicates = {address.casefold() for address in emails_to} & {address.casefold() for address in emails_cc}
    if duplicates:
        errors["emails_cc"] = "O mesmo endereço não pode ficar em Para e Cc."

    with get_db() as conn:
        duplicate = conn.execute(
            "SELECT id FROM alerta_grupos_destinatarios WHERE LOWER(nome) = LOWER(?) AND id <> COALESCE(?, 0)",
            (name, group_id),
        ).fetchone() if name else None
        if duplicate:
            errors["nome"] = "Já existe um grupo com este nome."

        if errors:
            group = conn.execute(
                "SELECT * FROM alerta_grupos_destinatarios WHERE id = ?", (group_id,)
            ).fetchone() if group_id else None
            return render_template("alerta_grupo_form.html", **_group_form_context(group, errors)), 400

        timestamp = now_str()
        if group_id is None:
            conn.execute(
                """
                INSERT INTO alerta_grupos_destinatarios (
                    nome, descricao, emails_para, emails_cc, teams_ativo, ativo,
                    criado_em, atualizado_em, atualizado_por
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    description,
                    encode_email_list(emails_to),
                    encode_email_list(emails_cc),
                    teams_active,
                    active,
                    timestamp,
                    timestamp,
                    int(g.user["id"]),
                ),
            )
            action = "criado"
        else:
            existing = conn.execute(
                "SELECT id FROM alerta_grupos_destinatarios WHERE id = ?", (group_id,)
            ).fetchone()
            if existing is None:
                flash("Grupo de destinatários não encontrado.", "error")
                return redirect(url_for("alertas"))
            if not active:
                active_rules = conn.execute(
                    "SELECT COUNT(*) FROM alerta_regras WHERE grupo_destinatario_id = ? AND ativo = 1",
                    (group_id,),
                ).fetchone()[0]
                if active_rules:
                    flash("Desative primeiro as regras ativas vinculadas a este grupo.", "error")
                    return render_template(
                        "alerta_grupo_form.html",
                        **_group_form_context(
                            conn.execute(
                                "SELECT * FROM alerta_grupos_destinatarios WHERE id = ?", (group_id,)
                            ).fetchone()
                        ),
                    ), 400
            conn.execute(
                """
                UPDATE alerta_grupos_destinatarios
                SET nome = ?, descricao = ?, emails_para = ?, emails_cc = ?,
                    teams_ativo = ?, ativo = ?, atualizado_em = ?, atualizado_por = ?
                WHERE id = ?
                """,
                (
                    name,
                    description,
                    encode_email_list(emails_to),
                    encode_email_list(emails_cc),
                    teams_active,
                    active,
                    timestamp,
                    int(g.user["id"]),
                    group_id,
                ),
            )
            action = "atualizado"

        log_event(
            conn,
            None,
            "Alertas",
            "alerta_configuracao",
            f"Grupo de destinatários {action}: {name}. Para: {len(emails_to)}; Cc: {len(emails_cc)}; "
            f"Teams: {'ativo' if teams_active else 'desativado'}.",
        )
        conn.commit()

    flash(f"Grupo de destinatários {action}.", "success")
    return redirect(url_for("alertas"))


def _selected_ids(field_name: str) -> list[int]:
    result: list[int] = []
    for raw in request.form.getlist(field_name):
        try:
            value = int(raw)
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in result:
            result.append(value)
    return result


def _silence_form_context(silence=None, errors=None, values=None):
    data = dict(silence) if silence is not None else {}
    if values:
        data.update(values)

    for field in ("inicio_em", "fim_em"):
        raw = str(data.get(field) or "").strip()
        if raw:
            try:
                parsed = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                try:
                    parsed = datetime.strptime(raw, "%Y-%m-%dT%H:%M")
                except ValueError:
                    continue
            data[field] = parsed.strftime("%Y-%m-%dT%H:%M")

    with get_db() as conn:
        rules = conn.execute(
            "SELECT id, nome, ativo FROM alerta_regras ORDER BY ativo DESC, nome"
        ).fetchall()
        computers = conn.execute(
            """
            SELECT id, nome, categoria, setor
            FROM computadores
            WHERE ativo = 1 AND COALESCE(ping_ativo, 1) = 1
            ORDER BY nome
            """
        ).fetchall()
        categories = [
            row[0]
            for row in conn.execute(
                """
                SELECT DISTINCT categoria
                FROM computadores
                WHERE TRIM(COALESCE(categoria, '')) <> ''
                ORDER BY categoria
                """
            ).fetchall()
        ]
        sectors = [
            row[0]
            for row in conn.execute(
                """
                SELECT DISTINCT setor
                FROM computadores
                WHERE TRIM(COALESCE(setor, '')) <> ''
                ORDER BY setor
                """
            ).fetchall()
        ]
    return {
        "silence": data,
        "rules": rules,
        "computers": computers,
        "categories": categories,
        "sectors": sectors,
        "errors": errors or {},
    }


def _parse_silence_form(conn) -> tuple[dict, dict[str, str]]:
    errors: dict[str, str] = {}
    name = (request.form.get("nome") or "").strip()
    reason = (request.form.get("motivo") or "").strip()
    start_raw = (request.form.get("inicio_em") or "").strip()
    end_raw = (request.form.get("fim_em") or "").strip()

    if not name:
        errors["nome"] = "Informe o nome do silenciamento."
    elif len(name) > 120:
        errors["nome"] = "Use no máximo 120 caracteres."
    if not reason:
        errors["motivo"] = "Informe o motivo do silenciamento."
    elif len(reason) > 500:
        errors["motivo"] = "Use no máximo 500 caracteres."

    start = None
    end = None
    try:
        start = datetime.strptime(start_raw, "%Y-%m-%dT%H:%M")
    except ValueError:
        errors["inicio_em"] = "Informe uma data e hora inicial válidas."
    try:
        end = datetime.strptime(end_raw, "%Y-%m-%dT%H:%M")
    except ValueError:
        errors["fim_em"] = "Informe uma data e hora final válidas."

    if start and end:
        if end <= start:
            errors["fim_em"] = "O fim deve ser posterior ao início."
        elif end <= datetime.now():
            errors["fim_em"] = "O fim do silenciamento deve estar no futuro."
        elif end - start > timedelta(days=365):
            errors["fim_em"] = "O silenciamento não pode ultrapassar 365 dias."

    def optional_id(field: str) -> int | None:
        value = (request.form.get(field) or "").strip()
        return int(value) if value.isdigit() else None

    rule_id = optional_id("regra_id")
    computer_id = optional_id("computador_id")
    category = (request.form.get("categoria") or "").strip() or None
    sector = (request.form.get("setor") or "").strip() or None

    if rule_id is not None and conn.execute(
        "SELECT 1 FROM alerta_regras WHERE id = ?", (rule_id,)
    ).fetchone() is None:
        errors["regra_id"] = "Regra de alerta não encontrada."
    if computer_id is not None and conn.execute(
        "SELECT 1 FROM computadores WHERE id = ?", (computer_id,)
    ).fetchone() is None:
        errors["computador_id"] = "Computador não encontrado."

    data = {
        "nome": name,
        "motivo": reason,
        "inicio_em": start_raw,
        "fim_em": end_raw,
        "regra_id": rule_id,
        "computador_id": computer_id,
        "categoria": category,
        "setor": sector,
        "inicio": start,
        "fim": end,
    }
    return data, errors


def register_routes(app) -> None:
    @app.route("/alertas")
    @admin_required
    def alertas():
        with get_db() as conn:
            if expire_alert_silences(conn):
                conn.commit()
            dashboard = get_alert_dashboard(conn)
            email_channel = build_email_channel_view(conn)
            teams_channel = build_teams_channel_view(conn)
        return render_template(
            "alertas.html",
            **dashboard,
            email_channel=email_channel,
            teams_channel=teams_channel,
            problem_types=PROBLEM_TYPES,
        )

    @app.route("/alertas/motor/executar", methods=["POST"])
    @admin_required
    def alertas_executar_motor():
        result = run_alert_engine_once(force=True)
        flash(
            "Motor executado: "
            f"{result['evaluations']} avaliação(ões), {result['opened']} alerta(s) aberto(s), "
            f"{result['recovered']} recuperação(ões), {result['unknown']} estado(s) sem dados atuais, "
            f"{result['email_sent']} e-mail(s) enviado(s), {result['email_failed']} falha(s) SMTP, "
            f"{result['teams_sent']} mensagem(ns) no Teams e {result['teams_failed']} falha(s) Teams.",
            "success" if not result["email_failed"] and not result["teams_failed"] else "warning",
        )
        return redirect(url_for("alertas"))

    @app.route("/alertas/regras/nova", methods=["GET", "POST"])
    @admin_required
    def alerta_regra_nova():
        if request.method == "POST":
            return _save_rule()
        return render_template("alerta_regra_form.html", **_rule_form_context())

    @app.route("/alertas/regras/<int:rule_id>/editar", methods=["GET", "POST"])
    @admin_required
    def alerta_regra_editar(rule_id: int):
        if request.method == "POST":
            return _save_rule(rule_id)
        with get_db() as conn:
            rule = conn.execute("SELECT * FROM alerta_regras WHERE id = ?", (rule_id,)).fetchone()
        if rule is None:
            flash("Regra de alerta não encontrada.", "error")
            return redirect(url_for("alertas"))
        return render_template("alerta_regra_form.html", **_rule_form_context(rule))

    @app.route("/alertas/regras/<int:rule_id>/alternar", methods=["POST"])
    @admin_required
    def alerta_regra_alternar(rule_id: int):
        with get_db() as conn:
            rule = conn.execute("SELECT id, nome, ativo FROM alerta_regras WHERE id = ?", (rule_id,)).fetchone()
            if rule is None:
                flash("Regra de alerta não encontrada.", "error")
                return redirect(url_for("alertas"))
            new_state = 0 if rule["ativo"] else 1
            conn.execute(
                "UPDATE alerta_regras SET ativo = ?, atualizado_em = ?, atualizado_por = ? WHERE id = ?",
                (new_state, now_str(), int(g.user["id"]), rule_id),
            )
            closed = 0
            if not new_state:
                closed = close_rule_incidents(conn, rule_id, "Regra desativada pelo administrador.")
            log_event(
                conn,
                None,
                "Alertas",
                "alerta_configuracao",
                f"Regra '{rule['nome']}' {'ativada' if new_state else 'desativada'}. Incidentes encerrados: {closed}.",
            )
            conn.commit()
        flash(f"Regra {'ativada' if new_state else 'desativada'}.", "success")
        return redirect(url_for("alertas"))

    @app.route("/alertas/regras/<int:rule_id>/excluir", methods=["POST"])
    @admin_required
    def alerta_regra_excluir(rule_id: int):
        with get_db() as conn:
            rule = conn.execute("SELECT id, nome FROM alerta_regras WHERE id = ?", (rule_id,)).fetchone()
            if rule is None:
                flash("Regra de alerta não encontrada.", "error")
                return redirect(url_for("alertas"))
            counts = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM alerta_incidentes WHERE regra_id = ?) AS incidentes,
                    (SELECT COUNT(*) FROM alerta_silenciamentos WHERE regra_id = ?) AS silenciamentos,
                    (SELECT COUNT(*) FROM alerta_notificacoes WHERE regra_id = ?) AS notificacoes
                """,
                (rule_id, rule_id, rule_id),
            ).fetchone()
            log_event(
                conn,
                None,
                "Alertas",
                "alerta_configuracao",
                f"Regra excluída: {rule['nome']}. Incidentes removidos: {counts['incidentes']}; "
                f"silenciamentos removidos: {counts['silenciamentos']}; notificações preservadas para auditoria: "
                f"{counts['notificacoes']}.",
            )
            conn.execute("DELETE FROM alerta_regras WHERE id = ?", (rule_id,))
            conn.commit()
        flash("Regra de alerta excluída.", "success")
        return redirect(url_for("alertas"))

    @app.route("/alertas/regras/<int:rule_id>/testar", methods=["POST"])
    @admin_required
    def alerta_regra_testar(rule_id: int):
        computer_raw = (request.form.get("computador_id") or "").strip()
        computer_id = int(computer_raw) if computer_raw.isdigit() else None
        try:
            with get_db() as conn:
                result = test_alert_rule(conn, rule_id, computer_id)
                log_event(conn, None, "Alertas", "alerta_teste", result["message"])
                conn.commit()
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("alertas"))
        flash(result["message"], "success" if result["status"] == "sucesso" else "info")
        return redirect(url_for("alertas"))

    @app.route("/alertas/grupos/novo", methods=["GET", "POST"])
    @admin_required
    def alerta_grupo_novo():
        if request.method == "POST":
            return _save_group()
        return render_template("alerta_grupo_form.html", **_group_form_context())

    @app.route("/alertas/grupos/<int:group_id>/editar", methods=["GET", "POST"])
    @admin_required
    def alerta_grupo_editar(group_id: int):
        if request.method == "POST":
            return _save_group(group_id)
        with get_db() as conn:
            group = conn.execute(
                "SELECT * FROM alerta_grupos_destinatarios WHERE id = ?", (group_id,)
            ).fetchone()
        if group is None:
            flash("Grupo de destinatários não encontrado.", "error")
            return redirect(url_for("alertas"))
        return render_template("alerta_grupo_form.html", **_group_form_context(group))

    @app.route("/alertas/grupos/<int:group_id>/alternar", methods=["POST"])
    @admin_required
    def alerta_grupo_alternar(group_id: int):
        with get_db() as conn:
            group = conn.execute(
                "SELECT id, nome, ativo FROM alerta_grupos_destinatarios WHERE id = ?", (group_id,)
            ).fetchone()
            if group is None:
                flash("Grupo de destinatários não encontrado.", "error")
                return redirect(url_for("alertas"))
            new_state = 0 if group["ativo"] else 1
            if not new_state:
                active_rules = conn.execute(
                    "SELECT COUNT(*) FROM alerta_regras WHERE grupo_destinatario_id = ? AND ativo = 1",
                    (group_id,),
                ).fetchone()[0]
                if active_rules:
                    flash("Desative primeiro as regras ativas vinculadas a este grupo.", "error")
                    return redirect(url_for("alertas"))
            conn.execute(
                "UPDATE alerta_grupos_destinatarios SET ativo = ?, atualizado_em = ?, atualizado_por = ? WHERE id = ?",
                (new_state, now_str(), int(g.user["id"]), group_id),
            )
            log_event(
                conn,
                None,
                "Alertas",
                "alerta_configuracao",
                f"Grupo de destinatários '{group['nome']}' {'ativado' if new_state else 'desativado'}.",
            )
            conn.commit()
        flash(f"Grupo {'ativado' if new_state else 'desativado'}.", "success")
        return redirect(url_for("alertas"))

    @app.route("/alertas/grupos/<int:group_id>/excluir", methods=["POST"])
    @admin_required
    def alerta_grupo_excluir(group_id: int):
        with get_db() as conn:
            group = conn.execute(
                "SELECT id, nome FROM alerta_grupos_destinatarios WHERE id = ?", (group_id,)
            ).fetchone()
            if group is None:
                flash("Grupo de destinatários não encontrado.", "error")
                return redirect(url_for("alertas"))

            counts = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM alerta_grupos_destinatarios) AS grupos,
                    (SELECT COUNT(*) FROM alerta_regras WHERE grupo_destinatario_id = ?) AS regras,
                    (SELECT COUNT(*) FROM alerta_incidentes WHERE grupo_destinatario_id = ?) AS incidentes,
                    (SELECT COUNT(*) FROM alerta_notificacoes WHERE grupo_destinatario_id = ?) AS notificacoes
                """,
                (group_id, group_id, group_id),
            ).fetchone()

            if counts["regras"]:
                flash(
                    f"Não é possível excluir o grupo '{group['nome']}'. Reatribua ou exclua primeiro "
                    f"as {counts['regras']} regra(s) vinculada(s).",
                    "error",
                )
                return redirect(url_for("alertas"))

            if counts["incidentes"]:
                flash(
                    f"Não é possível excluir o grupo '{group['nome']}' enquanto houver "
                    f"{counts['incidentes']} incidente(s) vinculado(s).",
                    "error",
                )
                return redirect(url_for("alertas"))

            if counts["grupos"] <= 1:
                flash(
                    "O sistema precisa manter pelo menos um grupo de destinatários. "
                    "Crie outro grupo antes de excluir este.",
                    "error",
                )
                return redirect(url_for("alertas"))

            log_event(
                conn,
                None,
                "Alertas",
                "alerta_configuracao",
                f"Grupo de destinatários excluído: {group['nome']}. "
                f"Notificações históricas preservadas: {counts['notificacoes']}.",
            )
            conn.execute("DELETE FROM alerta_grupos_destinatarios WHERE id = ?", (group_id,))
            conn.commit()

        flash("Grupo de destinatários excluído.", "success")
        return redirect(url_for("alertas"))

    @app.route("/alertas/email", methods=["GET", "POST"])
    @admin_required
    def alerta_email_configuracao():
        errors: dict[str, str] = {}
        if request.method == "POST":
            cleaned, errors = validate_email_config_form(request.form)
            if not errors:
                with get_db() as conn:
                    save_email_channel_config(conn, cleaned, int(g.user["id"]))
                    log_event(
                        conn,
                        None,
                        "Alertas",
                        "alerta_configuracao",
                        "Canal SMTP atualizado. "
                        f"Ativo: {'sim' if cleaned['ativo'] else 'não'}; servidor: "
                        f"{cleaned['host']}:{cleaned['porta']}; segurança: {cleaned['seguranca']}.",
                    )
                    conn.commit()
                flash("Configuração SMTP salva. A senha continua sendo lida somente do arquivo .env.", "success")
                return redirect(url_for("alerta_email_configuracao"))
            flash("Revise os campos destacados antes de salvar.", "error")

        with get_db() as conn:
            email_channel = build_email_channel_view(conn)
            groups = []
            for row in conn.execute(
                "SELECT id, nome, emails_para, emails_cc, ativo FROM alerta_grupos_destinatarios ORDER BY ativo DESC, nome"
            ).fetchall():
                item = dict(row)
                item["emails_para_lista"] = decode_email_list(item.get("emails_para"))
                item["emails_cc_lista"] = decode_email_list(item.get("emails_cc"))
                groups.append(item)
        return render_template(
            "alerta_email_config.html",
            email_channel=email_channel,
            groups=groups,
            errors=errors,
        ), 400 if errors else 200

    @app.route("/alertas/email/testar", methods=["POST"])
    @admin_required
    def alerta_email_testar():
        recipient_raw = (request.form.get("destinatarios") or "").strip()
        cc_raw = (request.form.get("cc") or "").strip()
        try:
            recipients = normalize_email_list(recipient_raw)
            cc_recipients = normalize_email_list(cc_raw)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("alerta_email_configuracao"))
        if not recipients and not cc_recipients:
            flash("Informe pelo menos um destinatário para o teste.", "error")
            return redirect(url_for("alerta_email_configuracao"))

        with get_db() as conn:
            config = get_email_channel_config(conn)
        subject = "[TESTE SMTP] Canal de alertas"
        message = (
            "Este é um envio de teste do canal SMTP do sistema de monitoramento.\n\n"
            f"Servidor configurado: {config.host}:{config.port}\n"
            f"Segurança: {config.security}\n"
            f"Executado por: {g.user['username']}\n"
            f"Data/hora: {now_str()}\n\n"
            "Se esta mensagem foi recebida, a conexão, o remetente e os destinatários estão funcionando."
        )

        status = "enviado"
        error = None
        sent_at = None
        message_id = None
        duration_ms = None
        try:
            result = send_email_message(
                config,
                to_addresses=recipients,
                cc_addresses=cc_recipients,
                subject=subject,
                text_body=message,
                event_type="teste_smtp",
                context={
                    "generated_at": now_str(),
                    "computer_name": "Canal SMTP",
                    "criticality": "Validação",
                    "rule_name": "Teste de envio",
                    "status_label": "TESTE ENVIADO",
                    "smtp_server": f"{config.host}:{config.port}",
                    "smtp_security": config.security.upper(),
                    "executed_by": g.user["username"],
                },
            )
            sent_at = now_str()
            message_id = result["message_id"]
            duration_ms = result["duration_ms"]
            if result["refused"]:
                error = "Destinatários recusados: " + ", ".join(result["refused"].keys())
        except Exception as exc:
            status = "falha"
            error = safe_smtp_error(exc, config)

        with get_db() as conn:
            notification_id = record_delivery_attempt(
                conn,
                incident_id=None,
                rule_id=None,
                recipient_group_id=None,
                event_type="teste_smtp",
                channel="email",
                status=status,
                subject=subject,
                message=message,
                error=error,
                sent_at=sent_at,
                to_addresses=recipients,
                cc_addresses=cc_recipients,
            )
            if message_id or duration_ms is not None:
                conn.execute(
                    "UPDATE alerta_notificacoes SET message_id = ?, duracao_ms = ? WHERE id = ?",
                    (message_id, duration_ms, notification_id),
                )
            log_event(
                conn,
                None,
                "Alertas",
                "alerta_teste",
                f"Teste SMTP {'enviado' if status == 'enviado' else 'falhou'} para "
                f"{len(recipients) + len(cc_recipients)} destinatário(s)."
                + (f" Erro: {error}" if error else ""),
            )
            conn.commit()

        if status == "enviado":
            flash("E-mail de teste enviado. Confirme o recebimento e verifique também a pasta de spam.", "success")
        else:
            flash(f"Falha no teste SMTP: {error}", "error")
        return redirect(url_for("alerta_email_configuracao"))

    @app.route("/alertas/email/fila/processar", methods=["POST"])
    @admin_required
    def alerta_email_processar_fila():
        result = deliver_pending_email_notifications(limit=100)
        flash(
            f"Fila processada: {result['sent']} enviado(s), {result['failed']} falha(s) e "
            f"{max(0, result['selected'] - result['sent'] - result['failed'])} pendente(s).",
            "success" if not result["failed"] else "warning",
        )
        return redirect(url_for("alertas"))

    @app.route("/alertas/teams", methods=["GET", "POST"])
    @admin_required
    def alerta_teams_configuracao():
        errors: dict[str, str] = {}
        if request.method == "POST":
            cleaned, errors = validate_teams_config_form(request.form)
            if not errors:
                with get_db() as conn:
                    save_teams_channel_config(conn, cleaned, int(g.user["id"]))
                    log_event(
                        conn,
                        None,
                        "Alertas",
                        "alerta_configuracao",
                        "Canal Microsoft Teams atualizado. "
                        f"Ativo: {'sim' if cleaned['ativo'] else 'não'}; "
                        f"destino: {cleaned['nome_destino']}.",
                    )
                    conn.commit()
                flash(
                    "Configuração do Teams salva. A URL do webhook continua sendo lida somente do arquivo .env.",
                    "success",
                )
                return redirect(url_for("alerta_teams_configuracao"))
            flash("Revise os campos destacados antes de salvar.", "error")

        with get_db() as conn:
            teams_channel = build_teams_channel_view(conn)
            groups = conn.execute(
                """
                SELECT id, nome, ativo, COALESCE(teams_ativo, 1) AS teams_ativo
                FROM alerta_grupos_destinatarios
                ORDER BY ativo DESC, nome
                """
            ).fetchall()
        return render_template(
            "alerta_teams_config.html",
            teams_channel=teams_channel,
            groups=groups,
            errors=errors,
        ), 400 if errors else 200

    @app.route("/alertas/teams/testar", methods=["POST"])
    @admin_required
    def alerta_teams_testar():
        with get_db() as conn:
            config = get_teams_channel_config(conn)
            if not config.enabled:
                flash("Ative o canal Microsoft Teams antes de enviar o teste.", "error")
                return redirect(url_for("alerta_teams_configuracao"))
            if not config.complete:
                flash("A configuração do Microsoft Teams está incompleta. Revise o .env.", "error")
                return redirect(url_for("alerta_teams_configuracao"))

            timestamp = now_str()
            subject = "[TESTE TEAMS] Canal de alertas"
            message = (
                "Teste real do canal Microsoft Teams enfileirado pelo sistema de monitoramento. "
                "Se este cartão foi recebido, o Workflow/webhook está funcionando."
            )
            notification_id = record_delivery_attempt(
                conn,
                incident_id=None,
                rule_id=None,
                recipient_group_id=None,
                event_type="teste_teams",
                channel="teams",
                status="pendente",
                subject=subject,
                message=message,
                error=None,
                to_addresses=[config.destination_name] if config.destination_name else [],
            )
            conn.execute(
                """
                UPDATE alerta_notificacoes
                SET tentativa_numero = 1,
                    ultima_tentativa_em = NULL,
                    proxima_tentativa_em = ?
                WHERE id = ?
                """,
                (timestamp, notification_id),
            )
            log_event(
                conn,
                None,
                "Alertas",
                "alerta_teste",
                f"Teste Microsoft Teams enfileirado para {config.destination_name or 'destino não identificado'}.",
            )
            conn.commit()

        # O envio é feito fora da requisição web. Assim o navegador não fica
        # preso aguardando o Workflow e o teste usa exatamente a mesma fila,
        # timeout e política de retentativas dos alertas automáticos.
        threading.Thread(
            target=deliver_pending_teams_notifications,
            kwargs={"limit": 25},
            name="teams-test-delivery",
            daemon=True,
        ).start()

        flash(
            "Teste do Teams adicionado à fila. O resultado aparecerá no histórico sem bloquear esta página.",
            "success",
        )
        return redirect(url_for("alerta_teams_configuracao"))

    @app.route("/alertas/teams/fila/processar", methods=["POST"])
    @admin_required
    def alerta_teams_processar_fila():
        result = deliver_pending_teams_notifications(limit=100, force=True)
        if result.get("busy"):
            flash(
                "A fila do Teams já está sendo processada em segundo plano. "
                f"Ainda existem {result.get('pending_total', 0)} item(ns) pendente(s).",
                "warning",
            )
        elif not result.get("selected"):
            flash("Não havia item pendente para processar no Teams.", "success")
        else:
            remaining = int(result.get("pending_total", 0))
            message = (
                f"Fila do Teams processada manualmente: {result['selected']} selecionada(s), "
                f"{result['sent']} enviada(s), {result.get('retrying', 0)} reagendada(s), "
                f"{result['failed']} falha(s) definitiva(s) e {remaining} ainda pendente(s)."
            )
            flash(message, "success" if not result["failed"] and not remaining else "warning")
        return redirect(url_for("alertas"))

    @app.route("/alertas/incidentes/limpar", methods=["POST"])
    @admin_required
    def alerta_incidentes_limpar():
        mode = (request.form.get("modo") or "").strip()
        confirmation = (request.form.get("confirmacao") or "").strip().upper()
        deleted = 0
        scope = ""

        with get_db() as conn:
            if mode == "selecionados":
                if confirmation != "EXCLUIR":
                    flash("Confirmação inválida para excluir os incidentes selecionados.", "error")
                    return redirect(url_for("alertas"))
                incident_ids = _selected_ids("incident_ids")
                if not incident_ids:
                    flash("Selecione pelo menos um incidente resolvido ou encerrado.", "error")
                    return redirect(url_for("alertas"))
                placeholders = ",".join("?" for _ in incident_ids)
                cursor = conn.execute(
                    f"""
                    DELETE FROM alerta_incidentes
                    WHERE id IN ({placeholders})
                      AND estado IN ('recuperado', 'encerrado')
                      AND NOT EXISTS (
                          SELECT 1
                          FROM alerta_notificacoes n
                          WHERE n.incidente_id = alerta_incidentes.id
                            AND n.status = 'pendente'
                      )
                    """,
                    incident_ids,
                )
                deleted = int(cursor.rowcount or 0)
                scope = "seleção manual de incidentes resolvidos"
            elif mode == "resolvidos":
                if confirmation != "EXCLUIR RESOLVIDOS":
                    flash("Digite EXCLUIR RESOLVIDOS para confirmar a limpeza.", "error")
                    return redirect(url_for("alertas"))
                cursor = conn.execute(
                    """
                    DELETE FROM alerta_incidentes
                    WHERE estado IN ('recuperado', 'encerrado')
                      AND NOT EXISTS (
                          SELECT 1
                          FROM alerta_notificacoes n
                          WHERE n.incidente_id = alerta_incidentes.id
                            AND n.status = 'pendente'
                      )
                    """
                )
                deleted = int(cursor.rowcount or 0)
                scope = "todos os incidentes recuperados e encerrados"
            else:
                flash("Ação de limpeza de incidentes inválida.", "error")
                return redirect(url_for("alertas"))

            log_event(
                conn,
                None,
                "Alertas",
                "limpeza_alertas",
                f"Administrador removeu {deleted} incidente(s). Escopo: {scope}. "
                "Incidentes ativos, em observação ou com notificação pendente foram preservados.",
            )
            conn.commit()

        flash(
            f"{deleted} incidente(s) excluído(s). Alertas ativos, em observação e com fila pendente foram preservados.",
            "success",
        )
        return redirect(url_for("alertas"))

    @app.route("/alertas/notificacoes/limpar", methods=["POST"])
    @admin_required
    def alerta_notificacoes_limpar():
        mode = (request.form.get("modo") or "").strip()
        confirmation = (request.form.get("confirmacao") or "").strip().upper()
        deleted = 0
        scope = ""

        with get_db() as conn:
            if mode == "selecionados":
                if confirmation != "EXCLUIR":
                    flash("Confirmação inválida para excluir as notificações selecionadas.", "error")
                    return redirect(url_for("alertas"))
                notification_ids = _selected_ids("notification_ids")
                if not notification_ids:
                    flash("Selecione pelo menos um registro finalizado.", "error")
                    return redirect(url_for("alertas"))
                placeholders = ",".join("?" for _ in notification_ids)
                cursor = conn.execute(
                    f"""
                    DELETE FROM alerta_notificacoes
                    WHERE id IN ({placeholders})
                      AND status <> 'pendente'
                    """,
                    notification_ids,
                )
                deleted = int(cursor.rowcount or 0)
                scope = "seleção manual do histórico de notificações e testes"
            elif mode == "finalizadas":
                if confirmation != "EXCLUIR HISTORICO":
                    flash("Digite EXCLUIR HISTORICO para confirmar a limpeza.", "error")
                    return redirect(url_for("alertas"))
                cursor = conn.execute(
                    "DELETE FROM alerta_notificacoes WHERE status <> 'pendente'"
                )
                deleted = int(cursor.rowcount or 0)
                scope = "todo o histórico finalizado de notificações e testes"
            else:
                flash("Ação de limpeza do histórico inválida.", "error")
                return redirect(url_for("alertas"))

            pending = conn.execute(
                "SELECT COUNT(*) FROM alerta_notificacoes WHERE status = 'pendente'"
            ).fetchone()[0]
            log_event(
                conn,
                None,
                "Alertas",
                "limpeza_alertas",
                f"Administrador removeu {deleted} registro(s) do histórico de notificações e testes. "
                f"Escopo: {scope}. Itens pendentes preservados: {pending}.",
            )
            conn.commit()

        flash(
            f"{deleted} registro(s) excluído(s). Notificações pendentes da fila foram preservadas.",
            "success",
        )
        return redirect(url_for("alertas"))

    @app.route("/alertas/silenciamentos", methods=["POST"])
    @admin_required
    def alerta_silenciamento_criar():
        with get_db() as conn:
            data, errors = _parse_silence_form(conn)
            if errors:
                first_error = next(iter(errors.values()))
                flash(first_error, "error")
                return redirect(url_for("alertas"))

            timestamp = now_str()
            conn.execute(
                """
                INSERT INTO alerta_silenciamentos (
                    nome, motivo, ativo, regra_id, computador_id, categoria, setor,
                    inicio_em, fim_em, criado_em, atualizado_em, criado_por
                ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["nome"],
                    data["motivo"],
                    data["regra_id"],
                    data["computador_id"],
                    data["categoria"],
                    data["setor"],
                    data["inicio"].strftime("%Y-%m-%d %H:%M:%S"),
                    data["fim"].strftime("%Y-%m-%d %H:%M:%S"),
                    timestamp,
                    timestamp,
                    int(g.user["id"]),
                ),
            )
            log_event(
                conn,
                data["computador_id"],
                "Alertas",
                "alerta_silenciamento",
                f"Silenciamento criado: {data['nome']}, de {data['inicio_em']} até "
                f"{data['fim_em']}. Motivo: {data['motivo']}.",
            )
            conn.commit()
        flash("Silenciamento programado.", "success")
        return redirect(url_for("alertas"))

    @app.route("/alertas/silenciamentos/<int:silence_id>/editar", methods=["GET", "POST"])
    @admin_required
    def alerta_silenciamento_editar(silence_id: int):
        with get_db() as conn:
            expire_alert_silences(conn)
            silence = conn.execute(
                "SELECT * FROM alerta_silenciamentos WHERE id = ?", (silence_id,)
            ).fetchone()
            if silence is None:
                flash("Silenciamento não encontrado.", "error")
                return redirect(url_for("alertas"))
            if not silence["ativo"]:
                conn.commit()
                flash("Silenciamentos concluídos ou encerrados não podem ser editados.", "error")
                return redirect(url_for("alertas"))

            if request.method == "POST":
                data, errors = _parse_silence_form(conn)
                if errors:
                    return render_template(
                        "alerta_silenciamento_form.html",
                        **_silence_form_context(silence, errors, data),
                    ), 400

                timestamp = now_str()
                conn.execute(
                    """
                    UPDATE alerta_silenciamentos
                    SET nome = ?, motivo = ?, regra_id = ?, computador_id = ?,
                        categoria = ?, setor = ?, inicio_em = ?, fim_em = ?,
                        atualizado_em = ?
                    WHERE id = ?
                    """,
                    (
                        data["nome"],
                        data["motivo"],
                        data["regra_id"],
                        data["computador_id"],
                        data["categoria"],
                        data["setor"],
                        data["inicio"].strftime("%Y-%m-%d %H:%M:%S"),
                        data["fim"].strftime("%Y-%m-%d %H:%M:%S"),
                        timestamp,
                        silence_id,
                    ),
                )
                log_event(
                    conn,
                    data["computador_id"],
                    "Alertas",
                    "alerta_silenciamento",
                    f"Silenciamento atualizado: {data['nome']}, de {data['inicio_em']} até "
                    f"{data['fim_em']}.",
                )
                conn.commit()
                flash("Silenciamento atualizado.", "success")
                return redirect(url_for("alertas"))

            conn.commit()
        return render_template(
            "alerta_silenciamento_form.html",
            **_silence_form_context(silence),
        )

    @app.route("/alertas/silenciamentos/<int:silence_id>/encerrar", methods=["POST"])
    @admin_required
    def alerta_silenciamento_encerrar(silence_id: int):
        with get_db() as conn:
            silence = conn.execute(
                "SELECT id, nome, ativo FROM alerta_silenciamentos WHERE id = ?", (silence_id,)
            ).fetchone()
            if silence is None:
                flash("Silenciamento não encontrado.", "error")
                return redirect(url_for("alertas"))
            if not silence["ativo"]:
                flash("O silenciamento já está encerrado.", "info")
                return redirect(url_for("alertas"))
            timestamp = now_str()
            conn.execute(
                """
                UPDATE alerta_silenciamentos
                SET ativo = 0, encerrado_em = ?, encerrado_por = ?, atualizado_em = ?
                WHERE id = ?
                """,
                (timestamp, int(g.user["id"]), timestamp, silence_id),
            )
            log_event(
                conn,
                None,
                "Alertas",
                "alerta_silenciamento",
                f"Silenciamento encerrado manualmente: {silence['nome']}.",
            )
            conn.commit()
        flash("Silenciamento encerrado.", "success")
        return redirect(url_for("alertas"))

    @app.route("/alertas/silenciamentos/<int:silence_id>/excluir", methods=["POST"])
    @admin_required
    def alerta_silenciamento_excluir(silence_id: int):
        with get_db() as conn:
            silence = conn.execute(
                "SELECT id, nome, ativo, inicio_em, fim_em FROM alerta_silenciamentos WHERE id = ?",
                (silence_id,),
            ).fetchone()
            if silence is None:
                flash("Silenciamento não encontrado.", "error")
                return redirect(url_for("alertas"))
            was_active = bool(silence["ativo"])
            conn.execute("DELETE FROM alerta_silenciamentos WHERE id = ?", (silence_id,))
            log_event(
                conn,
                None,
                "Alertas",
                "alerta_silenciamento",
                f"Silenciamento excluído: {silence['nome']}. Janela: {silence['inicio_em']} até "
                f"{silence['fim_em']}. Estava ativo: {'sim' if was_active else 'não'}.",
            )
            conn.commit()
        flash(
            "Silenciamento excluído. Os alertas voltam a seguir as regras normais imediatamente."
            if was_active
            else "Silenciamento excluído.",
            "success",
        )
        return redirect(url_for("alertas"))