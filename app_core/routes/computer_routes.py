import secrets
import unicodedata
from datetime import datetime

from flask import flash, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from app_core.auth import admin_required
from app_core.config import IMPORT_DIR
from app_core.database import get_db
from app_core.events import log_event
from app_core.monitoring import apply_request_filters, check_computer, get_filter_options, pc_counts, sort_pcs, status_info
from app_core.inventory_health import evaluate_inventory_health
from app_core.ping_history import ping_summary_for_computer, recent_ping_samples
from app_core.services.computer_data import (
    COMPUTER_FIELD_LIMITS,
    CRITICALITIES,
    DEVICE_TYPES,
    FORM_TECHNICAL_INVENTORY_FIELDS,
    clean_text,
    normalize_computer_payload,
    validate_computer_payload,
)
from app_core.services.inventory_import import (
    apply_inventory_plan,
    build_inventory_plan,
    load_import_plan,
    load_import_result,
    make_import_result_csv,
    make_import_result_json,
    read_inventory_xlsx,
    save_import_plan,
    save_import_result,
)
from app_core.services.reports import (
    COMPUTER_DEFAULT_KEYS,
    COMPUTER_EXPORT_COLUMNS,
    COMPUTER_INVENTORY_KEYS,
    COMPUTER_PDF_COMPACT_KEYS,
    build_computer_report_rows,
    column_labels,
    make_computer_xlsx,
    make_csv_report,
    make_pdf_report,
    normalize_selected_keys,
)
from app_core.utils import download_response, now_str, safe_return_to
from app_core.vnc_service import configured_vnc_password_slots, stop_websockify_for_pc, vnc_slot_cache_info


TECHNICAL_INVENTORY_FIELDS = list(FORM_TECHNICAL_INVENTORY_FIELDS)


def _computer_link_user_options():
    """Usuários disponíveis para seleção como responsáveis do computador."""
    with get_db() as conn:
        return conn.execute(
            """
            SELECT id, username, nome, perfil, ativo, origem, tipo_usuario
            FROM usuarios
            ORDER BY
                ativo DESC,
                CASE WHEN COALESCE(tipo_usuario, 'sistema') = 'sistema' THEN 0 ELSE 1 END,
                CASE WHEN perfil = 'admin' THEN 0 ELSE 1 END,
                COALESCE(nome, username) COLLATE NOCASE,
                username COLLATE NOCASE
            """
        ).fetchall()


def _fetch_computer_user_links(conn, pc_id: int):
    return conn.execute(
        """
        SELECT
            u.id,
            u.username,
            u.nome,
            u.ativo,
            u.origem,
            u.tipo_usuario,
            u.perfil,
            uc.computador_host,
            uc.computador_nome,
            uc.criado_em,
            uc.atualizado_em
        FROM usuario_computadores uc
        JOIN usuarios u ON u.id = uc.usuario_id
        WHERE uc.computador_id = ?
        ORDER BY u.ativo DESC, COALESCE(u.nome, u.username) COLLATE NOCASE, u.username COLLATE NOCASE
        """,
        (pc_id,),
    ).fetchall()


def _parse_user_ids(values) -> list[int]:
    selected: list[int] = []
    seen: set[int] = set()
    for value in values or []:
        try:
            user_id = int(value)
        except (TypeError, ValueError):
            continue
        if user_id <= 0 or user_id in seen:
            continue
        seen.add(user_id)
        selected.append(user_id)
    return selected


def _validate_link_user_ids(user_ids: list[int]) -> str | None:
    if not user_ids:
        return None

    placeholders = ",".join("?" for _ in user_ids)
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT id
            FROM usuarios
            WHERE id IN ({placeholders})
            """,
            tuple(user_ids),
        ).fetchall()

    valid_ids = {int(row["id"]) for row in rows}
    if valid_ids != set(user_ids):
        return "Um ou mais usuários responsáveis selecionados não existem."
    return None


def _validate_computer_user_link_conflicts(
    pc_id: int | None,
    pc_name: str,
    pc_host: str,
    user_ids: list[int],
) -> str | None:
    if not user_ids:
        return None

    link_host = (pc_host or pc_name or "").strip()
    if not link_host:
        return "O computador precisa de Nome ou Host para criar vínculos de usuários."

    with get_db() as conn:
        for user_id in user_ids:
            if pc_id is None:
                row = conn.execute(
                    """
                    SELECT uc.computador_id, COALESCE(u.nome, u.username) AS identificacao
                    FROM usuario_computadores uc
                    JOIN usuarios u ON u.id = uc.usuario_id
                    WHERE uc.usuario_id = ?
                      AND UPPER(uc.computador_host) = UPPER(?)
                      AND uc.computador_id IS NOT NULL
                    LIMIT 1
                    """,
                    (user_id, link_host),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT uc.computador_id, COALESCE(u.nome, u.username) AS identificacao
                    FROM usuario_computadores uc
                    JOIN usuarios u ON u.id = uc.usuario_id
                    WHERE uc.usuario_id = ?
                      AND UPPER(uc.computador_host) = UPPER(?)
                      AND uc.computador_id IS NOT NULL
                      AND uc.computador_id <> ?
                    LIMIT 1
                    """,
                    (user_id, link_host, pc_id),
                ).fetchone()
            if row:
                return (
                    f"O usuário {row['identificacao']} já possui um vínculo com outro computador "
                    f"usando o Host {link_host}."
                )
    return None


def _replace_computer_user_links(
    conn,
    pc_id: int,
    pc_name: str,
    pc_host: str,
    selected_user_ids: list[int],
) -> tuple[int, int]:
    """Substitui somente os vínculos deste computador, preservando os demais PCs de cada usuário."""
    current_rows = conn.execute(
        """
        SELECT usuario_id, criado_em
        FROM usuario_computadores
        WHERE computador_id = ?
        """,
        (pc_id,),
    ).fetchall()
    current_created_at = {int(row["usuario_id"]): row["criado_em"] for row in current_rows}
    current_ids = set(current_created_at)
    selected_ids = set(selected_user_ids)

    link_host = (pc_host or pc_name or "").strip()
    link_name = (pc_name or link_host).strip()
    if not link_host:
        raise ValueError("O computador precisa de Nome ou Host para criar vínculos de usuários.")

    # Evita reassociar silenciosamente um vínculo real de outro computador que use o mesmo Host.
    for user_id in selected_user_ids:
        conflict = conn.execute(
            """
            SELECT computador_id, computador_nome
            FROM usuario_computadores
            WHERE usuario_id = ?
              AND UPPER(computador_host) = UPPER(?)
              AND computador_id IS NOT NULL
              AND computador_id <> ?
            LIMIT 1
            """,
            (user_id, link_host, pc_id),
        ).fetchone()
        if conflict:
            user = conn.execute(
                "SELECT COALESCE(nome, username) AS identificacao FROM usuarios WHERE id = ?",
                (user_id,),
            ).fetchone()
            identification = user["identificacao"] if user else f"ID {user_id}"
            raise ValueError(
                f"O usuário {identification} já possui um vínculo com outro computador usando o Host {link_host}."
            )

    conn.execute("DELETE FROM usuario_computadores WHERE computador_id = ?", (pc_id,))
    now = now_str()

    for user_id in selected_user_ids:
        legacy = conn.execute(
            """
            SELECT id, criado_em
            FROM usuario_computadores
            WHERE usuario_id = ?
              AND computador_id IS NULL
              AND UPPER(computador_host) = UPPER(?)
            LIMIT 1
            """,
            (user_id, link_host),
        ).fetchone()

        if legacy:
            conn.execute(
                """
                UPDATE usuario_computadores
                SET computador_id = ?, computador_host = ?, computador_nome = ?, atualizado_em = ?
                WHERE id = ?
                """,
                (pc_id, link_host, link_name, now, legacy["id"]),
            )
            continue

        conn.execute(
            """
            INSERT INTO usuario_computadores
            (usuario_id, computador_id, computador_host, computador_nome, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                pc_id,
                link_host,
                link_name,
                current_created_at.get(user_id) or now,
                now,
            ),
        )

    # Mantém o campo legado usuarios.computador_host coerente com o primeiro vínculo restante.
    for user_id in sorted(current_ids | selected_ids):
        first_link = conn.execute(
            """
            SELECT computador_host
            FROM usuario_computadores
            WHERE usuario_id = ?
            ORDER BY id
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        conn.execute(
            """
            UPDATE usuarios
            SET computador_host = ?, atualizado_em = ?
            WHERE id = ?
              AND COALESCE(tipo_usuario, 'sistema') = 'computador'
            """,
            (first_link["computador_host"] if first_link else None, now, user_id),
        )

    return len(selected_ids - current_ids), len(current_ids - selected_ids)


def _clean_sector_name(value: str) -> str:
    return " ".join((value or "").split())


def _computer_sector_options():
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT setor
            FROM computadores
            WHERE TRIM(COALESCE(setor, '')) <> ''
            ORDER BY
                TRIM(setor) COLLATE NOCASE,
                CASE WHEN setor = TRIM(setor) THEN 0 ELSE 1 END,
                setor COLLATE BINARY
            """
        ).fetchall()

    sectors = []
    seen = set()
    for row in rows:
        sector = _clean_sector_name(row["setor"])
        key = sector.casefold()
        if sector and key not in seen:
            seen.add(key)
            sectors.append(sector)
    return sectors


def _normalize_sector(value: str) -> str:
    sector = _clean_sector_name(value)
    if not sector:
        return ""

    for existing in _computer_sector_options():
        if existing.casefold() == sector.casefold():
            return existing
    return sector


def _responsible_summary(user_ids: list[int], fallback: str = "") -> str:
    """Gera o resumo legado sem substituir a relação muitos-para-muitos."""
    fallback = clean_text(fallback)
    if not user_ids:
        return fallback

    placeholders = ",".join("?" for _ in user_ids)
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT id, username, nome
            FROM usuarios
            WHERE id IN ({placeholders})
            """,
            tuple(user_ids),
        ).fetchall()

    by_id = {int(row["id"]): clean_text(row["nome"] or row["username"]) for row in rows}
    labels = [by_id[user_id] for user_id in user_ids if by_id.get(user_id)]
    if not labels:
        return fallback

    limit = COMPUTER_FIELD_LIMITS["responsavel"]
    complete = ", ".join(labels)
    if len(complete) <= limit:
        return complete

    selected: list[str] = []
    for index, label in enumerate(labels):
        remaining = len(labels) - index - 1
        suffix = f" +{remaining}" if remaining else ""
        candidate = ", ".join(selected + [label]) + suffix
        if len(candidate) <= limit:
            selected.append(label)
            continue
        break

    if not selected:
        return labels[0][:limit]

    remaining = len(labels) - len(selected)
    suffix = f" +{remaining}" if remaining else ""
    return (", ".join(selected) + suffix)[:limit]


def _normalize_responsible_identity(value: str) -> str:
    """Normaliza nomes e logins para correspondência segura do responsável legado."""
    normalized = unicodedata.normalize("NFKD", clean_text(value))
    without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
    return " ".join(without_accents.casefold().split())


def _infer_legacy_responsible_ids(pc, user_options) -> set[int]:
    """Pré-seleciona usuários que correspondem exatamente ao campo responsável legado."""
    if not pc:
        return set()

    legacy_value = clean_text(pc["responsavel"] if "responsavel" in pc.keys() else "")
    if not legacy_value:
        return set()

    # O campo pode conter um nome único ou um resumo separado por vírgulas/ponto e vírgula.
    raw_tokens = [legacy_value]
    for separator in (",", ";"):
        expanded = []
        for token in raw_tokens:
            expanded.extend(token.split(separator))
        raw_tokens = expanded

    identities = {
        _normalize_responsible_identity(token)
        for token in raw_tokens
        if token.strip() and not token.strip().startswith("+")
    }
    identities.discard("")
    if not identities:
        return set()

    inferred: set[int] = set()
    for user in user_options:
        candidates = {
            _normalize_responsible_identity(user["username"] or ""),
            _normalize_responsible_identity(user["nome"] or ""),
        }
        if identities & candidates:
            inferred.add(int(user["id"]))
    return inferred


def _template_context(pc=None):
    linked_users = []
    user_options = _computer_link_user_options()
    if pc:
        with get_db() as conn:
            linked_users = _fetch_computer_user_links(conn, int(pc["id"]))

    selected_ids = {int(user["id"]) for user in linked_users}
    selected_ids.update(_infer_legacy_responsible_ids(pc, user_options))

    return {
        "pc": pc,
        "responsaveis_disponiveis": user_options,
        "responsaveis_vinculados": linked_users,
        "responsaveis_selecionados_ids": selected_ids,
        "setores_cadastrados": _computer_sector_options(),
        "inventory_fields": TECHNICAL_INVENTORY_FIELDS,
        "field_limits": COMPUTER_FIELD_LIMITS,
        "device_types": DEVICE_TYPES,
        "vnc_password_slots": configured_vnc_password_slots(),
    }


def _selected_vnc_password_slot(form):
    raw_slot = clean_text(form.get("vnc_password_slot"))
    if not raw_slot:
        return None, None

    try:
        slot = int(raw_slot)
    except (TypeError, ValueError):
        return None, "Slot de senha UltraVNC inválido."

    if slot not in configured_vnc_password_slots():
        return None, "O slot de senha UltraVNC selecionado não está configurado no .env."

    return slot, None


def register_routes(app) -> None:
    @app.route("/computadores")
    @admin_required
    def computadores():
        with get_db() as conn:
            rows = conn.execute("SELECT * FROM computadores").fetchall()
            options = get_filter_options(conn)
        rows = sort_pcs(rows, request.args.get("ordem", "problemas"))
        return render_template(
            "computadores.html",
            computadores=rows,
            counts=pc_counts(rows),
            status_info=status_info,
            categorias=options["categorias"],
            setores=options["setores"],
            sistemas=options["sistemas"],
            tipos_dispositivo=DEVICE_TYPES,
            export_columns=COMPUTER_EXPORT_COLUMNS,
            export_default_keys=COMPUTER_DEFAULT_KEYS,
            export_pdf_keys=COMPUTER_PDF_COMPACT_KEYS,
            export_inventory_keys=COMPUTER_INVENTORY_KEYS,
        )

    @app.route("/computadores/importar", methods=["GET", "POST"])
    @admin_required
    def computadores_importar():
        if request.method == "POST":
            upload = request.files.get("arquivo")
            if not upload or not upload.filename.lower().endswith(".xlsx"):
                flash("Envie uma planilha .xlsx válida do Inventário TI.", "error")
                return redirect(url_for("computadores_importar"))

            tmp_token = secrets.token_urlsafe(12)
            tmp_path = IMPORT_DIR / f"upload_{tmp_token}.xlsx"
            upload.save(tmp_path)

            default_setor = clean_text(request.form.get("default_setor")) or "Inventário"
            default_celula = clean_text(request.form.get("default_celula"))
            default_criticidade = clean_text(request.form.get("default_criticidade")) or "Normal"
            try:
                default_porta = int(clean_text(request.form.get("default_porta")) or "5900")
            except ValueError:
                default_porta = 0

            option_errors = []
            if len(default_setor) > COMPUTER_FIELD_LIMITS["setor"]:
                option_errors.append(f"Setor padrão excede {COMPUTER_FIELD_LIMITS['setor']} caracteres.")
            if len(default_celula) > COMPUTER_FIELD_LIMITS["celula"]:
                option_errors.append(f"Célula/Local padrão excede {COMPUTER_FIELD_LIMITS['celula']} caracteres.")
            if default_criticidade not in CRITICALITIES:
                option_errors.append("Criticidade padrão inválida.")
            if not 1 <= default_porta <= 65535:
                option_errors.append("Porta UltraVNC padrão deve estar entre 1 e 65535.")
            if option_errors:
                tmp_path.unlink(missing_ok=True)
                for error in option_errors:
                    flash(error, "error")
                return redirect(url_for("computadores_importar"))

            options = {
                "create_new": request.form.get("create_new") == "on",
                "update_nome": request.form.get("update_nome") == "on",
                "update_ip": request.form.get("update_ip") == "on",
                "update_responsavel": request.form.get("update_responsavel") == "on",
                "update_sistema": request.form.get("update_sistema") == "on",
                "update_tecnicos": request.form.get("update_tecnicos") == "on",
                "import_users": request.form.get("import_users") == "on",
                "somente_ip_valido": request.form.get("somente_ip_valido") == "on",
                "default_setor": default_setor,
                "default_celula": default_celula,
                "default_criticidade": default_criticidade,
                "default_porta": default_porta,
                "default_ativo": request.form.get("default_ativo") == "on",
                "update_responsavel_new": True,
            }
            try:
                rows = read_inventory_xlsx(tmp_path)
                plan = build_inventory_plan(rows, options)
                plan["source_filename"] = secure_filename(upload.filename or "inventario.xlsx")
                token = save_import_plan(plan)
                return render_template("importar_inventario_preview.html", plan=plan, token=token)
            except Exception as exc:
                flash(f"Erro ao ler planilha: {exc}", "error")
                return redirect(url_for("computadores_importar"))
            finally:
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass

        return render_template("importar_inventario.html", field_limits=COMPUTER_FIELD_LIMITS)

    @app.route("/computadores/importar/confirmar", methods=["POST"])
    @admin_required
    def computadores_importar_confirmar():
        token = request.form.get("token", "")
        try:
            plan = load_import_plan(token)
            result = apply_inventory_plan(plan)
            try:
                result["saude_tecnica"] = evaluate_inventory_health()
            except Exception:
                app.logger.exception("Falha ao avaliar saúde técnica após importação manual")
                result["saude_tecnica_erro"] = "A avaliação complementar falhou; consulte o log técnico do servidor."
            report_token = save_import_result(plan, result)
            try:
                (IMPORT_DIR / f"inventario_{token}.json").unlink(missing_ok=True)
            except OSError:
                pass
            return render_template(
                "importar_inventario_resultado.html",
                result=result,
                plan=plan,
                report_token=report_token,
            )
        except Exception as exc:
            flash(f"Não foi possível confirmar a importação: {exc}", "error")
            return redirect(url_for("computadores_importar"))

    @app.route("/computadores/importar/relatorio/<token>/<fmt>")
    @admin_required
    def computadores_importar_relatorio(token: str, fmt: str):
        try:
            report = load_import_result(token)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("computadores_importar"))

        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        if fmt == "csv":
            return download_response(
                make_import_result_csv(report),
                f"resultado_importacao_{stamp}.csv",
                "text/csv; charset=utf-8",
            )
        if fmt == "json":
            return download_response(
                make_import_result_json(report),
                f"resultado_importacao_{stamp}.json",
                "application/json; charset=utf-8",
            )
        flash("Formato de relatório inválido.", "error")
        return redirect(url_for("computadores_importar"))

    @app.route("/computadores/exportar/<fmt>")
    @admin_required
    def computadores_exportar(fmt: str):
        requested_keys = request.args.getlist("columns")
        selected_keys = normalize_selected_keys(requested_keys, COMPUTER_EXPORT_COLUMNS, COMPUTER_DEFAULT_KEYS)
        if fmt == "pdf" and len(selected_keys) > 12:
            flash("O PDF aceita no máximo 12 colunas. Selecione menos campos ou use XLSX/CSV.", "error")
            return redirect(url_for("computadores", **{key: value for key, value in request.args.items() if key != "columns"}))

        with get_db() as conn:
            rows = conn.execute("SELECT * FROM computadores").fetchall()
            rows, filtros = apply_request_filters(rows)
            responsible_map = {}
            if rows:
                ids = [int(row["id"]) for row in rows]
                placeholders = ",".join("?" for _ in ids)
                links = conn.execute(
                    f"""
                    SELECT uc.computador_id, COALESCE(NULLIF(TRIM(u.nome), ''), u.username) AS nome
                    FROM usuario_computadores uc
                    JOIN usuarios u ON u.id = uc.usuario_id
                    WHERE uc.computador_id IN ({placeholders})
                    ORDER BY uc.computador_id, COALESCE(NULLIF(TRIM(u.nome), ''), u.username) COLLATE NOCASE
                    """,
                    ids,
                ).fetchall()
                for link in links:
                    responsible_map.setdefault(int(link["computador_id"]), []).append(link["nome"])

        data = build_computer_report_rows(rows, status_info, responsible_map)
        metadata = {
            "Busca": filtros.get("q") or "Todos",
            "Categoria": filtros.get("categoria") or "Todas",
            "Setor": filtros.get("setor") or "Todos",
            "Status": filtros.get("status") or "Todos",
            "Tipo de dispositivo": filtros.get("tipo_dispositivo") or "Todos",
            "Ordenação": filtros.get("ordem") or "problemas",
            "Quantidade": len(data),
        }
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        try:
            if fmt == "csv":
                payload = make_csv_report(data, COMPUTER_EXPORT_COLUMNS, selected_keys)
                mimetype = "text/csv; charset=utf-8"
            elif fmt == "xlsx":
                payload = make_computer_xlsx(data, selected_keys, metadata)
                mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            elif fmt == "pdf":
                payload = make_pdf_report("Relatório de Computadores", data, COMPUTER_EXPORT_COLUMNS, selected_keys, metadata)
                mimetype = "application/pdf"
            else:
                flash("Formato de exportação inválido.", "error")
                return redirect(url_for("computadores"))
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("computadores"))

        with get_db() as conn:
            labels = ", ".join(column_labels(COMPUTER_EXPORT_COLUMNS, selected_keys))
            log_event(conn, None, "Sistema", "exportacao", f"Exportação de computadores em {fmt}; {len(data)} registro(s); colunas: {labels}.")
            conn.commit()
        return download_response(payload, f"computadores_{stamp}.{fmt}", mimetype)

    @app.route("/computadores/novo", methods=["GET", "POST"])
    @admin_required
    def computador_novo():
        return_to = safe_return_to(request.values.get("return_to"), "computadores")
        if request.method == "POST":
            data = normalize_computer_payload(request.form)
            data["setor"] = _normalize_sector(data.get("setor", ""))
            selected_user_ids = _parse_user_ids(request.form.getlist("responsaveis_ids"))
            data["responsavel"] = _responsible_summary(selected_user_ids, request.form.get("responsavel", ""))
            data["ativo"] = request.form.get("ativo") == "on"
            data["ping_ativo"] = request.form.get("ping_ativo") == "on"
            link_error = _validate_link_user_ids(selected_user_ids)
            link_conflict_error = _validate_computer_user_link_conflicts(
                None,
                data["nome"],
                data["host"],
                selected_user_ids,
            )
            vnc_password_slot, slot_error = _selected_vnc_password_slot(request.form)
            errors = validate_computer_payload(data)
            if slot_error:
                errors.append(slot_error)
            if link_error:
                errors.append(link_error)
            if link_conflict_error:
                errors.append(link_conflict_error)
            if errors:
                for error in errors:
                    flash(error, "error")
                return redirect(url_for("computador_novo", return_to=return_to))
            with get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO computadores
                    (nome, host, setor, categoria, celula, modo_acesso, ip, porta_vnc, sistema_operacional, tipo_dispositivo, criticidade,
                     responsavel, observacao, usuario_logado, usuario_nome_completo, fabricante, modelo, numero_serie,
                     mac, velocidade_rede, placa_rede, versao_so, data_instalacao_so, ultimo_boot, processador,
                     placa_video, monitores, total_gb_ram, tipo_armazenamento, disco_c_total_gb, disco_c_livre_gb,
                     ativo, ping_ativo, vnc_password_slot, vnc_password_slot_validado_em, vnc_password_slot_falhas,
                     vnc_password_slot_ultima_falha, vnc_password_slot_ultimo_erro, criado_em, atualizado_em)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        data["nome"],
                        data["host"],
                        data["setor"],
                        data["categoria"],
                        data["celula"],
                        data["modo_acesso"],
                        data["ip"],
                        data["porta_vnc"],
                        data["sistema_operacional"],
                        data["tipo_dispositivo"],
                        data["criticidade"],
                        data["responsavel"],
                        data["observacao"],
                        *(data[field] for field in TECHNICAL_INVENTORY_FIELDS),
                        1 if data["ativo"] else 0,
                        1 if data["ping_ativo"] else 0,
                        vnc_password_slot,
                        None,
                        0,
                        None,
                        None,
                        now_str(),
                        now_str(),
                    ),
                )
                pc_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                added_links, _ = _replace_computer_user_links(
                    conn,
                    pc_id,
                    data["nome"],
                    data["host"],
                    selected_user_ids,
                )
                if added_links == 1:
                    link_note = " 1 responsável vinculado."
                elif added_links:
                    link_note = f" {added_links} responsáveis vinculados."
                else:
                    link_note = ""
                log_event(conn, pc_id, data["nome"], "cadastro", f"Computador cadastrado.{link_note}")
                conn.commit()
            check_computer(pc_id, sample_origin="manual")
            if data["ativo"] and data["ping_ativo"]:
                flash("Computador cadastrado e testado.", "success")
            elif data["ativo"]:
                flash("Computador cadastrado com o ping automático desativado.", "success")
            else:
                flash("Computador cadastrado como desativado.", "success")
            return redirect(return_to)
        return render_template("computador_form.html", return_to=return_to, **_template_context(None))

    @app.route("/computadores/<int:pc_id>")
    @admin_required
    def computador_detalhes(pc_id: int):
        return_to = safe_return_to(request.args.get("return_to"), "computadores")
        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
            if not pc:
                flash("Computador não encontrado.", "error")
                return redirect(url_for("computadores"))
            eventos = conn.execute("SELECT * FROM eventos WHERE computador_id = ? ORDER BY id DESC LIMIT 50", (pc_id,)).fetchall()
            responsaveis_vinculados = _fetch_computer_user_links(conn, pc_id)
            ping_summary = ping_summary_for_computer(conn, pc_id, hours=24)
            ping_samples = recent_ping_samples(conn, pc_id, limit=20)
        return render_template(
            "computador_detalhes.html",
            pc=pc,
            eventos=eventos,
            responsaveis_vinculados=responsaveis_vinculados,
            status_info=status_info,
            return_to=return_to,
            current_detail_url=url_for("computador_detalhes", pc_id=pc_id, return_to=return_to),
            vnc_slot_cache=vnc_slot_cache_info(pc),
            ping_summary=ping_summary,
            ping_samples=ping_samples,
        )

    @app.route("/computadores/<int:pc_id>/editar", methods=["GET", "POST"])
    @admin_required
    def computador_editar(pc_id: int):
        return_to = safe_return_to(request.values.get("return_to"), "computadores")
        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
        if not pc:
            flash("Computador não encontrado.", "error")
            return redirect(url_for("computadores"))
        if request.method == "POST":
            data = normalize_computer_payload(request.form)
            data["setor"] = _normalize_sector(data.get("setor", ""))
            selected_user_ids = _parse_user_ids(request.form.getlist("responsaveis_ids"))
            data["responsavel"] = _responsible_summary(selected_user_ids, request.form.get("responsavel", ""))
            data["ativo"] = request.form.get("ativo") == "on"
            data["ping_ativo"] = request.form.get("ping_ativo") == "on"
            link_error = _validate_link_user_ids(selected_user_ids)
            link_conflict_error = _validate_computer_user_link_conflicts(
                pc_id,
                data["nome"],
                data["host"],
                selected_user_ids,
            )
            vnc_password_slot, slot_error = _selected_vnc_password_slot(request.form)
            submitted_slot = clean_text(request.form.get("vnc_password_slot"))
            original_slot = clean_text(request.form.get("vnc_password_slot_original"))
            slot_changed_by_admin = submitted_slot != original_slot

            current_slot = int(pc["vnc_password_slot"] or 0) or None
            current_validated_at = pc["vnc_password_slot_validado_em"]
            current_failures = int(pc["vnc_password_slot_falhas"] or 0)
            current_last_failure = pc["vnc_password_slot_ultima_falha"]
            current_last_error = pc["vnc_password_slot_ultimo_erro"]

            if slot_changed_by_admin:
                final_vnc_password_slot = vnc_password_slot
                final_slot_validated_at = None
                final_slot_failures = 0
                final_slot_last_failure = None
                final_slot_last_error = None
            else:
                # Preserva uma descoberta automática feita enquanto o formulário
                # permaneceu aberto em outra aba. Antes, salvar a edição podia
                # apagar o cache recém-detectado ao reenviar o valor antigo.
                final_vnc_password_slot = current_slot
                final_slot_validated_at = current_validated_at
                final_slot_failures = current_failures
                final_slot_last_failure = current_last_failure
                final_slot_last_error = current_last_error

            errors = validate_computer_payload(data)
            if slot_error:
                errors.append(slot_error)
            if link_error:
                errors.append(link_error)
            if link_conflict_error:
                errors.append(link_conflict_error)
            if errors:
                for error in errors:
                    flash(error, "error")
                return redirect(url_for("computador_editar", pc_id=pc_id, return_to=return_to))
            with get_db() as conn:
                conn.execute(
                    """
                    UPDATE computadores
                    SET nome = ?, host = ?, setor = ?, categoria = ?, celula = ?, modo_acesso = ?, ip = ?, porta_vnc = ?,
                        sistema_operacional = ?, tipo_dispositivo = ?, criticidade = ?, responsavel = ?, observacao = ?,
                        usuario_logado = ?, usuario_nome_completo = ?, fabricante = ?, modelo = ?, numero_serie = ?,
                        mac = ?, velocidade_rede = ?, placa_rede = ?, versao_so = ?, data_instalacao_so = ?,
                        ultimo_boot = ?, processador = ?, placa_video = ?, monitores = ?, total_gb_ram = ?,
                        tipo_armazenamento = ?, disco_c_total_gb = ?, disco_c_livre_gb = ?,
                        ativo = ?, ping_ativo = ?, vnc_password_slot = ?, vnc_password_slot_validado_em = ?,
                        vnc_password_slot_falhas = ?, vnc_password_slot_ultima_falha = ?,
                        vnc_password_slot_ultimo_erro = ?, atualizado_em = ?
                    WHERE id = ?
                    """,
                    (
                        data["nome"],
                        data["host"],
                        data["setor"],
                        data["categoria"],
                        data["celula"],
                        data["modo_acesso"],
                        data["ip"],
                        data["porta_vnc"],
                        data["sistema_operacional"],
                        data["tipo_dispositivo"],
                        data["criticidade"],
                        data["responsavel"],
                        data["observacao"],
                        *(data[field] for field in TECHNICAL_INVENTORY_FIELDS),
                        1 if data["ativo"] else 0,
                        1 if data["ping_ativo"] else 0,
                        final_vnc_password_slot,
                        final_slot_validated_at,
                        final_slot_failures,
                        final_slot_last_failure,
                        final_slot_last_error,
                        now_str(),
                        pc_id,
                    ),
                )
                added_links, removed_links = _replace_computer_user_links(
                    conn,
                    pc_id,
                    data["nome"],
                    data["host"],
                    selected_user_ids,
                )
                link_changes = []
                if added_links:
                    link_changes.append(f"{added_links} vínculo(s) adicionado(s)")
                if removed_links:
                    link_changes.append(f"{removed_links} vínculo(s) removido(s)")
                link_note = f" Responsáveis: {', '.join(link_changes)}." if link_changes else ""
                log_event(conn, pc_id, data["nome"], "edicao", f"Cadastro do computador alterado.{link_note}")
                conn.commit()
            check_computer(pc_id, sample_origin="manual")
            if not data["ativo"] or not data["ping_ativo"]:
                stop_websockify_for_pc(pc_id)
            if data["ativo"] and data["ping_ativo"]:
                flash("Computador atualizado e testado.", "success")
            elif data["ativo"]:
                flash("Computador atualizado com o ping automático desativado.", "success")
            else:
                flash("Computador atualizado como desativado.", "success")
            return redirect(return_to)
        return render_template("computador_form.html", return_to=return_to, **_template_context(pc))

    @app.route("/computadores/<int:pc_id>/testar", methods=["POST"])
    @admin_required
    def computador_testar(pc_id: int):
        pc = check_computer(pc_id, sample_origin="manual", force_check=True)
        if not pc:
            flash("Computador não encontrado.", "error")
            return redirect(url_for("computadores"))
        info = status_info(pc["status"], pc["vnc_status"], pc["ativo"], 1)
        with get_db() as conn:
            log_event(conn, pc_id, pc["nome"], "teste_manual", f"Teste manual executado. Resultado: {info['label']}.")
            conn.commit()
        flash(f"Teste concluído: {pc['nome']} - {info['label']}.", "success")
        return redirect(request.referrer or url_for("computadores"))

    @app.route("/computadores/<int:pc_id>/excluir", methods=["POST"])
    @admin_required
    def computador_excluir(pc_id: int):
        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
            if pc:
                log_event(conn, pc_id, pc["nome"], "exclusao", "Computador removido do monitoramento.")
            conn.execute("DELETE FROM computadores WHERE id = ?", (pc_id,))
            conn.commit()
        stop_websockify_for_pc(pc_id)
        flash("Computador removido.", "success")
        return redirect(url_for("computadores"))