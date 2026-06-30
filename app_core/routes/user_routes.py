import re
import sqlite3
from datetime import datetime

from flask import flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app_core.auth import admin_required
from app_core.database import get_db
from app_core.events import log_event
from app_core.services.reports import (
    USER_COLUMNS,
    build_user_report_rows,
    make_csv_report,
    make_pdf_report,
    make_user_xlsx,
)
from app_core.utils import (
    download_response,
    matches_search_text,
    normalize_search_text,
    now_str,
    safe_return_to,
)

VALID_SYSTEM_PROFILES = {"admin", "visualizador"}
VALID_USER_TYPES = {"sistema", "computador"}


def _usuario_tipo(usuario) -> str:
    if usuario and "tipo_usuario" in usuario.keys() and usuario["tipo_usuario"]:
        return usuario["tipo_usuario"]
    return "sistema"


def _fetch_user_computer_links(conn, user_id: int):
    return conn.execute(
        """
        SELECT uc.computador_id, uc.computador_host, uc.computador_nome, c.nome AS nome_atual, c.host AS host_atual
        FROM usuario_computadores uc
        LEFT JOIN computadores c ON c.id = uc.computador_id
        WHERE uc.usuario_id = ?
        ORDER BY COALESCE(c.nome, uc.computador_nome, uc.computador_host)
        """,
        (user_id,),
    ).fetchall()


def _fetch_computer_options(conn):
    return conn.execute(
        """
        SELECT id, nome, host, ip, setor, celula, categoria
        FROM computadores
        ORDER BY categoria, setor, nome
        """
    ).fetchall()


def _selected_link_ids(vinculos) -> set[int]:
    selected = set()
    for vinculo in vinculos:
        try:
            if vinculo["computador_id"]:
                selected.add(int(vinculo["computador_id"]))
        except Exception:
            pass
    return selected


def _fetch_group_options(conn):
    return conn.execute(
        """
        SELECT id, nome, descricao, ativo, permitir_vnc, modos_permitidos
        FROM grupos
        ORDER BY ativo DESC, LOWER(nome)
        """
    ).fetchall()


def _fetch_user_group_links(conn, user_id: int):
    return conn.execute(
        """
        SELECT g.id, g.nome, g.ativo, g.permitir_vnc, g.modos_permitidos
        FROM usuario_grupos ug
        INNER JOIN grupos g ON g.id = ug.grupo_id
        WHERE ug.usuario_id = ?
        ORDER BY g.ativo DESC, LOWER(g.nome)
        """,
        (user_id,),
    ).fetchall()


def _parse_group_ids(values) -> list[int]:
    ids = []
    seen = set()
    for value in values or []:
        try:
            group_id = int(value)
        except (TypeError, ValueError):
            continue
        if group_id <= 0 or group_id in seen:
            continue
        seen.add(group_id)
        ids.append(group_id)
    return ids


def _replace_user_group_links(conn, user_id: int, group_ids: list[int]) -> int:
    conn.execute("DELETE FROM usuario_grupos WHERE usuario_id = ?", (user_id,))
    added = 0
    for group_id in group_ids:
        exists = conn.execute("SELECT 1 FROM grupos WHERE id = ?", (group_id,)).fetchone()
        if not exists:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO usuario_grupos (usuario_id, grupo_id, criado_em) VALUES (?, ?, ?)",
            (user_id, group_id, now_str()),
        )
        added += 1
    return added


def _parse_computer_hosts(raw_value: str) -> list[str]:
    hosts: list[str] = []
    seen: set[str] = set()
    for item in re.split(r"[\n,;]+", raw_value or ""):
        host = item.strip()
        if not host:
            continue
        key = host.upper()
        if key in seen:
            continue
        seen.add(key)
        hosts.append(host)
    return hosts


def _parse_computer_ids(values) -> list[int]:
    ids: list[int] = []
    seen: set[int] = set()
    for value in values or []:
        try:
            computer_id = int(value)
        except (TypeError, ValueError):
            continue
        if computer_id in seen:
            continue
        seen.add(computer_id)
        ids.append(computer_id)
    return ids


def _replace_user_computer_links(conn, user_id: int, computer_ids: list[int], extra_hosts: list[str]) -> str:
    conn.execute("DELETE FROM usuario_computadores WHERE usuario_id = ?", (user_id,))
    first_host = ""
    now = now_str()

    for computer_id in computer_ids:
        pc = conn.execute(
            "SELECT id, nome, host FROM computadores WHERE id = ?",
            (computer_id,),
        ).fetchone()
        if not pc:
            continue

        computador_host = (pc["host"] or pc["nome"] or "").strip()
        computador_nome = (pc["nome"] or computador_host).strip()

        if not computador_host:
            continue

        if not first_host:
            first_host = computador_host

        conn.execute(
            """
            INSERT OR IGNORE INTO usuario_computadores
            (usuario_id, computador_id, computador_host, computador_nome, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, pc["id"], computador_host, computador_nome, now, now),
        )

    for host in extra_hosts:
        pc = conn.execute(
            """
            SELECT id, nome, host
            FROM computadores
            WHERE UPPER(COALESCE(host, '')) = UPPER(?)
               OR UPPER(COALESCE(nome, '')) = UPPER(?)
            LIMIT 1
            """,
            (host, host),
        ).fetchone()

        computador_id = pc["id"] if pc else None
        computador_host = (pc["host"] if pc and pc["host"] else host).strip()
        computador_nome = (pc["nome"] if pc and pc["nome"] else host).strip()

        if not computador_host:
            continue

        if not first_host:
            first_host = computador_host

        conn.execute(
            """
            INSERT OR IGNORE INTO usuario_computadores
            (usuario_id, computador_id, computador_host, computador_nome, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, computador_id, computador_host, computador_nome, now, now),
        )

    return first_host


def _admin_password_is_valid(conn, password: str) -> bool:
    admin = conn.execute("SELECT * FROM usuarios WHERE id = ?", (g.user["id"],)).fetchone()
    return bool(admin and check_password_hash(admin["password_hash"], password))


def _count_active_admins(conn, ignore_user_id: int | None = None) -> int:
    if ignore_user_id is None:
        return conn.execute(
            "SELECT COUNT(*) FROM usuarios WHERE perfil = 'admin' AND ativo = 1 AND COALESCE(tipo_usuario, 'sistema') = 'sistema'"
        ).fetchone()[0]

    return conn.execute(
        """
        SELECT COUNT(*)
        FROM usuarios
        WHERE perfil = 'admin'
          AND ativo = 1
          AND COALESCE(tipo_usuario, 'sistema') = 'sistema'
          AND id <> ?
        """,
        (ignore_user_id,),
    ).fetchone()[0]


def _user_form_context(usuario=None, vinculos_usuario=None, grupos_usuario=None):
    with get_db() as conn:
        computadores_opcoes = _fetch_computer_options(conn)
        grupos_opcoes = _fetch_group_options(conn)
        if grupos_usuario is None and usuario:
            grupos_usuario = _fetch_user_group_links(conn, int(usuario["id"]))

    vinculos_usuario = vinculos_usuario or []
    grupos_usuario = grupos_usuario or []
    return {
        "usuario": usuario,
        "vinculos_usuario": vinculos_usuario,
        "computadores_opcoes": computadores_opcoes,
        "computadores_selecionados": _selected_link_ids(vinculos_usuario),
        "grupos_opcoes": grupos_opcoes,
        "grupos_selecionados": {int(group["id"]) for group in grupos_usuario},
        "return_to": safe_return_to(request.values.get("return_to"), "usuarios"),
    }



def _fetch_users_with_links(conn):
    raw_rows = conn.execute(
        """
        SELECT *
        FROM usuarios
        ORDER BY COALESCE(tipo_usuario, 'sistema'), ativo DESC, perfil, username
        """
    ).fetchall()
    rows = []
    for usuario in raw_rows:
        item = dict(usuario)
        vinculos = _fetch_user_computer_links(conn, usuario["id"])
        item["computadores_vinculados"] = [dict(v) for v in vinculos]
        item["computadores_vinculados_count"] = len(vinculos)
        grupos = _fetch_user_group_links(conn, usuario["id"])
        item["grupos_acesso"] = [dict(group) for group in grupos]
        item["grupos_acesso_count"] = len(grupos)
        rows.append(item)
    return rows


def _filter_users_for_export(rows, values):
    q = (values.get("q") or "").strip()
    tipo = (values.get("tipo") or "").strip()
    perfil = (values.get("perfil") or "").strip()
    status = (values.get("status") or "").strip()
    grupo = (values.get("grupo") or "").strip()
    origem = (values.get("origem") or "").strip()
    vinculo = (values.get("vinculo") or "").strip()
    filtered = []
    for user in rows:
        user_type = user.get("tipo_usuario") or "sistema"
        linked_names = [
            link.get("nome_atual") or link.get("computador_nome") or link.get("computador_host") or ""
            for link in user.get("computadores_vinculados", [])
        ]
        group_ids = {str(group_item.get("id")) for group_item in user.get("grupos_acesso", [])}
        search = " ".join([
            str(user.get("username") or ""),
            str(user.get("nome") or ""),
            str(user.get("origem") or ""),
            str(user.get("computador_host") or ""),
            str(user.get("perfil") or ""),
            *[str(item) for item in linked_names],
            *[str(group_item.get("nome") or "") for group_item in user.get("grupos_acesso", [])],
        ])
        if tipo and user_type != tipo:
            continue
        effective_profile = str(user.get("perfil") or "") if user_type == "sistema" else "sem_acesso"
        if perfil and effective_profile != perfil:
            continue
        if status and str(int(bool(user.get("ativo")))) != status:
            continue
        if grupo == "sem" and group_ids:
            continue
        if grupo and grupo != "sem" and grupo not in group_ids:
            continue
        if origem and normalize_search_text(user.get("origem")) != normalize_search_text(origem):
            continue
        computer_count = int(user.get("computadores_vinculados_count") or 0)
        if vinculo == "com" and computer_count <= 0:
            continue
        if vinculo == "sem" and computer_count > 0:
            continue
        if not matches_search_text(search, q):
            continue
        filtered.append(user)
    return filtered

def register_routes(app) -> None:
    @app.route("/usuarios")
    @admin_required
    def usuarios():
        with get_db() as conn:
            rows = _fetch_users_with_links(conn)

            resumo = {
                "total": conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0],
                "ativos": conn.execute("SELECT COUNT(*) FROM usuarios WHERE ativo = 1").fetchone()[0],
                "desativados": conn.execute("SELECT COUNT(*) FROM usuarios WHERE ativo = 0").fetchone()[0],
                "admins": conn.execute("SELECT COUNT(*) FROM usuarios WHERE perfil = 'admin' AND COALESCE(tipo_usuario, 'sistema') = 'sistema'").fetchone()[0],
                "visualizadores": conn.execute("SELECT COUNT(*) FROM usuarios WHERE perfil = 'visualizador' AND COALESCE(tipo_usuario, 'sistema') = 'sistema'").fetchone()[0],
                "sistema": conn.execute("SELECT COUNT(*) FROM usuarios WHERE COALESCE(tipo_usuario, 'sistema') = 'sistema'").fetchone()[0],
                "computador": conn.execute("SELECT COUNT(*) FROM usuarios WHERE COALESCE(tipo_usuario, 'sistema') = 'computador'").fetchone()[0],
                "vinculos_computadores": conn.execute("SELECT COUNT(*) FROM usuario_computadores").fetchone()[0],
                "vinculos_grupos": conn.execute("SELECT COUNT(*) FROM usuario_grupos").fetchone()[0],
                "filtrado": len(rows),
            }

        grupos_filtro = sorted(
            {group["id"]: group["nome"] for user in rows for group in user.get("grupos_acesso", [])}.items(),
            key=lambda item: str(item[1]).casefold(),
        )
        origens_filtro = sorted(
            {str(user.get("origem") or "").strip() for user in rows if str(user.get("origem") or "").strip()},
            key=str.casefold,
        )
        return render_template(
            "usuarios.html",
            usuarios=rows,
            resumo=resumo,
            grupos_filtro=grupos_filtro,
            origens_filtro=origens_filtro,
        )

    @app.route("/usuarios/exportar/<fmt>")
    @admin_required
    def usuarios_exportar(fmt: str):
        with get_db() as conn:
            users = _filter_users_for_export(_fetch_users_with_links(conn), request.args)
        data = build_user_report_rows(users)
        metadata = {
            "Busca": request.args.get("q") or "Todos",
            "Tipo": request.args.get("tipo") or "Todos",
            "Perfil": request.args.get("perfil") or "Todos",
            "Status": request.args.get("status") or "Todos",
            "Grupo": request.args.get("grupo") or "Todos",
            "Origem": request.args.get("origem") or "Todas",
            "Vínculo com computador": request.args.get("vinculo") or "Todos",
            "Quantidade": len(data),
        }
        keys = [item[0] for item in USER_COLUMNS]
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        if fmt == "csv":
            payload = make_csv_report(data, USER_COLUMNS, keys)
            mimetype = "text/csv; charset=utf-8"
        elif fmt == "xlsx":
            payload = make_user_xlsx(data, metadata)
            mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt == "pdf":
            payload = make_pdf_report("Relatório de Usuários", data, USER_COLUMNS, keys, metadata)
            mimetype = "application/pdf"
        else:
            flash("Formato de exportação inválido.", "error")
            return redirect(url_for("usuarios"))

        with get_db() as conn:
            log_event(conn, None, "Sistema", "exportacao", f"Exportação de usuários em {fmt}; {len(data)} registro(s).")
            conn.commit()
        return download_response(payload, f"usuarios_{stamp}.{fmt}", mimetype)

    @app.route("/usuarios/novo", methods=["GET", "POST"])
    @admin_required
    def usuario_novo():
        return_to = safe_return_to(request.values.get("return_to"), "usuarios")
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            nome = request.form.get("nome", "").strip()
            tipo_usuario = request.form.get("tipo_usuario", "sistema").strip()
            perfil = request.form.get("perfil", "visualizador").strip()
            password = request.form.get("password", "")
            force_password_change = 1 if request.form.get("force_password_change") == "on" else 0
            ativo = 1 if request.form.get("ativo") == "on" else 0
            origem = request.form.get("origem", "").strip() or ("Manual" if tipo_usuario == "computador" else "")

            if tipo_usuario not in VALID_USER_TYPES:
                flash("Tipo de usuário inválido.", "error")
                return render_template("usuario_form.html", **_user_form_context())

            if not username:
                flash("Informe o usuário/login.", "error")
                return render_template("usuario_form.html", **_user_form_context())

            if tipo_usuario == "sistema":
                if not password or perfil not in VALID_SYSTEM_PROFILES:
                    flash("Informe senha e perfil válidos para usuário do sistema.", "error")
                    return render_template("usuario_form.html", **_user_form_context())
                password_hash = generate_password_hash(password)
            else:
                perfil = "usuario_computador"
                password_hash = generate_password_hash("__sem_acesso__")
                force_password_change = 0

            try:
                with get_db() as conn:
                    conn.execute(
                        """
                        INSERT INTO usuarios
                        (username, password_hash, nome, perfil, ativo, criado_em, atualizado_em, tipo_usuario, origem, force_password_change)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (username, password_hash, nome, perfil, ativo, now_str(), now_str(), tipo_usuario, origem, force_password_change),
                    )
                    user_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

                    computer_ids = _parse_computer_ids(request.form.getlist("computadores_ids"))
                    extra_hosts = _parse_computer_hosts(request.form.get("computadores_hosts", ""))
                    first_host = _replace_user_computer_links(conn, user_id, computer_ids, extra_hosts)
                    if tipo_usuario == "computador":
                        conn.execute("UPDATE usuarios SET computador_host = ? WHERE id = ?", (first_host, user_id))

                    group_ids = _parse_group_ids(request.form.getlist("grupos_ids"))
                    group_count = _replace_user_group_links(
                        conn,
                        user_id,
                        group_ids if tipo_usuario == "sistema" and perfil == "visualizador" else [],
                    )

                    log_event(
                        conn,
                        None,
                        "Sistema",
                        "usuario",
                        f"Usuário {username} criado como {tipo_usuario}. Vínculos com PCs: {len(computer_ids) + len(extra_hosts)}. Grupos: {group_count}.",
                    )
                    conn.commit()
                flash("Usuário criado.", "success")
                return redirect(return_to)
            except sqlite3.IntegrityError:
                flash("Já existe um usuário com esse login.", "error")

        return render_template("usuario_form.html", **_user_form_context())

    @app.route("/usuarios/<int:user_id>/editar", methods=["GET", "POST"])
    @admin_required
    def usuario_editar(user_id: int):
        return_to = safe_return_to(request.values.get("return_to"), "usuarios")
        with get_db() as conn:
            usuario = conn.execute("SELECT * FROM usuarios WHERE id = ?", (user_id,)).fetchone()
            vinculos_usuario = _fetch_user_computer_links(conn, user_id) if usuario else []
            grupos_usuario = _fetch_user_group_links(conn, user_id) if usuario else []

        if not usuario:
            flash("Usuário não encontrado.", "error")
            return redirect(return_to)

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            nome = request.form.get("nome", "").strip()
            tipo_usuario = request.form.get("tipo_usuario", _usuario_tipo(usuario)).strip()
            ativo = 1 if request.form.get("ativo") == "on" else 0
            origem = request.form.get("origem", "").strip() or ("Inventário TI" if tipo_usuario == "computador" else "")
            perfil = request.form.get("perfil", "visualizador").strip()
            password = request.form.get("password", "")
            force_password_change = 1 if request.form.get("force_password_change") == "on" else 0
            admin_password = request.form.get("admin_password", "")

            if tipo_usuario not in VALID_USER_TYPES:
                flash("Tipo de usuário inválido.", "error")
                return render_template("usuario_form.html", **_user_form_context(usuario, vinculos_usuario, grupos_usuario))

            if not username:
                flash("Informe o usuário/login.", "error")
                return render_template("usuario_form.html", **_user_form_context(usuario, vinculos_usuario, grupos_usuario))

            if user_id == g.user["id"] and (not ativo or tipo_usuario != "sistema"):
                flash("Você não pode desativar ou converter o próprio usuário logado.", "error")
                return render_template("usuario_form.html", **_user_form_context(usuario, vinculos_usuario, grupos_usuario))

            try:
                with get_db() as conn:
                    if tipo_usuario == "sistema":
                        if perfil not in VALID_SYSTEM_PROFILES:
                            flash("Perfil inválido.", "error")
                            return render_template("usuario_form.html", **_user_form_context(usuario, vinculos_usuario, grupos_usuario))

                        if usuario["perfil"] == "admin" and (perfil != "admin" or not ativo):
                            if _count_active_admins(conn, user_id) == 0:
                                flash("Não é possível remover ou desativar o último administrador ativo.", "error")
                                return render_template("usuario_form.html", **_user_form_context(usuario, vinculos_usuario, grupos_usuario))

                        if _usuario_tipo(usuario) == "computador" and not password:
                            flash("Informe uma senha temporária para converter este cadastro em usuário do sistema.", "error")
                            return render_template("usuario_form.html", **_user_form_context(usuario, vinculos_usuario, grupos_usuario))

                        if password:
                            if not admin_password or not _admin_password_is_valid(conn, admin_password):
                                flash("Informe sua senha de administrador para redefinir a senha deste usuário.", "error")
                                return render_template("usuario_form.html", **_user_form_context(usuario, vinculos_usuario, grupos_usuario))

                            conn.execute(
                                """
                                UPDATE usuarios
                                SET username = ?, nome = ?, perfil = ?, ativo = ?, tipo_usuario = 'sistema',
                                    origem = NULL, computador_host = NULL, password_hash = ?,
                                    force_password_change = ?, atualizado_em = ?
                                WHERE id = ?
                                """,
                                (username, nome, perfil, ativo, generate_password_hash(password), force_password_change, now_str(), user_id),
                            )
                            desc = f"Usuário {username} atualizado e senha temporária definida."
                        else:
                            conn.execute(
                                """
                                UPDATE usuarios
                                SET username = ?, nome = ?, perfil = ?, ativo = ?, tipo_usuario = 'sistema',
                                    origem = NULL, computador_host = NULL, force_password_change = ?, atualizado_em = ?
                                WHERE id = ?
                                """,
                                (username, nome, perfil, ativo, force_password_change, now_str(), user_id),
                            )
                            desc = f"Usuário {username} atualizado."

                        computer_ids = _parse_computer_ids(request.form.getlist("computadores_ids"))
                        extra_hosts = _parse_computer_hosts(request.form.get("computadores_hosts", ""))
                        _replace_user_computer_links(conn, user_id, computer_ids, extra_hosts)
                        group_ids = _parse_group_ids(request.form.getlist("grupos_ids"))
                        group_count = _replace_user_group_links(
                            conn,
                            user_id,
                            group_ids if perfil == "visualizador" else [],
                        )
                        desc += f" Vínculos com PCs: {len(computer_ids) + len(extra_hosts)}. Grupos: {group_count}."

                    else:
                        computer_ids = _parse_computer_ids(request.form.getlist("computadores_ids"))
                        extra_hosts = _parse_computer_hosts(request.form.get("computadores_hosts", ""))
                        first_host = _replace_user_computer_links(conn, user_id, computer_ids, extra_hosts)
                        _replace_user_group_links(conn, user_id, [])

                        conn.execute(
                            """
                            UPDATE usuarios
                            SET username = ?, nome = ?, perfil = 'usuario_computador', ativo = ?,
                                tipo_usuario = 'computador', origem = ?, computador_host = ?,
                                password_hash = ?, force_password_change = 0, atualizado_em = ?
                            WHERE id = ?
                            """,
                            (username, nome, ativo, origem, first_host, generate_password_hash("__sem_acesso__"), now_str(), user_id),
                        )
                        desc = f"Utilizador de computador {username} atualizado. Vínculos: {len(computer_ids) + len(extra_hosts)}."

                    log_event(conn, None, "Sistema", "usuario", desc)
                    conn.commit()

                flash("Usuário atualizado.", "success")
                return redirect(return_to)
            except sqlite3.IntegrityError:
                flash("Já existe outro usuário com esse login.", "error")

            with get_db() as conn:
                usuario = conn.execute("SELECT * FROM usuarios WHERE id = ?", (user_id,)).fetchone()
                vinculos_usuario = _fetch_user_computer_links(conn, user_id)
                grupos_usuario = _fetch_user_group_links(conn, user_id)

        return render_template("usuario_form.html", **_user_form_context(usuario, vinculos_usuario, grupos_usuario))

    @app.route("/usuarios/<int:user_id>/excluir", methods=["POST"])
    @admin_required
    def usuario_excluir(user_id: int):
        return_to = safe_return_to(request.values.get("return_to"), "usuarios")
        if user_id == g.user["id"]:
            flash("Você não pode excluir o próprio usuário logado.", "error")
            return redirect(return_to)

        with get_db() as conn:
            usuario = conn.execute("SELECT * FROM usuarios WHERE id = ?", (user_id,)).fetchone()
            if not usuario:
                flash("Usuário não encontrado.", "error")
                return redirect(return_to)

            if usuario["perfil"] == "admin" and usuario["ativo"]:
                if _count_active_admins(conn, user_id) == 0:
                    flash("Não é possível excluir o último administrador ativo.", "error")
                    return redirect(return_to)

            username = usuario["username"]
            conn.execute("DELETE FROM usuario_computadores WHERE usuario_id = ?", (user_id,))
            conn.execute("DELETE FROM usuarios WHERE id = ?", (user_id,))
            log_event(conn, None, "Sistema", "usuario", f"Usuário {username} excluído.")
            conn.commit()

        flash("Usuário excluído.", "success")
        return redirect(return_to)