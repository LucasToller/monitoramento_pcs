from __future__ import annotations

from datetime import datetime

from flask import flash, redirect, render_template, request, url_for

from app_core.auth import admin_required
from app_core.database import get_db
from app_core.events import log_event
from app_core.operational_settings import get_operational_values
from app_core.ping_cleanup import delete_ping_samples
from app_core.ping_reports import (
    build_ping_report,
    normalize_ping_report_filters,
    ping_report_export_samples,
    ping_report_metadata,
    ping_report_options,
)
from app_core.services.reports import (
    PING_PDF_KEYS,
    PING_REPORT_COLUMNS,
    make_csv_report,
    make_pdf_report,
    make_ping_xlsx,
)
from app_core.utils import download_response, safe_return_to


def register_routes(app) -> None:
    @app.route("/relatorios/ping")
    @admin_required
    def relatorio_ping():
        filters = normalize_ping_report_filters(request.args)
        with get_db() as conn:
            options = ping_report_options(conn)
            report = build_ping_report(conn, filters)
            retention_days = int(
                get_operational_values(conn, ["PING_HISTORY_RETENTION_DAYS"])[
                    "PING_HISTORY_RETENTION_DAYS"
                ]
            )

        return render_template(
            "relatorio_ping.html",
            filtros=filters,
            report=report,
            categorias=options["categorias"],
            setores=options["setores"],
            computadores=options["computadores"],
            retention_days=retention_days,
            return_to=request.full_path.rstrip("?"),
        )

    @app.route("/relatorios/ping/exportar/<fmt>")
    @admin_required
    def relatorio_ping_exportar(fmt: str):
        fmt = str(fmt or "").strip().lower()
        filters = normalize_ping_report_filters(request.args)

        with get_db() as conn:
            report = build_ping_report(conn, filters)
            metadata = ping_report_metadata(filters, report)
            rows = report["rows"]

            if fmt == "csv":
                keys = [item[0] for item in PING_REPORT_COLUMNS]
                payload = make_csv_report(rows, PING_REPORT_COLUMNS, keys)
                mimetype = "text/csv; charset=utf-8"
                extension = "csv"
                sample_note = ""
            elif fmt == "xlsx":
                samples, samples_truncated = ping_report_export_samples(conn, filters)
                if samples_truncated:
                    metadata["Amostras exportadas"] = (
                        f"Limitadas às primeiras {len(samples)} amostras do período para preservar o servidor"
                    )
                payload = make_ping_xlsx(
                    rows,
                    report["incidents"],
                    samples,
                    report["summary"],
                    metadata,
                )
                mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                extension = "xlsx"
                sample_note = f"; {len(samples)} amostra(s) detalhada(s)"
            elif fmt == "pdf":
                payload = make_pdf_report(
                    "Relatório de Qualidade do Ping",
                    rows,
                    PING_REPORT_COLUMNS,
                    PING_PDF_KEYS,
                    metadata,
                )
                mimetype = "application/pdf"
                extension = "pdf"
                sample_note = ""
            else:
                flash("Formato de exportação inválido.", "error")
                return redirect(url_for("relatorio_ping", **request.args.to_dict(flat=True)))

            log_event(
                conn,
                None,
                "Sistema",
                "exportacao",
                (
                    f"Relatório de qualidade do ping exportado em {fmt}; "
                    f"{len(rows)} computador(es){sample_note}."
                ),
            )
            conn.commit()

        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        return download_response(
            payload,
            f"qualidade_ping_{stamp}.{extension}",
            mimetype,
        )

    @app.route("/relatorios/ping/limpar", methods=["POST"])
    @admin_required
    def relatorio_ping_limpar():
        mode = str(request.form.get("modo") or "").strip().lower()
        confirmation = str(request.form.get("confirmacao") or "").strip().upper()
        expected_confirmation = {
            "anteriores": "EXCLUIR ANTERIORES",
            "periodo": "EXCLUIR PERIODO",
            "todos": "EXCLUIR TODOS",
        }.get(mode)
        return_to = safe_return_to(request.form.get("return_to"), "relatorio_ping")

        if not expected_confirmation or confirmation != expected_confirmation:
            flash("Confirmação inválida para limpar o histórico de ping.", "error")
            return redirect(return_to)

        filters = normalize_ping_report_filters(request.form)
        with get_db() as conn:
            deleted, scope = delete_ping_samples(
                conn,
                filters=filters,
                source="ping",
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

