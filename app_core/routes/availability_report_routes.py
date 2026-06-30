from __future__ import annotations

from datetime import datetime

from flask import flash, redirect, render_template, request, url_for

from app_core.auth import admin_required
from app_core.availability_reports import (
    EXPORT_DETAIL_LIMIT,
    availability_report_metadata,
    availability_report_options,
    build_availability_report,
    normalize_availability_filters,
)
from app_core.database import get_db
from app_core.events import log_event
from app_core.operational_settings import get_operational_values
from app_core.ping_cleanup import delete_ping_samples
from app_core.services.reports import (
    AVAILABILITY_PDF_KEYS,
    AVAILABILITY_REPORT_COLUMNS,
    make_availability_xlsx,
    make_csv_report,
    make_pdf_report,
)
from app_core.utils import download_response, safe_return_to


_REPORT_SETTING_KEYS = [
    "PING_HISTORY_INTERVAL_SECONDS",
    "PING_HISTORY_MAX_WORKERS",
    "PING_HISTORY_RETENTION_DAYS",
    "PING_TIMEOUT_MS",
]


def register_routes(app) -> None:
    @app.route("/relatorios/disponibilidade")
    @admin_required
    def relatorio_disponibilidade():
        filters = normalize_availability_filters(request.args)
        with get_db() as conn:
            options = availability_report_options(conn)
            settings = get_operational_values(conn, _REPORT_SETTING_KEYS)
            report = build_availability_report(conn, filters, settings)

        return render_template(
            "relatorio_disponibilidade.html",
            filtros=filters,
            report=report,
            categorias=options["categorias"],
            setores=options["setores"],
            criticidades=options["criticidades"],
            computadores=options["computadores"],
            retention_days=int(settings["PING_HISTORY_RETENTION_DAYS"]),
            return_to=request.full_path.rstrip("?"),
        )

    @app.route("/relatorios/disponibilidade/exportar/<fmt>")
    @admin_required
    def relatorio_disponibilidade_exportar(fmt: str):
        fmt = str(fmt or "").strip().lower()
        filters = normalize_availability_filters(request.args)

        with get_db() as conn:
            settings = get_operational_values(conn, _REPORT_SETTING_KEYS)
            report = build_availability_report(
                conn,
                filters,
                settings,
                detail_limit=EXPORT_DETAIL_LIMIT,
            )
            metadata = availability_report_metadata(filters, report)
            rows = report["rows"]

            if report["incidents_truncated"]:
                metadata["Períodos de indisponibilidade"] = (
                    f"Limitados aos {len(report['incidents'])} períodos mais recentes"
                )
            if report["non_collection_truncated"]:
                metadata["Períodos sem coleta"] = (
                    f"Limitados aos {len(report['non_collection'])} períodos mais recentes"
                )

            if fmt == "csv":
                keys = [item[0] for item in AVAILABILITY_REPORT_COLUMNS]
                payload = make_csv_report(rows, AVAILABILITY_REPORT_COLUMNS, keys)
                mimetype = "text/csv; charset=utf-8"
                extension = "csv"
            elif fmt == "xlsx":
                payload = make_availability_xlsx(
                    rows,
                    report["sectors"],
                    report["incidents"],
                    report["non_collection"],
                    report["summary"],
                    metadata,
                )
                mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                extension = "xlsx"
            elif fmt == "pdf":
                payload = make_pdf_report(
                    "Relatório de Disponibilidade e Estabilidade",
                    rows,
                    AVAILABILITY_REPORT_COLUMNS,
                    AVAILABILITY_PDF_KEYS,
                    metadata,
                )
                mimetype = "application/pdf"
                extension = "pdf"
            else:
                flash("Formato de exportação inválido.", "error")
                return redirect(
                    url_for(
                        "relatorio_disponibilidade",
                        **request.args.to_dict(flat=True),
                    )
                )

            log_event(
                conn,
                None,
                "Sistema",
                "exportacao",
                (
                    f"Relatório de disponibilidade exportado em {fmt}; "
                    f"{len(rows)} computador(es), {len(report['sectors'])} setor(es)."
                ),
            )
            conn.commit()

        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        return download_response(
            payload,
            f"disponibilidade_estabilidade_{stamp}.{extension}",
            mimetype,
        )

    @app.route("/relatorios/disponibilidade/limpar", methods=["POST"])
    @admin_required
    def relatorio_disponibilidade_limpar():
        mode = str(request.form.get("modo") or "").strip().lower()
        confirmation = str(request.form.get("confirmacao") or "").strip().upper()
        expected_confirmation = {
            "anteriores": "EXCLUIR ANTERIORES",
            "periodo": "EXCLUIR PERIODO",
            "todos": "EXCLUIR TODOS",
        }.get(mode)
        return_to = safe_return_to(
            request.form.get("return_to"),
            "relatorio_disponibilidade",
        )

        if not expected_confirmation or confirmation != expected_confirmation:
            flash("Confirmação inválida para limpar o histórico de disponibilidade.", "error")
            return redirect(return_to)

        filters = normalize_availability_filters(request.form)
        with get_db() as conn:
            deleted, scope = delete_ping_samples(
                conn,
                filters=filters,
                source="disponibilidade",
                mode=mode,
            )
            log_event(
                conn,
                None,
                "Sistema",
                "limpeza_ping",
                f"Administrador removeu {deleted} amostra(s) de ping. Escopo: {scope}.",
            )
            conn.commit()

        flash(
            f"{deleted} amostra(s) de ping excluída(s). A coleta contínua permanece ativa.",
            "success",
        )
        return redirect(return_to)

