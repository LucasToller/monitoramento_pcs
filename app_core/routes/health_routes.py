from __future__ import annotations

from flask import jsonify

from app_core.runtime_health import build_health_snapshot, runtime_snapshot


def register_routes(app) -> None:
    @app.route("/health/live")
    def health_live():
        runtime = runtime_snapshot()
        response = jsonify(
            {
                "ok": True,
                "status": "alive",
                "uptime_seconds": runtime["uptime_seconds"],
            }
        )
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    @app.route("/health/ready")
    def health_ready():
        snapshot = build_health_snapshot()
        response = jsonify(snapshot)
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response, 200 if snapshot["ok"] else 503