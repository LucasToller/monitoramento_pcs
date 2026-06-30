import json
import sqlite3

from flask import flash, redirect, render_template, request

from app_core.auth import admin_required
from app_core.database import get_db
from app_core.events import log_event
from app_core.group_access import group_mode_label
from app_core.monitoring import get_filter_options
from app_core.services.computer_data import CATEGORIES
from app_core.utils import now_str, safe_return_to


VALID_STATUSES = {"", "critical", "warning", "ok"}
VALID_FILTER_MODES = {"compacto", "vnc"}
VALID_ALLOWED_MODES = {"compacto", "vnc", "ambos"}
VALID_ORDERS = {"problemas", "criticos", "az", "za", "setor", "sistema", "check_recente", "check_antigo"}
CATEGORY_ORDER = {"administrativo": 0, "produção": 1, "producao": 1, "outro": 2}


def _category_sort_key(value: str):
    normalized = str(value or "").strip().casefold()
    return (CATEGORY_ORDER.get(normalized, 99), normalized)


def _group_filter_options(conn) -> dict:
    options = get_filter_options(conn)
    options["categorias"] = sorted(
        {str(value).strip() for value in [*CATEGORIES, *options["categorias"]] if str(value).strip()},
        key=_category_sort_key,
    )
    return options


def _normalize_values(available_values: list[str], selected_values, *, sort_key=str.casefold) -> list[str]:
    canonical = {value.strip().casefold(): value.strip() for value in available_values if value.strip()}
    selected = []
    seen = set()
    for value in selected_values or []:
        key = str(value or "").strip().casefold()
        if not key or key in seen or key not in canonical:
            continue
        seen.add(key)
        selected.append(canonical[key])
    return sorted(selected, key=sort_key)


def _decode_group_default_sectors(group) -> list[str]:
    if not group:
        return []
    keys = group.keys() if hasattr(group, "keys") else group
    raw_value = group["filtro_setores"] if "filtro_setores" in keys else ""
    values = []
    if str(raw_value or "").strip():
        try:
            parsed = json.loads(str(raw_value))
            if isinstance(parsed, list):
                values = [str(item or "").strip() for item in parsed if str(item or "").strip()]
        except (TypeError, ValueError, json.JSONDecodeError):
            values = []

    legacy_sector = str(group["filtro_setor"] or "").strip() if "filtro_setor" in keys else ""
    if not values and legacy_sector:
        values = [legacy_sector]

    result = []
    seen = set()
    for value in values:
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
    return sorted(result, key=str.casefold)


def _requested_default_sectors() -> list[str]:
    if request.form.get("filtro_setores_present") == "1":
        return request.form.getlist("filtro_setores")
    legacy_sector = (request.form.get("filtro_setor") or "").strip()
    return [legacy_sector] if legacy_sector else []


def _replace_group_values(conn, table: str, column: str, group_id: int, values: list[str]) -> None:
    conn.execute(f"DELETE FROM {table} WHERE grupo_id = ?", (group_id,))
    for value in values:
        conn.execute(
            f"INSERT INTO {table} (grupo_id, {column}, criado_em) VALUES (?, ?, ?)",
            (group_id, value, now_str()),
        )


def _group_form_context(group=None, selected_sectors=None, selected_categories=None, selected_default_sectors=None):
    with get_db() as conn:
        options = _group_filter_options(conn)
        if selected_sectors is None and group:
            selected_sectors = [
                row["setor"]
                for row in conn.execute(
                    "SELECT setor FROM grupo_setores WHERE grupo_id = ? ORDER BY LOWER(setor)",
                    (group["id"],),
                ).fetchall()
            ]
        if selected_categories is None and group:
            selected_categories = [
                row["categoria"]
                for row in conn.execute(
                    "SELECT categoria FROM grupo_categorias WHERE grupo_id = ?",
                    (group["id"],),
                ).fetchall()
            ]
            selected_categories = sorted(selected_categories, key=_category_sort_key)
            # Grupos anteriores à Sprint 53.1 não possuíam restrição por categoria.
            if not selected_categories:
                selected_categories = options["categorias"]
        elif selected_categories is None:
            selected_categories = options["categorias"]
        if selected_default_sectors is None and group:
            selected_default_sectors = _decode_group_default_sectors(group)
        elif selected_default_sectors is None:
            selected_default_sectors = []

    return {
        "grupo": group,
        "setores": options["setores"],
        "categorias": options["categorias"],
        "setores_selecionados": set(selected_sectors or []),
        "categorias_selecionadas": set(selected_categories or []),
        "setores_padrao_selecionados": set(selected_default_sectors or []),
        "return_to": safe_return_to(request.values.get("return_to"), "grupos"),
    }


def _fetch_groups(conn, category_options: list[str]):
    groups = []
    for row in conn.execute("SELECT * FROM grupos ORDER BY ativo DESC, LOWER(nome)").fetchall():
        item = dict(row)
        item["setores"] = [
            sector["setor"]
            for sector in conn.execute(
                "SELECT setor FROM grupo_setores WHERE grupo_id = ? ORDER BY LOWER(setor)",
                (row["id"],),
            ).fetchall()
        ]
        category_rows = [
            category["categoria"]
            for category in conn.execute(
                "SELECT categoria FROM grupo_categorias WHERE grupo_id = ?",
                (row["id"],),
            ).fetchall()
        ]
        category_rows = sorted(category_rows, key=_category_sort_key)
        item["categorias_irrestritas"] = not category_rows
        item["categorias"] = category_rows or list(category_options)
        item["filtros_setores"] = _decode_group_default_sectors(item)
        item["usuarios"] = [
            dict(user)
            for user in conn.execute(
                """
                SELECT u.id, u.username, u.nome, u.ativo
                FROM usuario_grupos ug
                INNER JOIN usuarios u ON u.id = ug.usuario_id
                WHERE ug.grupo_id = ?
                ORDER BY u.ativo DESC, LOWER(COALESCE(u.nome, u.username))
                """,
                (row["id"],),
            ).fetchall()
        ]
        raw_modes = str(item.get("modos_permitidos") or "").strip().lower()
        if raw_modes not in VALID_ALLOWED_MODES:
            raw_modes = "ambos" if item.get("permitir_vnc") else "compacto"
        item["modos_permitidos"] = raw_modes
        item["modo_label"] = group_mode_label(raw_modes)
        groups.append(item)
    return groups


def register_routes(app) -> None:
    @app.route("/grupos")
    @admin_required
    def grupos():
        with get_db() as conn:
            options = _group_filter_options(conn)
            rows = _fetch_groups(conn, options["categorias"])
        resumo = {
            "total": len(rows),
            "ativos": sum(1 for row in rows if row["ativo"]),
            "com_vnc": sum(1 for row in rows if row["ativo"] and row["modos_permitidos"] in {"vnc", "ambos"}),
            "vinculos": sum(len(row["usuarios"]) for row in rows),
        }
        return render_template(
            "grupos.html",
            grupos=rows,
            resumo=resumo,
            setores_filtro=options["setores"],
            categorias_filtro=options["categorias"],
        )

    @app.route("/grupos/novo", methods=["GET", "POST"])
    @admin_required
    def grupo_novo():
        if request.method == "POST":
            return _save_group()
        return render_template("grupo_form.html", **_group_form_context())

    @app.route("/grupos/<int:group_id>/editar", methods=["GET", "POST"])
    @admin_required
    def grupo_editar(group_id: int):
        with get_db() as conn:
            group = conn.execute("SELECT * FROM grupos WHERE id = ?", (group_id,)).fetchone()
        if not group:
            flash("Grupo não encontrado.", "error")
            return redirect(safe_return_to(request.values.get("return_to"), "grupos"))
        if request.method == "POST":
            return _save_group(group_id, group)
        return render_template("grupo_form.html", **_group_form_context(group))

    @app.route("/grupos/<int:group_id>/excluir", methods=["POST"])
    @admin_required
    def grupo_excluir(group_id: int):
        with get_db() as conn:
            group = conn.execute("SELECT * FROM grupos WHERE id = ?", (group_id,)).fetchone()
            if not group:
                flash("Grupo não encontrado.", "error")
                return redirect(safe_return_to(request.values.get("return_to"), "grupos"))
            user_count = conn.execute(
                "SELECT COUNT(*) FROM usuario_grupos WHERE grupo_id = ?",
                (group_id,),
            ).fetchone()[0]
            conn.execute("DELETE FROM grupos WHERE id = ?", (group_id,))
            log_event(
                conn,
                None,
                "Sistema",
                "grupo",
                f"Grupo {group['nome']} excluído. Vínculos removidos: {user_count}.",
            )
            conn.commit()
        flash("Grupo excluído.", "success")
        return redirect(safe_return_to(request.form.get("return_to"), "grupos"))


def _render_form_error(message: str, existing_group=None):
    flash(message, "error")
    return render_template(
        "grupo_form.html",
        **_group_form_context(
            existing_group,
            request.form.getlist("setores"),
            request.form.getlist("categorias"),
            _requested_default_sectors(),
        ),
    )


def _save_group(group_id: int | None = None, existing_group=None):
    name = (request.form.get("nome") or "").strip()
    description = (request.form.get("descricao") or "").strip()
    active = 1 if request.form.get("ativo") == "on" else 0
    allowed_modes = (request.form.get("modos_permitidos") or "compacto").strip().lower()
    filter_category = (request.form.get("filtro_categoria") or "").strip()
    requested_filter_sectors = _requested_default_sectors()
    filter_status = (request.form.get("filtro_status") or "").strip()
    filter_mode = (request.form.get("filtro_modo") or "compacto").strip().lower()
    filter_order = (request.form.get("filtro_ordem") or "problemas").strip().lower()

    if not name:
        return _render_form_error("Informe o nome do grupo.", existing_group)
    if len(name) > 80 or len(description) > 500:
        return _render_form_error("O nome deve ter até 80 caracteres e a descrição até 500.", existing_group)
    if allowed_modes not in VALID_ALLOWED_MODES:
        allowed_modes = "compacto"

    with get_db() as conn:
        options = _group_filter_options(conn)
    sectors = _normalize_values(options["setores"], request.form.getlist("setores"))
    categories = _normalize_values(
        options["categorias"],
        request.form.getlist("categorias"),
        sort_key=_category_sort_key,
    )
    filter_sectors = _normalize_values(options["setores"], requested_filter_sectors)

    if options["categorias"] and not categories:
        return _render_form_error("Selecione pelo menos uma categoria permitida.", existing_group)

    selected_sector_keys = {sector.casefold() for sector in sectors}
    selected_category_keys = {category.casefold() for category in categories}
    filter_sectors = [sector for sector in filter_sectors if sector.casefold() in selected_sector_keys]
    filter_sector = filter_sectors[0] if len(filter_sectors) == 1 else ""
    filter_sectors_json = json.dumps(filter_sectors, ensure_ascii=False)
    if filter_category.casefold() not in selected_category_keys:
        filter_category = ""
    if filter_status not in VALID_STATUSES:
        filter_status = ""
    if filter_mode not in VALID_FILTER_MODES:
        filter_mode = "compacto"
    permitted_filter_modes = {"compacto", "vnc"} if allowed_modes == "ambos" else {allowed_modes}
    if filter_mode not in permitted_filter_modes:
        filter_mode = "compacto" if "compacto" in permitted_filter_modes else "vnc"
    if filter_order not in VALID_ORDERS:
        filter_order = "problemas"

    allow_vnc_legacy = 1 if allowed_modes in {"vnc", "ambos"} else 0

    try:
        with get_db() as conn:
            if group_id is None:
                conn.execute(
                    """
                    INSERT INTO grupos
                    (nome, descricao, ativo, permitir_vnc, modos_permitidos, filtro_categoria, filtro_setor,
                     filtro_setores, filtro_status, filtro_modo, filtro_ordem, criado_em, atualizado_em)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        name,
                        description,
                        active,
                        allow_vnc_legacy,
                        allowed_modes,
                        filter_category,
                        filter_sector,
                        filter_sectors_json,
                        filter_status,
                        filter_mode,
                        filter_order,
                        now_str(),
                        now_str(),
                    ),
                )
                group_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                action = "criado"
            else:
                conn.execute(
                    """
                    UPDATE grupos
                    SET nome = ?, descricao = ?, ativo = ?, permitir_vnc = ?, modos_permitidos = ?,
                        filtro_categoria = ?, filtro_setor = ?, filtro_setores = ?, filtro_status = ?,
                        filtro_modo = ?, filtro_ordem = ?, atualizado_em = ?
                    WHERE id = ?
                    """,
                    (
                        name,
                        description,
                        active,
                        allow_vnc_legacy,
                        allowed_modes,
                        filter_category,
                        filter_sector,
                        filter_sectors_json,
                        filter_status,
                        filter_mode,
                        filter_order,
                        now_str(),
                        group_id,
                    ),
                )
                action = "atualizado"

            _replace_group_values(conn, "grupo_setores", "setor", int(group_id), sectors)
            _replace_group_values(conn, "grupo_categorias", "categoria", int(group_id), categories)
            log_event(
                conn,
                None,
                "Sistema",
                "grupo",
                (
                    f"Grupo {name} {action}. Setores: {len(sectors)}. "
                    f"Categorias: {len(categories)}. Setores padrão: {len(filter_sectors)}. "
                    f"Modos: {group_mode_label(allowed_modes)}."
                ),
            )
            conn.commit()
    except sqlite3.IntegrityError:
        return _render_form_error("Já existe um grupo com esse nome.", existing_group)

    flash(f"Grupo {action}.", "success")
    return redirect(safe_return_to(request.form.get("return_to"), "grupos"))