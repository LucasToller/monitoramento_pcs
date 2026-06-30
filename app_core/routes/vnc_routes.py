import logging
import secrets

from flask import flash, g, jsonify, redirect, render_template, request, url_for

from app_core.auth import admin_required, computer_access_required, current_session_id
from app_core.config import (
    BASE_DIR,
    PUBLIC_SERVER_HOST,
    ULTRAVNC_AUTH_FAILURE_COOLDOWN_SECONDS,
    ULTRAVNC_AUTO_PASSWORDS_ENABLED,
    ULTRAVNC_SAFE_AUTO_DISCOVERY_ENABLED,
    WEBSOCKIFY_HEARTBEAT_SECONDS,
)
from app_core.database import get_db
from app_core.events import log_event
from app_core.monitoring import access_mode_label, check_computer, status_info, target_address
from app_core.utils import now_str
from app_core.vnc_capacity import get_vnc_capacity_limits
from app_core.wallboard_sessions import (
    attach_wallboard_vnc_client,
    check_wallboard_live_tab_capacity,
    detach_wallboard_vnc_client,
    validate_and_touch_wallboard_client,
    wallboard_tab_is_active,
)
from app_core.vnc_service import (
    configured_vnc_password_slots,
    masked_vnc_slot,
    persist_validated_vnc_slot,
    register_known_slot_auth_failure,
    release_websockify_client,
    start_websockify_for_pc,
    stop_websockify_for_pc,
    touch_websockify_for_pc,
    vnc_password_options_for_pc,
)


logger = logging.getLogger("monitoramento.vnc")


def register_routes(app) -> None:
    @app.route("/computadores/<int:pc_id>/reiniciar-vnc", methods=["POST"])
    @admin_required
    def reiniciar_vnc(pc_id: int):
        pc = check_computer(pc_id, record_ping_sample=False, force_check=True)
        if not pc:
            flash("Computador não encontrado.", "error")
            return redirect(url_for("computadores"))

        stop_websockify_for_pc(pc_id)
        port = None
        info = status_info(pc["status"], pc["vnc_status"], pc["ativo"], 1)

        start_result = None
        if info["vnc_ready"]:
            start_result = start_websockify_for_pc(
                pc_id,
                user_id=int(g.user["id"]),
                source="reinicio_manual",
            )
            port = start_result.port if start_result.ok else None

        with get_db() as conn:
            log_event(conn, pc_id, pc["nome"], "vnc", "Conexão Websockify/VNC reiniciada manualmente.")
            conn.commit()

        if port:
            flash(f"Conexão VNC reiniciada na porta local {port}.", "success")
        elif start_result and start_result.message:
            flash(start_result.message, "warning" if start_result.capacity_limited else "error")
        else:
            flash(f"Conexão VNC parada. Status atual: {info['label']}.", "error")

        return redirect(request.referrer or url_for("computador_detalhes", pc_id=pc_id))

    @app.route("/api/vnc/password-slot/<int:pc_id>", methods=["POST"])
    @computer_access_required(require_vnc=True)
    def api_vnc_password_slot(pc_id: int):
        payload = request.get_json(silent=True) or {}
        try:
            slot = int(payload.get("slot"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Slot inválido."}), 400

        if slot not in configured_vnc_password_slots():
            return jsonify({"ok": False, "error": "Slot não configurado no .env."}), 400

        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
            if not pc:
                return jsonify({"ok": False, "error": "Computador não encontrado."}), 404

            # Não executa novo ping/TCP aqui. A chamada ocorre somente depois que
            # o noVNC confirmou a autenticação; manter o endpoint curto evita que
            # rotação de cards ou abas lentas interrompam a persistência do slot.
            result = persist_validated_vnc_slot(conn, pc_id, slot)
            if not result.get("ok"):
                return jsonify(result), 404

            if result["changed"]:
                log_event(
                    conn,
                    pc_id,
                    pc["nome"],
                    "vnc_senha",
                    f"Slot de senha UltraVNC validado: {slot}.",
                    str(result.get("previous_slot") or ""),
                    str(slot),
                )
            elif result["revalidated"]:
                log_event(
                    conn,
                    pc_id,
                    pc["nome"],
                    "vnc_senha",
                    f"Slot de senha UltraVNC revalidado: {slot}.",
                )
            conn.commit()

        return jsonify(
            {
                "ok": True,
                "slot": slot,
                "validated_at": result["validated_at"],
                "failures": 0,
            }
        )

    @app.route("/api/vnc/password-slot/<int:pc_id>/limpar", methods=["POST"])
    @admin_required
    def api_vnc_password_slot_limpar(pc_id: int):
        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
            if not pc:
                return jsonify({"ok": False, "error": "Computador não encontrado."}), 404
            conn.execute(
                """
                UPDATE computadores
                   SET vnc_password_slot = NULL,
                       vnc_password_slot_validado_em = NULL,
                       vnc_password_slot_falhas = 0,
                       vnc_password_slot_ultima_falha = NULL,
                       vnc_password_slot_ultimo_erro = NULL,
                       atualizado_em = ?
                 WHERE id = ?
                """,
                (now_str(), pc_id),
            )
            log_event(conn, pc_id, pc["nome"], "vnc_senha", "Cache de senha UltraVNC limpo.")
            conn.commit()

        return jsonify({"ok": True})

    @app.route("/computadores/<int:pc_id>/limpar-senha-vnc", methods=["POST"])
    @admin_required
    def limpar_senha_vnc(pc_id: int):
        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
            if not pc:
                flash("Computador não encontrado.", "error")
                return redirect(url_for("computadores"))
            conn.execute(
                """
                UPDATE computadores
                   SET vnc_password_slot = NULL,
                       vnc_password_slot_validado_em = NULL,
                       vnc_password_slot_falhas = 0,
                       vnc_password_slot_ultima_falha = NULL,
                       vnc_password_slot_ultimo_erro = NULL,
                       atualizado_em = ?
                 WHERE id = ?
                """,
                (now_str(), pc_id),
            )
            log_event(conn, pc_id, pc["nome"], "vnc_senha", "Cache de senha UltraVNC limpo manualmente.")
            conn.commit()

        flash("Cache de senha UltraVNC limpo para este computador.", "success")
        return redirect(request.referrer or url_for("computador_detalhes", pc_id=pc_id))

    @app.route("/api/vnc/auth-event/<int:pc_id>", methods=["POST"])
    @computer_access_required(require_vnc=True)
    def api_vnc_auth_event(pc_id: int):
        payload = request.get_json(silent=True) or {}
        event_name = str(payload.get("event") or "unknown")[:40]
        reason = str(payload.get("reason") or "")[:300]
        credential_types = payload.get("credential_types") or []
        if not isinstance(credential_types, list):
            credential_types = []
        credential_types = [str(item)[:40] for item in credential_types[:5]]

        try:
            slot = int(payload.get("slot") or 0)
        except (TypeError, ValueError):
            slot = 0

        cache_result = {"counted": False, "slot_invalidated": False}
        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
            if pc and event_name == "attempt_failed":
                cache_result = register_known_slot_auth_failure(conn, pc_id, slot, reason)
                if cache_result.get("counted"):
                    if cache_result.get("slot_invalidated"):
                        log_event(
                            conn,
                            pc_id,
                            pc["nome"],
                            "vnc_senha",
                            (
                                f"Slot de senha UltraVNC {slot} invalidado após "
                                f"{cache_result['failures']} recusas explícitas de autenticação."
                            ),
                            str(slot),
                            "",
                        )
                    conn.commit()

        target = target_address(pc) if pc else ""

        logger.info(
            "Evento de autenticação VNC: pc=%s evento=%s slot=%s destino=%s credenciais=%s motivo=%s",
            pc_id,
            event_name,
            slot or "-",
            target or "-",
            ",".join(credential_types) or "-",
            reason or "-",
        )
        return jsonify({"ok": True, "cache": cache_result})

    @app.route("/api/vnc/heartbeat/<int:pc_id>", methods=["POST"])
    @computer_access_required(require_vnc=True)
    def api_vnc_heartbeat(pc_id: int):
        payload = request.get_json(silent=True) or {}
        client_token = str(payload.get("client_token") or "")[:128]
        tab_id = str(payload.get("wallboard_tab_id") or "")[:128]
        page_instance_id = str(payload.get("wallboard_page_id") or "")[:128]

        client_validation = validate_and_touch_wallboard_client(
            pc_id=pc_id,
            client_token=client_token,
            tab_id=tab_id,
            page_instance_id=page_instance_id,
            user_id=int(g.user["id"]),
            login_session_id=current_session_id(),
        )
        if client_validation is False:
            detach_wallboard_vnc_client(client_token)
            release_websockify_client(pc_id, client_token)
            return jsonify({"ok": False, "error": "Sessão da aba do Wallboard expirou."}), 410

        if touch_websockify_for_pc(pc_id, client_token):
            return jsonify({"ok": True})
        return jsonify({"ok": False, "error": "Proxy Websockify não está ativo."}), 410

    @app.route("/api/vnc/release/<int:pc_id>", methods=["POST"])
    @computer_access_required(require_vnc=True)
    def api_vnc_release(pc_id: int):
        payload = request.get_json(silent=True) or {}
        client_token = str(payload.get("client_token") or "")[:128]
        detach_wallboard_vnc_client(client_token)
        release_websockify_client(pc_id, client_token)
        return jsonify({"ok": True})

    @app.route("/vnc/<int:pc_id>")
    @computer_access_required(require_vnc=True)
    def vnc(pc_id: int):
        return render_vnc_page(pc_id, embedded=False)

    @app.route("/vnc_embed/<int:pc_id>")
    @computer_access_required(require_vnc=True)
    def vnc_embed(pc_id: int):
        return render_vnc_page(pc_id, embedded=True)


def render_vnc_page(pc_id: int, embedded: bool):
    # O Wallboard já recebe o estado atualizado pelo monitoramento em background.
    # Fazer outro ping e outro teste TCP para cada iframe criava dezenas de
    # verificações extras justamente durante a abertura das telas ao vivo.
    if embedded:
        with get_db() as conn:
            pc = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone()
    else:
        pc = check_computer(pc_id, record_ping_sample=False, force_check=True)

    if not pc:
        return "Computador não encontrado.", 404

    wallboard_tab_id = str(request.args.get("wallboard_tab_id") or "")[:128]
    wallboard_page_id = str(request.args.get("wallboard_page_id") or "")[:128]
    login_session_id = current_session_id()
    if embedded and not wallboard_tab_is_active(
        tab_id=wallboard_tab_id,
        page_instance_id=wallboard_page_id,
        user_id=int(g.user["id"]),
        login_session_id=login_session_id,
    ):
        return render_template(
            "vnc_error.html",
            pc=pc,
            embedded=embedded,
            error_message="A sessão desta aba do Wallboard não está ativa.",
            error_detail="Atualize o Wallboard para registrar novamente a aba antes de abrir as telas ao vivo.",
        ), 410

    limits = get_vnc_capacity_limits()
    if embedded:
        live_tab_capacity = check_wallboard_live_tab_capacity(
            tab_id=wallboard_tab_id,
            page_instance_id=wallboard_page_id,
            user_id=int(g.user["id"]),
            login_session_id=login_session_id,
            max_live_tabs_per_user=limits.max_live_tabs_per_user,
        )
        if not live_tab_capacity.get("ok"):
            if live_tab_capacity.get("reason") == "live_tab_limit":
                return render_template(
                    "vnc_error.html",
                    pc=pc,
                    embedded=embedded,
                    capacity_limited=True,
                    error_message="Limite de abas ao vivo deste usuário atingido.",
                    error_detail=(
                        "O status continua sendo atualizado. Feche outra aba ao vivo ou altere-a para o modo compacto. "
                        f"Limite atual: {limits.max_live_tabs_per_user} aba(s)."
                    ),
                ), 429
            return render_template(
                "vnc_error.html",
                pc=pc,
                embedded=embedded,
                error_message="A sessão desta aba do Wallboard não está ativa.",
                error_detail="Atualize o Wallboard antes de abrir novamente as telas ao vivo.",
            ), 410

    info = status_info(
        pc["status"],
        pc["vnc_status"],
        pc["ativo"],
        (pc["ping_ativo"] if "ping_ativo" in pc.keys() else 1) if embedded else 1,
    )
    if not info["vnc_ready"]:
        return render_template("vnc_unavailable.html", pc=pc, embedded=embedded, status=info)

    novnc_rfb_file = BASE_DIR / "static" / "novnc" / "core" / "rfb.js"
    if not novnc_rfb_file.exists():
        return render_template("novnc_missing.html", pc=pc, embedded=embedded)

    client_token = secrets.token_urlsafe(24)
    start_result = start_websockify_for_pc(
        pc_id,
        client_token,
        user_id=int(g.user["id"]),
        source="wallboard" if embedded else "direto",
        tab_id=wallboard_tab_id if embedded else "",
    )
    if not start_result.ok or not start_result.port:
        status_code = 429 if start_result.capacity_limited else 500
        return render_template(
            "vnc_error.html",
            pc=pc,
            embedded=embedded,
            capacity_limited=start_result.capacity_limited,
            error_message=start_result.message or "Não foi possível iniciar o proxy Websockify.",
            error_detail=start_result.detail or "Consulte os logs do servidor e tente novamente.",
            retry_after_seconds=start_result.retry_after_seconds,
        ), status_code
    ws_port = start_result.port

    if embedded and not attach_wallboard_vnc_client(
        tab_id=wallboard_tab_id,
        page_instance_id=wallboard_page_id,
        user_id=int(g.user["id"]),
        login_session_id=login_session_id,
        pc_id=pc_id,
        client_token=client_token,
    ):
        release_websockify_client(pc_id, client_token)
        return render_template(
            "vnc_error.html",
            pc=pc,
            embedded=embedded,
            error_message="A sessão desta aba expirou durante o carregamento.",
            error_detail="Atualize o Wallboard para continuar.",
        ), 410

    with get_db() as conn:
        log_event(conn, pc_id, pc["nome"], "acesso_vnc", "Tela VNC aberta no navegador.")
        conn.commit()

    selected_target = target_address(pc)
    try:
        known_slot = int(pc["vnc_password_slot"] or 0)
    except (TypeError, ValueError):
        known_slot = 0

    vnc_config = {
        "pcId": pc_id,
        "embedded": bool(embedded),
        "publicHost": PUBLIC_SERVER_HOST,
        "websockifyPort": ws_port,
        "passwordOptions": vnc_password_options_for_pc(pc, embedded=embedded),
        "autoPasswordsEnabled": bool(ULTRAVNC_AUTO_PASSWORDS_ENABLED),
        "safeAutoDiscoveryEnabled": bool(ULTRAVNC_SAFE_AUTO_DISCOVERY_ENABLED),
        "authFailureCooldownSeconds": ULTRAVNC_AUTH_FAILURE_COOLDOWN_SECONDS,
        "heartbeatSeconds": WEBSOCKIFY_HEARTBEAT_SECONDS,
        "clientToken": client_token,
        "wallboardTabId": wallboard_tab_id if embedded else "",
        "wallboardPageId": wallboard_page_id if embedded else "",
        "knownSlot": known_slot,
        "targetAddress": selected_target,
        "accessMode": access_mode_label(pc["modo_acesso"]),
    }

    return render_template(
        "vnc_frame.html",
        pc=pc,
        embedded=embedded,
        masked_vnc_slot=masked_vnc_slot(pc),
        vnc_config=vnc_config,
    )