import secrets

from flask import flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app_core.auth import current_session_id, current_user, login_required, safe_next_url, user_home_url
from app_core.database import get_db
from app_core.events import log_event
from app_core.security import (
    clear_login_failures,
    login_is_blocked,
    login_rate_limit_key,
    rate_limit_error_message,
    register_login_failure,
)
from app_core.utils import now_str


def register_routes(app) -> None:
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None:
            return redirect(user_home_url(g.user["perfil"]))
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            rate_key = login_rate_limit_key(username)
            blocked, wait_seconds = login_is_blocked(rate_key)
            if blocked:
                flash(rate_limit_error_message(wait_seconds), "error")
                return render_template("login.html", login_username=username), 429

            with get_db() as conn:
                user = conn.execute(
                    "SELECT * FROM usuarios WHERE username = ?",
                    (username,),
                ).fetchone()
                password_matches = bool(
                    user
                    and user["password_hash"]
                    and check_password_hash(user["password_hash"], password)
                )

                if password_matches:
                    clear_login_failures(rate_key)
                    user_type = user["tipo_usuario"] if "tipo_usuario" in user.keys() and user["tipo_usuario"] else "sistema"
                    has_system_access = user_type == "sistema" and user["perfil"] in ("admin", "visualizador")

                    if not user["ativo"]:
                        log_event(
                            conn,
                            None,
                            "Sistema",
                            "login_negado",
                            f"Tentativa de login recusada para usuário inativo {user['username']}.",
                            usuario_id=user["id"],
                            usuario_username=user["username"],
                        )
                        conn.commit()
                        flash("Este usuário está inativo. Entre em contato com um administrador.", "error")
                        return render_template("login.html", login_username=username), 403

                    if not has_system_access:
                        log_event(
                            conn,
                            None,
                            "Sistema",
                            "login_negado",
                            f"Tentativa de login recusada para cadastro sem acesso ao sistema: {user['username']}.",
                            usuario_id=user["id"],
                            usuario_username=user["username"],
                        )
                        conn.commit()
                        flash("Este cadastro não possui permissão para acessar o sistema.", "error")
                        return render_template("login.html", login_username=username), 403

                    session.clear()
                    session["user_id"] = user["id"]
                    session["perfil"] = user["perfil"]
                    session["session_id"] = secrets.token_urlsafe(24)
                    conn.execute("UPDATE usuarios SET ultimo_login = ? WHERE id = ?", (now_str(), user["id"]))
                    force_change = bool(user["force_password_change"] if "force_password_change" in user.keys() else 0)
                    log_event(
                        conn,
                        None,
                        "Sistema",
                        "login",
                        f"Login realizado por {user['username']}.",
                        usuario_id=user["id"],
                        usuario_username=user["username"],
                    )
                    conn.commit()
                    if force_change:
                        flash("Troque sua senha antes de continuar.", "warning")
                        return redirect(url_for("alterar_senha", obrigatoria=1))
                    return redirect(safe_next_url(request.args.get("next"), user["perfil"]))
            register_login_failure(rate_key)
            flash("Usuário ou senha inválidos.", "error")
            return render_template("login.html", login_username=username), 401
        return render_template("login.html", login_username="")


    @app.route("/trocar-senha", methods=["GET", "POST"])
    def trocar_senha_login():
        if g.user is not None:
            return redirect(url_for("alterar_senha"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            rate_key = login_rate_limit_key(username)
            blocked, wait_seconds = login_is_blocked(rate_key)
            if blocked:
                flash(rate_limit_error_message(wait_seconds), "error")
                return render_template("trocar_senha_login.html", login_username=username), 429

            senha_atual = request.form.get("senha_atual", "")
            nova_senha = request.form.get("nova_senha", "")
            confirmar_senha = request.form.get("confirmar_senha", "")

            if len(nova_senha) < 8:
                flash("A nova senha deve ter pelo menos 8 caracteres.", "error")
                return render_template("trocar_senha_login.html", login_username=username)

            if nova_senha != confirmar_senha:
                flash("A confirmação da nova senha não confere.", "error")
                return render_template("trocar_senha_login.html", login_username=username)

            with get_db() as conn:
                usuario = conn.execute(
                    "SELECT * FROM usuarios WHERE username = ?",
                    (username,),
                ).fetchone()
                password_matches = bool(
                    usuario
                    and usuario["password_hash"]
                    and check_password_hash(usuario["password_hash"], senha_atual)
                )

                if not password_matches:
                    register_login_failure(rate_key)
                    flash("Usuário ou senha atual inválidos.", "error")
                    return render_template("trocar_senha_login.html", login_username=username), 401

                clear_login_failures(rate_key)
                user_type = usuario["tipo_usuario"] if "tipo_usuario" in usuario.keys() and usuario["tipo_usuario"] else "sistema"
                has_system_access = user_type == "sistema" and usuario["perfil"] in ("admin", "visualizador")

                if not usuario["ativo"]:
                    flash("Este usuário está inativo. Entre em contato com um administrador.", "error")
                    return render_template("trocar_senha_login.html", login_username=username), 403

                if not has_system_access:
                    flash("Este cadastro não possui permissão para alterar senha de acesso ao sistema.", "error")
                    return render_template("trocar_senha_login.html", login_username=username), 403

                if check_password_hash(usuario["password_hash"], nova_senha):
                    flash("A nova senha deve ser diferente da senha atual.", "error")
                    return render_template("trocar_senha_login.html", login_username=username)

                conn.execute(
                    """
                    UPDATE usuarios
                    SET password_hash = ?, force_password_change = 0, atualizado_em = ?
                    WHERE id = ?
                    """,
                    (generate_password_hash(nova_senha), now_str(), usuario["id"]),
                )
                log_event(
                    conn,
                    None,
                    "Sistema",
                    "senha",
                    f"Senha alterada pela tela de login para o usuário {usuario['username']}.",
                    usuario_id=usuario["id"],
                    usuario_username=usuario["username"],
                )
                conn.commit()

            flash("Senha alterada. Faça login com a nova senha.", "success")
            return redirect(url_for("login"))

        return render_template("trocar_senha_login.html", login_username="")


    @app.route("/alterar-senha", methods=["GET", "POST"])
    @login_required
    def alterar_senha():
        obrigatoria = request.args.get("obrigatoria") == "1"
        user = current_user()

        if request.method == "POST":
            senha_atual = request.form.get("senha_atual", "")
            nova_senha = request.form.get("nova_senha", "")
            confirmar_senha = request.form.get("confirmar_senha", "")

            if len(nova_senha) < 8:
                flash("A nova senha deve ter pelo menos 8 caracteres.", "error")
                return render_template("alterar_senha.html", obrigatoria=obrigatoria)

            if nova_senha != confirmar_senha:
                flash("A confirmação da nova senha não confere.", "error")
                return render_template("alterar_senha.html", obrigatoria=obrigatoria)

            with get_db() as conn:
                usuario = conn.execute(
                    "SELECT * FROM usuarios WHERE id = ? AND ativo = 1",
                    (user["id"],),
                ).fetchone()

                if not usuario or not check_password_hash(usuario["password_hash"], senha_atual):
                    flash("Senha atual inválida.", "error")
                    return render_template("alterar_senha.html", obrigatoria=obrigatoria)

                if check_password_hash(usuario["password_hash"], nova_senha):
                    flash("A nova senha deve ser diferente da senha atual.", "error")
                    return render_template("alterar_senha.html", obrigatoria=obrigatoria)

                conn.execute(
                    """
                    UPDATE usuarios
                    SET password_hash = ?, force_password_change = 0, atualizado_em = ?
                    WHERE id = ?
                    """,
                    (generate_password_hash(nova_senha), now_str(), user["id"]),
                )
                log_event(
                    conn,
                    None,
                    "Sistema",
                    "senha",
                    f"Senha alterada pelo próprio usuário {user['username']}.",
                    usuario_id=user["id"],
                    usuario_username=user["username"],
                )
                conn.commit()

            flash("Senha alterada com sucesso.", "success")
            return redirect(user_home_url(user["perfil"]))

        return render_template("alterar_senha.html", obrigatoria=obrigatoria)


    @app.route("/logout")
    @login_required
    def logout():
        username = g.user["username"]
        user_id = g.user["id"]
        login_session_id = current_session_id()
        with get_db() as conn:
            log_event(
                conn,
                None,
                "Sistema",
                "logout",
                f"Logout realizado por {username}.",
                usuario_id=user_id,
                usuario_username=username,
            )
            conn.commit()
        from app_core.wallboard_sessions import close_wallboard_tabs_for_login

        close_wallboard_tabs_for_login(int(user_id), login_session_id, reason="logout")
        session.clear()
        flash("Sessão encerrada.", "success")
        return redirect(url_for("login"))