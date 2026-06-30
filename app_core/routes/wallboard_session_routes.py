from flask import g, jsonify, request

from app_core.auth import current_session_id, login_required
from app_core.config import (
    WALLBOARD_SESSION_HEARTBEAT_SECONDS,
    WALLBOARD_SESSION_TIMEOUT_SECONDS,
)
from app_core.vnc_capacity import get_vnc_capacity_limits
from app_core.wallboard_sessions import (
    check_wallboard_live_tab_capacity,
    close_wallboard_tab,
    pause_wallboard_tab,
    register_wallboard_tab,
    resume_wallboard_tab,
    touch_wallboard_tab,
)


def _payload_identity(payload: dict) -> tuple[str, str]:
    tab_id = str(payload.get("tab_id") or "")[:128]
    page_instance_id = str(payload.get("page_instance_id") or "")[:128]
    return tab_id, page_instance_id


def _live_capacity_payload(payload: dict, tab_id: str, page_instance_id: str) -> dict:
    if str(payload.get("mode") or "compacto").strip().lower() != "vnc":
        return {
            "live_mode_allowed": True,
            "live_mode_reason": "",
        }

    limits = get_vnc_capacity_limits()
    result = check_wallboard_live_tab_capacity(
        tab_id=tab_id,
        page_instance_id=page_instance_id,
        user_id=int(g.user["id"]),
        login_session_id=current_session_id(),
        max_live_tabs_per_user=limits.max_live_tabs_per_user,
    )
    return {
        "live_mode_allowed": bool(result.get("ok")),
        "live_mode_reason": str(result.get("reason") or ""),
        "max_live_tabs_per_user": limits.max_live_tabs_per_user,
        "active_live_tabs": int(result.get("active_live_tabs") or 0),
    }


def register_routes(app) -> None:
    @app.route("/api/wallboard/session/register", methods=["POST"])
    @login_required
    def api_wallboard_session_register():
        payload = request.get_json(silent=True) or {}
        tab_id, page_instance_id = _payload_identity(payload)
        result = register_wallboard_tab(
            tab_id=tab_id,
            page_instance_id=page_instance_id,
            user_id=int(g.user["id"]),
            username=str(g.user["username"]),
            login_session_id=current_session_id(),
            mode=payload.get("mode"),
            visibility=payload.get("visibility"),
            filters=payload.get("filters"),
            live_pc_ids=payload.get("live_pc_ids"),
        )
        if not result.get("ok"):
            status = 409 if result.get("reason") == "tab_id_in_use" else 400
            return jsonify(result), status
        return jsonify(
            {
                **result,
                **_live_capacity_payload(payload, tab_id, page_instance_id),
                "heartbeat_seconds": WALLBOARD_SESSION_HEARTBEAT_SECONDS,
                "timeout_seconds": WALLBOARD_SESSION_TIMEOUT_SECONDS,
            }
        )

    @app.route("/api/wallboard/session/heartbeat", methods=["POST"])
    @login_required
    def api_wallboard_session_heartbeat():
        payload = request.get_json(silent=True) or {}
        tab_id, page_instance_id = _payload_identity(payload)
        ok = touch_wallboard_tab(
            tab_id=tab_id,
            page_instance_id=page_instance_id,
            user_id=int(g.user["id"]),
            login_session_id=current_session_id(),
            mode=payload.get("mode"),
            visibility=payload.get("visibility"),
            filters=payload.get("filters"),
            live_pc_ids=payload.get("live_pc_ids"),
        )
        if not ok:
            return jsonify({"ok": False, "error": "Sessão desta aba não está mais ativa."}), 410
        return jsonify(
            {
                "ok": True,
                **_live_capacity_payload(payload, tab_id, page_instance_id),
            }
        )

    @app.route("/api/wallboard/session/pause", methods=["POST"])
    @login_required
    def api_wallboard_session_pause():
        payload = request.get_json(silent=True) or {}
        tab_id, page_instance_id = _payload_identity(payload)
        result = pause_wallboard_tab(
            tab_id=tab_id,
            page_instance_id=page_instance_id,
            user_id=int(g.user["id"]),
            login_session_id=current_session_id(),
            reason=str(payload.get("reason") or "pausa")[:80],
        )
        status = 200 if result.get("ok") else 410
        return jsonify(result), status

    @app.route("/api/wallboard/session/resume", methods=["POST"])
    @login_required
    def api_wallboard_session_resume():
        payload = request.get_json(silent=True) or {}
        tab_id, page_instance_id = _payload_identity(payload)
        result = resume_wallboard_tab(
            tab_id=tab_id,
            page_instance_id=page_instance_id,
            user_id=int(g.user["id"]),
            login_session_id=current_session_id(),
            visibility=payload.get("visibility"),
        )
        if not result.get("ok"):
            return jsonify(result), 410
        return jsonify(
            {
                **result,
                **_live_capacity_payload(payload, tab_id, page_instance_id),
            }
        )

    @app.route("/api/wallboard/session/close", methods=["POST"])
    @login_required
    def api_wallboard_session_close():
        payload = request.get_json(silent=True) or {}
        tab_id, page_instance_id = _payload_identity(payload)
        closed = close_wallboard_tab(
            tab_id=tab_id,
            page_instance_id=page_instance_id,
            user_id=int(g.user["id"]),
            login_session_id=current_session_id(),
            reason=str(payload.get("reason") or "fechamento")[:80],
        )
        return jsonify({"ok": True, "closed": closed})