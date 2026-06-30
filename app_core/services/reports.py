"""Geração centralizada de relatórios CSV, XLSX e PDF.

As planilhas usam intervalos normais com AutoFiltro, sem objetos de Tabela do
Excel. Isso evita reparos de conteúdo em versões diferentes do Microsoft Excel.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import datetime
from typing import Iterable, Mapping, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle


# key, título, largura aproximada, grupo
COMPUTER_EXPORT_COLUMNS: list[tuple[str, str, int, str]] = [
    ("name", "Nome", 26, "basic"),
    ("host", "Host/Nome do PC", 20, "basic"),
    ("ip", "IP", 16, "basic"),
    ("access_mode", "Método de acesso", 18, "basic"),
    ("target", "Destino usado", 19, "basic"),
    ("category", "Categoria", 18, "basic"),
    ("sector", "Setor", 18, "basic"),
    ("location", "Célula/Local", 24, "basic"),
    ("os", "Sistema operacional", 20, "basic"),
    ("device_type", "Tipo de dispositivo", 20, "basic"),
    ("criticality", "Criticidade", 14, "basic"),
    ("vnc_port", "Porta UltraVNC", 14, "basic"),
    ("responsible", "Responsável", 24, "basic"),
    ("responsibles", "Responsáveis vinculados", 34, "relations"),
    ("responsible_count", "Quantidade de responsáveis", 16, "relations"),
    ("status", "Status", 23, "basic"),
    ("last_check", "Último check", 20, "basic"),
    ("last_online", "Último online", 20, "basic"),
    ("active", "Ativo", 10, "basic"),
    ("logged_user", "Usuário logado", 20, "inventory"),
    ("user_name", "Nome do usuário", 25, "inventory"),
    ("manufacturer", "Fabricante", 20, "inventory"),
    ("model", "Modelo", 22, "inventory"),
    ("serial", "Número de série", 20, "inventory"),
    ("mac", "MAC", 20, "inventory"),
    ("network_speed", "Velocidade de rede", 18, "inventory"),
    ("network_card", "Placa de rede", 30, "inventory"),
    ("os_version", "Versão do SO", 24, "inventory"),
    ("os_install_date", "Instalação do SO", 20, "inventory"),
    ("last_boot", "Último boot", 20, "inventory"),
    ("startup_time", "Tempo de inicialização", 18, "inventory"),
    ("uptime", "Tempo total ligado", 18, "inventory"),
    ("processor", "Processador", 32, "inventory"),
    ("gpu", "Placa de vídeo", 30, "inventory"),
    ("monitor_count", "Quantidade de monitores", 16, "inventory"),
    ("monitors", "Monitores", 32, "inventory"),
    ("ram", "RAM total (GB)", 15, "inventory"),
    ("storage_type", "Tipo de armazenamento", 20, "inventory"),
    ("disk_total", "Disco C total (GB)", 17, "inventory"),
    ("disk_free", "Disco C livre (GB)", 17, "inventory"),
    ("last_inventory", "Última importação do Inventário", 23, "inventory"),
    ("notes", "Observação", 38, "inventory"),
    ("created_at", "Criado em", 20, "audit"),
    ("updated_at", "Atualizado em", 20, "audit"),
]

COMPUTER_DEFAULT_KEYS = [
    "name", "host", "ip", "access_mode", "target", "category", "sector",
    "location", "os", "device_type", "criticality", "vnc_port",
    "responsible", "status", "last_check", "last_online", "active",
]
COMPUTER_PDF_COMPACT_KEYS = [
    "name", "host", "ip", "category", "sector", "location",
    "device_type", "criticality", "status", "last_check",
]
COMPUTER_INVENTORY_KEYS = [
    key for key, _label, _width, group in COMPUTER_EXPORT_COLUMNS
    if group in {"basic", "inventory"}
]

USER_COLUMNS: list[tuple[str, str, int]] = [
    ("username", "Usuário", 20),
    ("name", "Nome", 28),
    ("type", "Tipo", 21),
    ("profile", "Perfil", 17),
    ("active", "Ativo", 10),
    ("origin", "Origem", 18),
    ("computers", "Computadores vinculados", 36),
    ("computer_count", "Quantidade de computadores", 15),
    ("created_at", "Criado em", 20),
    ("updated_at", "Atualizado em", 20),
    ("last_login", "Último login", 20),
]

EVENT_COLUMNS: list[tuple[str, str, int]] = [
    ("created_at", "Data/Hora", 20),
    ("computer", "Computador", 28),
    ("category", "Categoria", 18),
    ("sector", "Setor", 18),
    ("location", "Célula/Local", 24),
    ("current_status", "Status atual", 24),
    ("user", "Usuário", 18),
    ("type", "Tipo", 18),
    ("previous_status", "Status anterior", 17),
    ("new_status", "Status novo", 17),
    ("description", "Descrição", 42),
]

PING_REPORT_COLUMNS: list[tuple[str, str, int]] = [
    ("name", "Computador", 28),
    ("category", "Categoria", 18),
    ("sector", "Setor", 20),
    ("location", "Célula/Local", 24),
    ("sample_count", "Amostras", 13),
    ("sent", "Enviados", 13),
    ("received", "Recebidos", 13),
    ("lost", "Perdidos", 13),
    ("loss_percent", "Perda (%)", 13),
    ("availability_percent", "Disponibilidade (%)", 17),
    ("latency_min", "Latência mínima (ms)", 17),
    ("latency_avg", "Latência média (ms)", 17),
    ("latency_max", "Latência máxima (ms)", 17),
    ("longest_loss_streak", "Maior sequência de perdas", 20),
    ("incident_count", "Períodos de falha", 16),
    ("first_sample", "Primeira amostra", 20),
    ("last_sample", "Última amostra", 20),
]

PING_INCIDENT_COLUMNS: list[tuple[str, str, int]] = [
    ("name", "Computador", 28),
    ("category", "Categoria", 18),
    ("sector", "Setor", 20),
    ("started_at", "Início", 20),
    ("last_loss_at", "Última perda", 20),
    ("recovered_at", "Recuperação", 20),
    ("status", "Situação", 25),
    ("lost_samples", "Perdas consecutivas", 18),
    ("duration", "Duração", 18),
    ("failure_type", "Tipo de falha", 18),
    ("failure_detail", "Motivo", 38),
]

PING_SAMPLE_COLUMNS: list[tuple[str, str, int]] = [
    ("created_at", "Data/Hora", 20),
    ("name", "Computador", 28),
    ("category", "Categoria", 18),
    ("sector", "Setor", 20),
    ("address", "Destino", 22),
    ("origin_label", "Origem", 15),
    ("sent", "Enviados", 12),
    ("received", "Recebidos", 12),
    ("result", "Resultado", 14),
    ("latency_ms", "Latência (ms)", 15),
    ("failure_type", "Tipo de falha", 18),
    ("failure_detail", "Motivo", 38),
]

PING_PDF_KEYS = [
    "name",
    "category",
    "sector",
    "sent",
    "received",
    "lost",
    "loss_percent",
    "latency_avg",
    "longest_loss_streak",
    "incident_count",
    "last_sample",
]

AVAILABILITY_REPORT_COLUMNS: list[tuple[str, str, int]] = [
    ("name", "Computador", 28),
    ("category", "Categoria", 18),
    ("sector", "Setor", 20),
    ("criticality", "Criticidade", 14),
    ("current_state", "Situação atual", 22),
    ("availability_percent", "Disponibilidade (%)", 18),
    ("coverage_percent", "Cobertura dos dados (%)", 18),
    ("online_duration", "Tempo online", 18),
    ("offline_duration", "Tempo offline", 18),
    ("drop_count", "Quedas observadas", 16),
    ("average_drop_duration", "Duração média", 18),
    ("longest_drop_duration", "Maior indisponibilidade", 20),
    ("no_collection_duration", "Sem coleta", 18),
    ("ping_disabled_duration", "Ping desativado", 18),
    ("loss_percent", "Perda de pacotes (%)", 18),
    ("latency_avg", "Latência média (ms)", 18),
    ("last_sample", "Última amostra", 20),
]

AVAILABILITY_SECTOR_COLUMNS: list[tuple[str, str, int]] = [
    ("sector", "Setor", 24),
    ("computer_count", "Computadores", 14),
    ("computers_with_data", "Com dados", 14),
    ("computers_without_data", "Sem dados", 14),
    ("availability_percent", "Disponibilidade (%)", 18),
    ("online_duration", "Tempo online", 18),
    ("offline_duration", "Tempo offline acumulado", 22),
    ("no_collection_duration", "Sem coleta acumulada", 22),
    ("drop_count", "Quedas observadas", 16),
    ("unstable_computers", "Computadores mais instáveis", 42),
]

AVAILABILITY_INCIDENT_COLUMNS: list[tuple[str, str, int]] = [
    ("name", "Computador", 28),
    ("category", "Categoria", 18),
    ("sector", "Setor", 20),
    ("criticality", "Criticidade", 14),
    ("started_at", "Início", 20),
    ("ended_at", "Fim estimado", 20),
    ("recovered_at", "Recuperação", 20),
    ("duration", "Duração", 18),
    ("status", "Situação", 30),
    ("failure_type", "Tipo de falha", 18),
    ("failure_detail", "Motivo", 42),
]

AVAILABILITY_GAP_COLUMNS: list[tuple[str, str, int]] = [
    ("name", "Computador", 28),
    ("category", "Categoria", 18),
    ("sector", "Setor", 20),
    ("criticality", "Criticidade", 14),
    ("type", "Tipo", 24),
    ("started_at", "Início", 20),
    ("ended_at", "Fim", 20),
    ("duration", "Duração", 18),
    ("status", "Tratamento", 26),
    ("reason", "Explicação", 46),
]

AVAILABILITY_PDF_KEYS = [
    "name",
    "sector",
    "criticality",
    "availability_percent",
    "online_duration",
    "offline_duration",
    "drop_count",
    "longest_drop_duration",
    "no_collection_duration",
    "last_sample",
]

STATUS_COLORS = {
    "Online / VNC OK": "16A34A",
    "Online / VNC indisponível": "CA8A04",
    "Offline": "DC2626",
    "Sem check ainda": "64748B",
    "Desativado": "64748B",
}


def now_label() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def access_mode_label(value: str) -> str:
    return {"auto": "Automático", "host": "Host/Nome do PC", "ip": "IP"}.get(
        (value or "auto").strip().lower(), "Automático"
    )


def target_address(pc) -> str:
    host = (pc["host"] or "").strip()
    ip = (pc["ip"] or "").strip()
    mode = (pc["modo_acesso"] or "auto").strip().lower()
    if mode == "ip":
        return ip
    if mode == "host":
        return host
    return host or ip


def _get(row, key, default=""):
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        value = default
    return default if value is None else value


def build_computer_report_rows(rows: Iterable, status_info, responsible_map: Mapping[int, Sequence[str]] | None = None) -> list[dict]:
    responsible_map = responsible_map or {}
    output: list[dict] = []
    for pc in rows:
        info = status_info(_get(pc, "status"), _get(pc, "vnc_status"), _get(pc, "ativo", 1), _get(pc, "ping_ativo", 1))
        names = [str(item).strip() for item in responsible_map.get(int(_get(pc, "id", 0)), []) if str(item).strip()]
        output.append({
            "id": _get(pc, "id", 0),
            "name": _get(pc, "nome"),
            "host": _get(pc, "host"),
            "ip": _get(pc, "ip"),
            "access_mode": access_mode_label(_get(pc, "modo_acesso", "auto")),
            "target": target_address(pc),
            "category": _get(pc, "categoria", "Produção") or "Produção",
            "sector": _get(pc, "setor"),
            "location": _get(pc, "celula"),
            "os": _get(pc, "sistema_operacional"),
            "device_type": _get(pc, "tipo_dispositivo", "Não informado") or "Não informado",
            "criticality": _get(pc, "criticidade", "Normal") or "Normal",
            "vnc_port": _get(pc, "porta_vnc"),
            "responsible": _get(pc, "responsavel"),
            "responsibles": "; ".join(names),
            "responsible_count": len(names),
            "status": info["label"],
            "last_check": _get(pc, "ultimo_check"),
            "last_online": _get(pc, "ultimo_online"),
            "active": "Sim" if _get(pc, "ativo", 1) else "Não",
            "logged_user": _get(pc, "usuario_logado"),
            "user_name": _get(pc, "usuario_nome_completo"),
            "manufacturer": _get(pc, "fabricante"),
            "model": _get(pc, "modelo"),
            "serial": _get(pc, "numero_serie"),
            "mac": _get(pc, "mac"),
            "network_speed": _get(pc, "velocidade_rede"),
            "network_card": _get(pc, "placa_rede"),
            "os_version": _get(pc, "versao_so"),
            "os_install_date": _get(pc, "data_instalacao_so"),
            "last_boot": _get(pc, "ultimo_boot"),
            "startup_time": _get(pc, "tempo_inicializacao"),
            "uptime": _get(pc, "tempo_total_ligado"),
            "processor": _get(pc, "processador"),
            "gpu": _get(pc, "placa_video"),
            "monitor_count": _get(pc, "qtd_monitores"),
            "monitors": _get(pc, "monitores"),
            "ram": _get(pc, "total_gb_ram"),
            "storage_type": _get(pc, "tipo_armazenamento"),
            "disk_total": _get(pc, "disco_c_total_gb"),
            "disk_free": _get(pc, "disco_c_livre_gb"),
            "last_inventory": _get(pc, "ultima_importacao_inventario"),
            "notes": _get(pc, "observacao"),
            "created_at": _get(pc, "criado_em"),
            "updated_at": _get(pc, "atualizado_em"),
        })
    return output


def build_user_report_rows(users: Iterable[Mapping]) -> list[dict]:
    rows = []
    for user in users:
        links = user.get("computadores_vinculados", []) if isinstance(user, dict) else []
        computer_names = []
        for link in links:
            name = link.get("nome_atual") or link.get("computador_nome") or link.get("computador_host") or ""
            if name:
                computer_names.append(str(name))
        user_type = user.get("tipo_usuario") or "sistema"
        rows.append({
            "username": user.get("username") or "",
            "name": user.get("nome") or "",
            "type": "Usuário do sistema" if user_type == "sistema" else "Utilizador de computador",
            "profile": user.get("perfil") or "",
            "active": "Sim" if user.get("ativo") else "Não",
            "origin": user.get("origem") or "",
            "computers": "; ".join(computer_names),
            "computer_count": len(computer_names),
            "created_at": user.get("criado_em") or "",
            "updated_at": user.get("atualizado_em") or "",
            "last_login": user.get("ultimo_login") or "",
        })
    return rows


def build_event_report_rows(events: Iterable, status_info) -> list[dict]:
    rows = []
    for event in events:
        active = _get(event, "pc_ativo", 1)
        if active is None:
            active = 1
        ping_active = _get(event, "pc_ping_ativo", 1)
        if ping_active is None:
            ping_active = 1
        info = status_info(_get(event, "pc_status"), _get(event, "pc_vnc_status"), active, ping_active)
        rows.append({
            "created_at": _get(event, "criado_em"),
            "computer": _get(event, "computador_nome") or "Sistema",
            "category": _get(event, "pc_categoria"),
            "sector": _get(event, "pc_setor"),
            "location": _get(event, "pc_celula"),
            "current_status": info["label"],
            "user": _get(event, "usuario_username") or "sistema",
            "type": _get(event, "tipo"),
            "previous_status": _get(event, "status_anterior"),
            "new_status": _get(event, "status_novo"),
            "description": _get(event, "descricao"),
        })
    return rows


def column_map(columns) -> dict[str, tuple]:
    return {item[0]: item for item in columns}


def normalize_selected_keys(requested: Sequence[str], columns, defaults: Sequence[str]) -> list[str]:
    valid = column_map(columns)
    selected = []
    for key in requested:
        if key in valid and key not in selected:
            selected.append(key)
    return selected or [key for key in defaults if key in valid]


def column_labels(columns, keys: Sequence[str]) -> list[str]:
    mapping = column_map(columns)
    return [mapping[key][1] for key in keys]


def _metadata_rows(metadata: Mapping[str, object] | None) -> list[tuple[str, str]]:
    rows = [("Gerado em", now_label())]
    for key, value in (metadata or {}).items():
        rows.append((str(key), "Todos" if value in (None, "") else str(value)))
    return rows


def make_csv_report(rows: list[dict], columns, selected_keys: Sequence[str]) -> bytes:
    mapping = column_map(columns)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\n")
    writer.writerow([mapping[key][1] for key in selected_keys])
    for row in rows:
        writer.writerow([row.get(key, "") for key in selected_keys])
    return buffer.getvalue().encode("utf-8-sig")


def _style_header(ws, row: int, start_col: int, end_col: int, fill: str = "0F172A") -> None:
    thin = Side(style="thin", color="CBD5E1")
    for col in range(start_col, end_col + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = PatternFill("solid", fgColor=fill)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
    ws.row_dimensions[row].height = 32


def _style_body(ws, start_row: int, end_row: int, end_col: int) -> None:
    thin = Side(style="thin", color="D7DEE8")
    for row in range(start_row, end_row + 1):
        fill = PatternFill("solid", fgColor="F8FAFC" if row % 2 == 0 else "FFFFFF")
        for col in range(1, end_col + 1):
            cell = ws.cell(row=row, column=col)
            cell.fill = fill
            cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
            cell.alignment = Alignment(vertical="top", wrap_text=True)


def _set_widths(ws, columns, selected_keys: Sequence[str]) -> None:
    mapping = column_map(columns)
    for index, key in enumerate(selected_keys, 1):
        width = int(mapping[key][2])
        ws.column_dimensions[get_column_letter(index)].width = max(9, min(width, 42))


def _write_parameters_sheet(wb: Workbook, metadata: Mapping[str, object] | None) -> None:
    ws = wb.create_sheet("Parâmetros")
    ws.append(["Parâmetro", "Valor"])
    for key, value in _metadata_rows(metadata):
        ws.append([key, value])
    _style_header(ws, 1, 1, 2)
    _style_body(ws, 2, ws.max_row, 2)
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 65
    ws.freeze_panes = "A2"


def _write_data_sheet(wb: Workbook, title: str, rows: list[dict], columns, selected_keys: Sequence[str]) -> None:
    ws = wb.create_sheet(title)
    mapping = column_map(columns)
    ws.append([mapping[key][1] for key in selected_keys])
    for row in rows:
        ws.append([row.get(key, "") for key in selected_keys])
    _style_header(ws, 1, 1, len(selected_keys))
    if rows:
        _style_body(ws, 2, len(rows) + 1, len(selected_keys))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(selected_keys))}{max(1, len(rows) + 1)}"
    _set_widths(ws, columns, selected_keys)
    ws.sheet_view.showGridLines = False


def _write_summary_sheet(wb: Workbook, title: str, kpis: Sequence[tuple[str, object]], counters: Sequence[tuple[str, Counter]] = ()) -> None:
    ws = wb.active
    ws.title = "Resumo"
    ws.merge_cells("A1:H1")
    ws["A1"] = title
    ws["A1"].font = Font(size=18, bold=True, color="0F172A")
    ws["A2"] = f"Gerado em: {now_label()}"
    ws["A2"].font = Font(color="475569")
    col = 1
    for label, value in kpis:
        ws.merge_cells(start_row=4, start_column=col, end_row=4, end_column=col + 1)
        ws.merge_cells(start_row=5, start_column=col, end_row=5, end_column=col + 1)
        ws.cell(4, col, label)
        ws.cell(4, col).fill = PatternFill("solid", fgColor="1E3A8A")
        ws.cell(4, col).font = Font(color="FFFFFF", bold=True)
        ws.cell(4, col).alignment = Alignment(horizontal="center")
        ws.cell(5, col, value)
        ws.cell(5, col).font = Font(size=17, bold=True)
        ws.cell(5, col).alignment = Alignment(horizontal="center")
        col += 2
    start_row = 8
    start_col = 1
    for title_counter, counter in counters:
        ws.cell(start_row, start_col, title_counter)
        ws.cell(start_row, start_col).font = Font(bold=True, size=12)
        ws.cell(start_row + 1, start_col, "Item")
        ws.cell(start_row + 1, start_col + 1, "Quantidade")
        _style_header(ws, start_row + 1, start_col, start_col + 1, "334155")
        row = start_row + 2
        for item, count in counter.most_common():
            ws.cell(row, start_col, item or "Não informado")
            ws.cell(row, start_col + 1, count)
            row += 1
        start_col += 3
        if start_col > 7:
            start_col = 1
            start_row += 16
    for letter in "ABCDEFGH":
        ws.column_dimensions[letter].width = 20
    ws.sheet_view.showGridLines = False


def make_computer_xlsx(rows: list[dict], selected_keys: Sequence[str], metadata=None) -> bytes:
    wb = Workbook()
    status_counter = Counter(row.get("status") or "Não informado" for row in rows)
    type_counter = Counter(row.get("device_type") or "Não informado" for row in rows)
    _write_summary_sheet(
        wb,
        "Relatório de Computadores",
        [("Total", len(rows)), ("Online / VNC OK", status_counter.get("Online / VNC OK", 0)), ("Offline", status_counter.get("Offline", 0)), ("VNC falhando", status_counter.get("Online / VNC indisponível", 0))],
        [("Por status", status_counter), ("Por tipo", type_counter)],
    )
    _write_parameters_sheet(wb, metadata)
    _write_data_sheet(wb, "Computadores", rows, COMPUTER_EXPORT_COLUMNS, selected_keys)
    _write_data_sheet(wb, "Inventário TI", rows, COMPUTER_EXPORT_COLUMNS, COMPUTER_INVENTORY_KEYS)
    relation_keys = ["name", "host", "responsibles", "responsible_count", "responsible"]
    _write_data_sheet(wb, "Responsáveis", rows, COMPUTER_EXPORT_COLUMNS, relation_keys)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def make_user_xlsx(rows: list[dict], metadata=None) -> bytes:
    wb = Workbook()
    type_counter = Counter(row.get("type") or "Não informado" for row in rows)
    profile_counter = Counter(row.get("profile") or "Não informado" for row in rows)
    _write_summary_sheet(wb, "Relatório de Usuários", [("Total", len(rows)), ("Ativos", sum(1 for r in rows if r.get("active") == "Sim")), ("Inativos", sum(1 for r in rows if r.get("active") != "Sim")), ("Vínculos", sum(int(r.get("computer_count") or 0) for r in rows))], [("Por tipo", type_counter), ("Por perfil", profile_counter)])
    _write_parameters_sheet(wb, metadata)
    _write_data_sheet(wb, "Usuários", rows, USER_COLUMNS, [item[0] for item in USER_COLUMNS])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def make_event_xlsx(rows: list[dict], metadata=None) -> bytes:
    wb = Workbook()
    type_counter = Counter(row.get("type") or "Não informado" for row in rows)
    status_counter = Counter(row.get("current_status") or "Não informado" for row in rows)
    _write_summary_sheet(wb, "Relatório de Eventos", [("Total", len(rows)), ("Mudanças de status", sum(1 for r in rows if r.get("type") == "status")), ("Eventos VNC", sum(1 for r in rows if "vnc" in str(r.get("type", "")).lower())), ("Usuários distintos", len({r.get("user") for r in rows if r.get("user")}))], [("Por tipo", type_counter), ("Por status atual", status_counter)])
    _write_parameters_sheet(wb, metadata)
    _write_data_sheet(wb, "Eventos", rows, EVENT_COLUMNS, [item[0] for item in EVENT_COLUMNS])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def make_ping_xlsx(
    rows: list[dict],
    incidents: list[dict],
    samples: list[dict],
    summary: Mapping[str, object],
    metadata=None,
) -> bytes:
    wb = Workbook()
    _write_summary_sheet(
        wb,
        "Qualidade do Ping",
        [
            ("Computadores", summary.get("computer_count", 0)),
            ("Amostras", summary.get("sample_count", 0)),
            ("Perda total", f"{float(summary.get('loss_percent', 0) or 0):.2f}%"),
            ("Latência média", (
                f"{float(summary.get('latency_avg') or 0):.2f} ms"
                if summary.get("latency_avg") is not None
                else "-"
            )),
            ("Períodos de falha", summary.get("incident_count", 0)),
            ("Maior sequência", summary.get("longest_loss_streak", 0)),
        ],
        [
            ("Computadores por setor", Counter(row.get("sector") or "Não informado" for row in rows)),
            (
                "Computadores por faixa de perda",
                Counter(
                    "Sem perda"
                    if float(row.get("loss_percent") or 0) == 0
                    else "Até 5%"
                    if float(row.get("loss_percent") or 0) <= 5
                    else "De 5% a 20%"
                    if float(row.get("loss_percent") or 0) <= 20
                    else "Acima de 20%"
                    for row in rows
                ),
            ),
        ],
    )
    _write_parameters_sheet(wb, metadata)
    _write_data_sheet(
        wb,
        "Comparação",
        rows,
        PING_REPORT_COLUMNS,
        [item[0] for item in PING_REPORT_COLUMNS],
    )
    _write_data_sheet(
        wb,
        "Períodos de falha",
        incidents,
        PING_INCIDENT_COLUMNS,
        [item[0] for item in PING_INCIDENT_COLUMNS],
    )
    _write_data_sheet(
        wb,
        "Amostras",
        samples,
        PING_SAMPLE_COLUMNS,
        [item[0] for item in PING_SAMPLE_COLUMNS],
    )
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def make_availability_xlsx(
    rows: list[dict],
    sectors: list[dict],
    incidents: list[dict],
    non_collection: list[dict],
    summary: Mapping[str, object],
    metadata=None,
) -> bytes:
    wb = Workbook()
    availability_value = summary.get("availability_percent")
    _write_summary_sheet(
        wb,
        "Disponibilidade e Estabilidade",
        [
            ("Computadores", summary.get("computer_count", 0)),
            ("Computadores com dados", summary.get("computers_with_data", 0)),
            ("Computadores sem dados", summary.get("computers_without_data", 0)),
            (
                "Disponibilidade média",
                f"{float(availability_value):.2f}%" if availability_value is not None else "Sem dados",
            ),
            ("Tempo online", summary.get("online_duration", "0s")),
            ("Tempo offline", summary.get("offline_duration", "0s")),
            ("Quedas observadas", summary.get("drop_count", 0)),
            ("Maior indisponibilidade", summary.get("longest_drop_duration", "0s")),
            ("Períodos sem coleta", summary.get("no_collection_duration", "0s")),
        ],
        [
            ("Computadores por setor", Counter(row.get("sector") or "Não informado" for row in rows)),
            ("Computadores por criticidade", Counter(row.get("criticality") or "Normal" for row in rows)),
        ],
    )
    _write_parameters_sheet(wb, metadata)
    _write_data_sheet(
        wb,
        "Computadores",
        rows,
        AVAILABILITY_REPORT_COLUMNS,
        [item[0] for item in AVAILABILITY_REPORT_COLUMNS],
    )
    _write_data_sheet(
        wb,
        "Setores",
        sectors,
        AVAILABILITY_SECTOR_COLUMNS,
        [item[0] for item in AVAILABILITY_SECTOR_COLUMNS],
    )
    _write_data_sheet(
        wb,
        "Períodos de indisponibilidade",
        incidents,
        AVAILABILITY_INCIDENT_COLUMNS,
        [item[0] for item in AVAILABILITY_INCIDENT_COLUMNS],
    )
    _write_data_sheet(
        wb,
        "Períodos sem coleta",
        non_collection,
        AVAILABILITY_GAP_COLUMNS,
        [item[0] for item in AVAILABILITY_GAP_COLUMNS],
    )
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _escape(value) -> str:
    return str("" if value is None else value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


PDF_MIN_WIDTHS = {
    "active": 30,
    "responsible_count": 44,
    "computer_count": 44,
    "monitor_count": 44,
    "vnc_port": 46,
    "ram": 46,
    "disk_total": 50,
    "disk_free": 50,
    "ip": 60,
    "mac": 72,
    "username": 64,
    "user": 56,
    "type": 52,
    "profile": 66,
    "criticality": 48,
    "category": 54,
    "sector": 54,
    "access_mode": 56,
    "target": 64,
    "host": 70,
    "name": 76,
    "computer": 78,
    "location": 66,
    "os": 66,
    "device_type": 68,
    "status": 70,
    "current_status": 72,
    "previous_status": 54,
    "new_status": 54,
    "responsible": 78,
    "origin": 60,
    "created_at": 72,
    "updated_at": 72,
    "last_login": 72,
    "last_check": 72,
    "last_online": 72,
    "os_install_date": 72,
    "last_boot": 72,
    "description": 112,
    "computers": 112,
    "responsibles": 112,
    "notes": 112,
}

PDF_MAX_WIDTHS = {
    "active": 34,
    "responsible_count": 52,
    "computer_count": 52,
    "monitor_count": 52,
    "vnc_port": 52,
    "ip": 72,
    "username": 82,
    "user": 76,
    "type": 78,
    "profile": 84,
    "criticality": 62,
    "category": 76,
    "sector": 82,
    "access_mode": 76,
    "target": 90,
    "host": 86,
    "name": 112,
    "computer": 118,
    "location": 112,
    "os": 88,
    "device_type": 90,
    "status": 94,
    "current_status": 98,
    "previous_status": 76,
    "new_status": 76,
    "responsible": 126,
    "origin": 86,
    "created_at": 78,
    "updated_at": 78,
    "last_login": 78,
    "last_check": 78,
    "last_online": 78,
    "os_install_date": 78,
    "last_boot": 78,
    "description": 190,
    "computers": 180,
    "responsibles": 180,
    "notes": 190,
}

PDF_EXPAND_WEIGHTS = {
    "description": 4.0,
    "computers": 3.5,
    "responsibles": 3.5,
    "notes": 3.5,
    "responsible": 2.3,
    "name": 2.0,
    "computer": 2.0,
    "location": 1.8,
    "processor": 2.0,
    "gpu": 2.0,
    "monitors": 2.0,
}


def _percentile_length(values: Sequence[int], percentile: float = 0.85) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * percentile)))
    return ordered[index]


def _pdf_column_widths(rows: list[dict], columns, selected_keys: Sequence[str], available: float) -> list[float]:
    """Distribui a largura usando mínimos semânticos e conteúdo real.

    Colunas curtas, como Ativo e quantidades, deixam de consumir espaço em
    excesso. Campos textuais e descrições recebem a sobra disponível. A redução
    nunca parte de uma divisão puramente proporcional, evitando cabeçalhos e
    identificadores quebrados no meio quando existe espaço em outra coluna.
    """
    mapping = column_map(columns)
    specs: list[dict[str, float]] = []

    for key in selected_keys:
        label = str(mapping[key][1])
        declared_width = float(mapping[key][2])
        samples = [str(row.get(key, "") or "") for row in rows[:500]]
        lengths = [max((len(part) for part in value.splitlines()), default=0) for value in samples]
        content_length = max(len(label), _percentile_length(lengths))

        default_min = max(34.0, min(74.0, declared_width * 2.65))
        minimum = float(PDF_MIN_WIDTHS.get(key, default_min))
        default_max = max(minimum, min(145.0, declared_width * 4.8))
        maximum = float(PDF_MAX_WIDTHS.get(key, default_max))

        # Aproximação para Helvetica 6-7 pt. O limite usa o percentil 85 para
        # impedir que um único valor excepcional comprima todas as outras colunas.
        preferred = max(minimum, min(maximum, 13.0 + content_length * 3.35))
        specs.append({
            "min": minimum,
            "preferred": preferred,
            "max": maximum,
            "expand": float(PDF_EXPAND_WEIGHTS.get(key, 1.0)),
        })

    min_total = sum(item["min"] for item in specs)
    if min_total > available:
        # Cenário extremo: muitas colunas selecionadas. Reduz de forma uniforme,
        # mas mantém uma largura mínima absoluta para o conteúdo continuar legível.
        scale = available / min_total
        widths = [max(25.0, item["min"] * scale) for item in specs]
        width_total = sum(widths)
        if width_total > available:
            correction = available / width_total
            widths = [width * correction for width in widths]
        return widths

    widths = [item["preferred"] for item in specs]
    preferred_total = sum(widths)

    if preferred_total > available:
        excess = preferred_total - available
        capacities = [max(0.0, width - item["min"]) for width, item in zip(widths, specs)]
        while excess > 0.05 and sum(capacities) > 0.05:
            capacity_total = sum(capacities)
            for index, capacity in enumerate(capacities):
                if capacity <= 0:
                    continue
                reduction = min(capacity, excess * (capacity / capacity_total))
                widths[index] -= reduction
                capacities[index] -= reduction
            excess = sum(widths) - available
    elif preferred_total < available:
        remaining = available - preferred_total
        capacities = [max(0.0, item["max"] - width) for width, item in zip(widths, specs)]
        while remaining > 0.05 and sum(capacities) > 0.05:
            weighted = [capacity * item["expand"] for capacity, item in zip(capacities, specs)]
            weighted_total = sum(weighted)
            if weighted_total <= 0:
                break
            for index, weight in enumerate(weighted):
                if weight <= 0:
                    continue
                addition = min(capacities[index], remaining * (weight / weighted_total))
                widths[index] += addition
                capacities[index] -= addition
            remaining = available - sum(widths)

    # Compensa imprecisões de ponto flutuante na última coluna.
    if widths:
        widths[-1] += available - sum(widths)
    return widths


def make_pdf_report(title_text: str, rows: list[dict], columns, selected_keys: Sequence[str], metadata=None, max_columns: int = 12) -> bytes:
    if not selected_keys:
        raise ValueError("Selecione ao menos uma coluna para o PDF.")
    if len(selected_keys) > max_columns:
        raise ValueError(f"O PDF aceita no máximo {max_columns} colunas.")

    mapping = column_map(columns)
    buffer = io.BytesIO()
    page_size = landscape(A4)
    left = right = 0.7 * cm
    doc = SimpleDocTemplate(buffer, pagesize=page_size, leftMargin=left, rightMargin=right, topMargin=0.75 * cm, bottomMargin=0.75 * cm, title=title_text)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=16, leading=19, alignment=TA_LEFT, textColor=colors.HexColor("#0F172A"), spaceAfter=4)
    meta_style = ParagraphStyle("ReportMeta", parent=styles["Normal"], fontName="Helvetica", fontSize=7.2, leading=9, textColor=colors.HexColor("#475569"))
    header_style = ParagraphStyle(
        "ReportHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=6.6,
        leading=8,
        alignment=TA_CENTER,
        textColor=colors.white,
        splitLongWords=0,
    )
    body_style = ParagraphStyle(
        "ReportBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=6.2,
        leading=7.4,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#0F172A"),
        splitLongWords=0,
    )

    story = [Paragraph(_escape(title_text), title_style)]
    meta_parts = [f"{_escape(key)}: {_escape(value)}" for key, value in _metadata_rows(metadata)]
    story.append(Paragraph(" | ".join(meta_parts), meta_style))
    story.append(Spacer(1, 0.22 * cm))

    labels = [mapping[key][1] for key in selected_keys]
    data = [[Paragraph(_escape(label), header_style) for label in labels]]
    for row in rows:
        data.append([Paragraph(_escape(row.get(key, "")), body_style) for key in selected_keys])
    if not rows:
        data.append([Paragraph("Sem registros para os filtros selecionados.", body_style)] + [Paragraph("", body_style) for _ in selected_keys[1:]])

    # Larguras adaptativas: considera o tipo da coluna, os títulos e o conteúdo
    # real, concentrando espaço em textos longos sem desperdiçar área em campos
    # booleanos, números ou datas de tamanho previsível.
    available = page_size[0] - left - right
    col_widths = _pdf_column_widths(rows, columns, selected_keys, available)

    table = LongTable(data, colWidths=col_widths, repeatRows=1, splitByRow=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, 0), 7),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 7),
        ("TOPPADDING", (0, 1), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawRightString(page_size[0] - right, 0.35 * cm, f"Página {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


# Compatibilidade com chamadas antigas.
def make_csv(data: list[dict]) -> bytes:
    return make_csv_report(data, COMPUTER_EXPORT_COLUMNS, COMPUTER_DEFAULT_KEYS)


def make_xlsx(data: list[dict], generated_at: str | None = None) -> bytes:
    return make_computer_xlsx(data, COMPUTER_DEFAULT_KEYS, {"Gerado em": generated_at or now_label()})


def make_pdf(data: list[dict], generated_at: str | None = None) -> bytes:
    return make_pdf_report("Relatório de Computadores", data, COMPUTER_EXPORT_COLUMNS, COMPUTER_PDF_COMPACT_KEYS, {"Gerado em": generated_at or now_label()})