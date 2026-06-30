import csv
import io
import json
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Optional

from openpyxl import load_workbook
from werkzeug.security import generate_password_hash

from app_core.config import IMPORT_DIR
from app_core.database import get_db
from app_core.events import log_event
from app_core.services.computer_data import (
    TECHNICAL_INVENTORY_FIELDS,
    clean_text,
    is_valid_ipv4,
    normalize_host,
    normalize_inventory_value,
    validate_inventory_payload,
)
from app_core.utils import now_str


# -----------------------------
# Importação do Inventário TI
# -----------------------------
INVENTORY_COLUMNS = {
    "usuario_logado": "Usuario_Logado",
    "usuario_nome_completo": "Usuario_Nome_Completo",
    "host": "Computador",
    "fabricante": "Fabricante",
    "modelo": "Modelo",
    "numero_serie": "Numero_Serie",
    "sistema_operacional": "SO",
    "tipo_dispositivo": "Tipo_Dispositivo",
    "versao_so": "Versao_SO",
    "data_instalacao_so": "Data_Instalacao_SO",
    "ultimo_boot": "Ultimo_Boot",
    "tempo_inicializacao": "Tempo_Inicializacao",
    "tempo_total_ligado": "Tempo_Total_Ligado",
    "processador": "Processador",
    "placa_video": "Placa_Video",
    "qtd_monitores": "Qtd_Monitores",
    "monitores": "Monitores",
    "total_gb_ram": "Total_GB_RAM",
    "tipo_armazenamento": "Tipo_Armazenamento",
    "disco_c_total_gb": "DiscoC_Total_GB",
    "disco_c_livre_gb": "DiscoC_Livre_GB",
    "ip": "IP_Principal",
    "mac": "MAC",
    "velocidade_rede": "Velocidade_Rede",
    "placa_rede": "Placa_Rede",
}

ADMINISTRATIVE_INVENTORY_COLUMNS = {
    "nome_exibicao": ("Nome_Exibicao", "Nome"),
    "responsavel_proposto": ("Responsavel", "Responsável"),
    "categoria": ("Categoria",),
    "setor": ("Setor",),
    "celula": ("Celula_Local", "Célula_Local", "Celula", "Célula"),
    "criticidade": ("Criticidade",),
    "ativo_proposto": ("Ativo",),
    "observacao": ("Observacao", "Observação"),
}

TECHNICAL_COMPUTER_FIELDS = list(TECHNICAL_INVENTORY_FIELDS)
PLAN_PREFIX = "inventario_"
RESULT_PREFIX = "resultado_inventario_"
IMPORT_FILE_TTL_SECONDS = 24 * 60 * 60
SKIPPED_ACTIONS = {"ignorado", "duplicado", "conflito"}


def clean_inventory_value(value) -> str:
    return clean_text(value)


def normalize_inventory_host(value: str) -> str:
    return normalize_host(value)


def inventory_username(usuario_logado: str, usuario_nome: str) -> str:
    base = clean_inventory_value(usuario_logado) or clean_inventory_value(usuario_nome)
    base = base.strip().lower()
    base = re.sub(r"[^a-z0-9._-]+", ".", base)
    base = base.strip("._-")
    return base[:70]


def inventory_row_from_dict(row: dict) -> dict:
    item = {
        key: normalize_inventory_value(key, row.get(source_column))
        for key, source_column in INVENTORY_COLUMNS.items()
    }
    for key, aliases in ADMINISTRATIVE_INVENTORY_COLUMNS.items():
        value = ""
        for source_column in aliases:
            if source_column in row and clean_inventory_value(row.get(source_column)):
                value = row.get(source_column)
                break
        item[key] = normalize_inventory_value(key, value)
    return item


def _cleanup_old_import_files() -> None:
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - IMPORT_FILE_TTL_SECONDS
    for prefix in (PLAN_PREFIX, RESULT_PREFIX):
        for path in IMPORT_DIR.glob(f"{prefix}*.json"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)
            except OSError:
                continue


def read_inventory_xlsx(path: Path) -> list[dict]:
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        if "Inventario" not in wb.sheetnames:
            raise ValueError("A planilha precisa conter a aba 'Inventario'.")

        ws = wb["Inventario"]
        first_row = next(ws.iter_rows(min_row=1, max_row=1), None)
        if not first_row:
            raise ValueError("A aba 'Inventario' está vazia.")

        headers = [clean_inventory_value(cell.value) for cell in first_row]
        non_empty_headers = [header for header in headers if header]
        duplicated_headers = sorted({header for header in non_empty_headers if non_empty_headers.count(header) > 1})
        if duplicated_headers:
            raise ValueError(f"Colunas duplicadas na planilha: {', '.join(duplicated_headers)}")

        if "Computador" not in headers and "IP_Principal" not in headers:
            raise ValueError("A planilha precisa conter a coluna 'Computador' ou 'IP_Principal'.")

        rows: list[dict] = []
        for excel_row_number, excel_row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            raw = dict(zip(headers, excel_row))
            item = inventory_row_from_dict(raw)
            if item["host"] or item["ip"]:
                item["_excel_row"] = excel_row_number
                rows.append(item)
        return rows
    finally:
        wb.close()


def _lookup_computers(conn: sqlite3.Connection, host: str, ip: str):
    host_rows = []
    ip_rows = []
    if host:
        host_rows = conn.execute(
            "SELECT * FROM computadores WHERE UPPER(host) = UPPER(?) ORDER BY id",
            (host,),
        ).fetchall()
    if ip:
        ip_rows = conn.execute(
            "SELECT * FROM computadores WHERE ip = ? ORDER BY id",
            (ip,),
        ).fetchall()
    return host_rows, ip_rows


def find_existing_computer(conn: sqlite3.Connection, host: str, ip: str):
    host_rows, ip_rows = _lookup_computers(conn, host, ip)

    if len(host_rows) > 1:
        ids = ", ".join(str(row["id"]) for row in host_rows)
        return None, "conflito", f"Conflito no banco: o Host está duplicado nos IDs {ids}.", []
    if len(ip_rows) > 1:
        ids = ", ".join(str(row["id"]) for row in ip_rows)
        return None, "conflito", f"Conflito no banco: o IP está duplicado nos IDs {ids}.", []

    host_row = host_rows[0] if host_rows else None
    ip_row = ip_rows[0] if ip_rows else None
    if host_row and ip_row and int(host_row["id"]) != int(ip_row["id"]):
        reason = (
            f"Conflito: o Host já pertence a '{host_row['nome']}' (ID {host_row['id']}) "
            f"e o IP já pertence a '{ip_row['nome']}' (ID {ip_row['id']})."
        )
        return None, "conflito", reason, []

    warnings: list[str] = []
    existing = host_row or ip_row
    if not existing:
        return None, "novo", None, warnings

    match_by = "host" if host_row else "ip"
    if match_by == "ip" and host and existing["host"] and normalize_host(existing["host"]) != normalize_host(host):
        warnings.append(
            f"O IP corresponde ao computador '{existing['nome']}', mas o Host da planilha é diferente; o Host cadastrado será preservado."
        )
    return existing, match_by, None, warnings


def _spreadsheet_duplicate_reason(item: dict, seen_hosts: dict, seen_ips: dict):
    host = item.get("host", "")
    ip = item.get("ip", "")
    host_key = normalize_host(host).casefold() if host else ""
    ip_key = ip.strip() if ip else ""
    conflicts: list[str] = []
    duplicate_only = True

    if host_key and host_key in seen_hosts:
        first = seen_hosts[host_key]
        if ip_key and first["ip"] and ip_key != first["ip"]:
            conflicts.append(
                f"Host repetido com IP diferente da linha {first['excel_row']} ({first['ip']} → {ip_key})."
            )
            duplicate_only = False
        else:
            conflicts.append(f"Host repetido da linha {first['excel_row']}.")

    if ip_key and ip_key in seen_ips:
        first = seen_ips[ip_key]
        if host_key and first["host_key"] and host_key != first["host_key"]:
            conflicts.append(
                f"IP repetido com Host diferente da linha {first['excel_row']} ({first['host']} → {host})."
            )
            duplicate_only = False
        else:
            conflicts.append(f"IP repetido da linha {first['excel_row']}.")

    if conflicts:
        return ("duplicado" if duplicate_only else "conflito"), " ".join(dict.fromkeys(conflicts))

    marker = {
        "excel_row": int(item.get("_excel_row") or 0),
        "host": host,
        "host_key": host_key,
        "ip": ip_key,
    }
    if host_key:
        seen_hosts[host_key] = marker
    if ip_key:
        seen_ips[ip_key] = marker
    return None, None


def _append_preserved_blank_warning(warnings: list[str], fields: list[str]) -> None:
    if fields:
        labels = ", ".join(dict.fromkeys(fields))
        warnings.append(f"Campos vazios na planilha serão preservados no cadastro atual: {labels}.")


def build_inventory_plan(rows: list[dict], options: dict) -> dict:
    plan_rows: list[dict] = []
    summary = {
        "total_linhas": len(rows),
        "novos": 0,
        "atualizar": 0,
        "sem_alteracao": 0,
        "ignorados": 0,
        "duplicados": 0,
        "conflitos": 0,
        "linhas_com_avisos": 0,
        "usuarios_criar": 0,
        "usuarios_atualizar": 0,
        "usuarios_preservar": 0,
    }
    seen_hosts: dict = {}
    seen_ips: dict = {}

    with get_db() as conn:
        for idx, item in enumerate(rows, 1):
            host = item.get("host", "")
            ip = item.get("ip", "")
            excel_row = int(item.get("_excel_row") or idx + 1)
            warnings: list[str] = []

            validation_errors = validate_inventory_payload(item)
            if validation_errors:
                summary["ignorados"] += 1
                plan_rows.append(
                    {
                        "idx": idx,
                        "excel_row": excel_row,
                        "acao": "ignorado",
                        "motivo": "; ".join(validation_errors),
                        "host": host,
                        "ip": ip,
                        "changes": [],
                        "warnings": [],
                        "data": item,
                    }
                )
                continue

            if options.get("somente_ip_valido") and not is_valid_ipv4(ip):
                summary["ignorados"] += 1
                plan_rows.append(
                    {
                        "idx": idx,
                        "excel_row": excel_row,
                        "acao": "ignorado",
                        "motivo": "IP ausente ou inválido.",
                        "host": host,
                        "ip": ip,
                        "changes": [],
                        "warnings": [],
                        "data": item,
                    }
                )
                continue

            duplicate_action, duplicate_reason = _spreadsheet_duplicate_reason(item, seen_hosts, seen_ips)
            if duplicate_action:
                summary["ignorados"] += 1
                summary["duplicados" if duplicate_action == "duplicado" else "conflitos"] += 1
                plan_rows.append(
                    {
                        "idx": idx,
                        "excel_row": excel_row,
                        "acao": duplicate_action,
                        "motivo": duplicate_reason,
                        "host": host,
                        "ip": ip,
                        "changes": [],
                        "warnings": [],
                        "data": item,
                    }
                )
                continue

            existing, match_by, conflict_reason, lookup_warnings = find_existing_computer(conn, host, ip)
            warnings.extend(lookup_warnings)
            if conflict_reason:
                summary["ignorados"] += 1
                summary["conflitos"] += 1
                plan_rows.append(
                    {
                        "idx": idx,
                        "excel_row": excel_row,
                        "acao": "conflito",
                        "motivo": conflict_reason,
                        "host": host,
                        "ip": ip,
                        "changes": [],
                        "warnings": warnings,
                        "data": item,
                    }
                )
                continue

            changes: list[dict] = []
            if existing:
                update_fields: list[tuple[str, str, str]] = []
                preserved_blank_fields: list[str] = []
                selectable_updates = {
                    "nome": item["host"],
                    "ip": item["ip"],
                    "responsavel": item.get("usuario_nome_completo") or item.get("usuario_logado"),
                    "sistema_operacional": item.get("sistema_operacional"),
                }
                selected_rules = (
                    ("nome", "Nome", "update_nome"),
                    ("ip", "IP", "update_ip"),
                    ("responsavel", "Responsável", "update_responsavel"),
                    ("sistema_operacional", "Sistema operacional", "update_sistema"),
                )
                for field, label, option_name in selected_rules:
                    if not options.get(option_name):
                        continue
                    new_value = selectable_updates[field]
                    old_value = existing[field] or ""
                    if new_value and new_value != old_value:
                        update_fields.append((field, old_value, new_value))
                    elif not new_value and old_value:
                        preserved_blank_fields.append(label)

                if options.get("update_tecnicos"):
                    for field in ["tipo_dispositivo", *TECHNICAL_COMPUTER_FIELDS]:
                        new_value = item.get(field, "")
                        old_value = existing[field] if field in existing.keys() else ""
                        old_value = old_value or ""
                        if new_value and new_value != old_value:
                            update_fields.append((field, old_value, new_value))
                        elif not new_value and old_value:
                            preserved_blank_fields.append(field)

                _append_preserved_blank_warning(warnings, preserved_blank_fields)
                changes.extend({"field": field, "old": old, "new": new} for field, old, new in update_fields)
                action = "atualizar" if changes else "sem_alteracao"
                summary["atualizar" if changes else "sem_alteracao"] += 1
                pc_id = existing["id"]
                pc_nome = existing["nome"]
            else:
                if not options.get("create_new"):
                    summary["ignorados"] += 1
                    plan_rows.append(
                        {
                            "idx": idx,
                            "excel_row": excel_row,
                            "acao": "ignorado",
                            "motivo": "Computador novo e criação desativada.",
                            "host": host,
                            "ip": ip,
                            "changes": [],
                            "warnings": warnings,
                            "data": item,
                        }
                    )
                    continue
                action = "novo"
                summary["novos"] += 1
                pc_id = None
                pc_nome = host or ip
                changes = [
                    {"field": "nome", "old": "", "new": host or ip},
                    {"field": "host", "old": "", "new": host},
                    {"field": "ip", "old": "", "new": ip},
                    {"field": "setor", "old": "", "new": options.get("default_setor") or "Inventário"},
                    {"field": "celula", "old": "", "new": options.get("default_celula") or ""},
                ]

            username = inventory_username(item.get("usuario_logado"), item.get("usuario_nome_completo"))
            user_action = ""
            if options.get("import_users") and username:
                user = conn.execute("SELECT * FROM usuarios WHERE username = ?", (username,)).fetchone()
                if not user:
                    summary["usuarios_criar"] += 1
                    user_action = "criar"
                elif (user["tipo_usuario"] if "tipo_usuario" in user.keys() else "sistema") == "computador":
                    summary["usuarios_atualizar"] += 1
                    user_action = "atualizar"
                else:
                    summary["usuarios_preservar"] += 1
                    user_action = "preservar_usuario_sistema"
                    warnings.append("Usuário do sistema existente será preservado; somente o vínculo com o computador será atualizado.")

            if warnings:
                summary["linhas_com_avisos"] += 1

            plan_rows.append(
                {
                    "idx": idx,
                    "excel_row": excel_row,
                    "acao": action,
                    "match_by": match_by,
                    "pc_id": pc_id,
                    "pc_nome": pc_nome,
                    "host": host,
                    "ip": ip,
                    "changes": changes,
                    "warnings": warnings,
                    "data": item,
                    "usuario_username": username,
                    "usuario_acao": user_action,
                }
            )

    return {
        "created_at": now_str(),
        "options": options,
        "summary": summary,
        "rows": plan_rows,
    }


def save_import_plan(plan: dict) -> str:
    _cleanup_old_import_files()
    token = secrets.token_urlsafe(16)
    path = IMPORT_DIR / f"{PLAN_PREFIX}{token}.json"
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return token


def load_import_plan(token: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,80}", token or ""):
        raise ValueError("Token inválido.")
    path = IMPORT_DIR / f"{PLAN_PREFIX}{token}.json"
    if not path.exists():
        raise ValueError("Prévia de importação não encontrada ou expirada.")
    return json.loads(path.read_text(encoding="utf-8"))


def save_import_result(plan: dict, result: dict) -> str:
    _cleanup_old_import_files()
    token = secrets.token_urlsafe(16)
    payload = {
        "created_at": now_str(),
        "source_filename": plan.get("source_filename", ""),
        "plan_summary": plan.get("summary", {}),
        "result": result,
    }
    path = IMPORT_DIR / f"{RESULT_PREFIX}{token}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return token


def load_import_result(token: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,80}", token or ""):
        raise ValueError("Token inválido.")
    path = IMPORT_DIR / f"{RESULT_PREFIX}{token}.json"
    if not path.exists():
        raise ValueError("Relatório da importação não encontrado ou expirado.")
    return json.loads(path.read_text(encoding="utf-8"))


def make_import_result_csv(report: dict) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(
        [
            "Linha Excel",
            "Host",
            "IP",
            "Ação planejada",
            "Resultado",
            "Mensagem",
            "Avisos",
        ]
    )
    for row in report.get("result", {}).get("row_results", []):
        writer.writerow(
            [
                row.get("excel_row", ""),
                row.get("host", ""),
                row.get("ip", ""),
                row.get("planned_action", ""),
                row.get("status", ""),
                row.get("message", ""),
                " | ".join(row.get("warnings", []) or []),
            ]
        )
    return ("\ufeff" + output.getvalue()).encode("utf-8")


def make_import_result_json(report: dict) -> bytes:
    return json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")


def _row_result(row: dict, status: str, message: str) -> dict:
    data = row.get("data", {})
    return {
        "excel_row": row.get("excel_row") or row.get("idx"),
        "host": row.get("host") or data.get("host", ""),
        "ip": row.get("ip") or data.get("ip", ""),
        "planned_action": row.get("acao", ""),
        "status": status,
        "message": message,
        "warnings": row.get("warnings", []) or [],
    }


def apply_inventory_plan(plan: dict) -> dict:
    result = {
        "novos": 0,
        "atualizados": 0,
        "sem_alteracao": 0,
        "ignorados": 0,
        "duplicados": 0,
        "conflitos": 0,
        "falhas": 0,
        "usuarios_criados": 0,
        "usuarios_atualizados": 0,
        "usuarios_preservados": 0,
        "vinculos_criados": 0,
        "vinculos_atualizados": 0,
        "row_results": [],
    }
    opts = plan.get("options", {})
    now = now_str()

    with get_db() as conn:
        for row in plan.get("rows", []):
            action = row.get("acao")
            data = row.get("data", {})
            pc_id = row.get("pc_id")

            if action in SKIPPED_ACTIONS:
                result["ignorados"] += 1
                if action == "duplicado":
                    result["duplicados"] += 1
                elif action == "conflito":
                    result["conflitos"] += 1
                result["row_results"].append(
                    _row_result(row, "ignorado", row.get("motivo") or "Linha ignorada na prévia.")
                )
                continue

            if action == "novo":
                existing_now, _, conflict_reason, _ = find_existing_computer(
                    conn,
                    data.get("host", ""),
                    data.get("ip", ""),
                )
                if conflict_reason or existing_now:
                    result["falhas"] += 1
                    result["row_results"].append(
                        _row_result(
                            row,
                            "não aplicado",
                            conflict_reason or "O computador passou a existir depois da prévia; gere uma nova prévia.",
                        )
                    )
                    continue

                conn.execute(
                    """
                    INSERT INTO computadores
                    (nome, host, setor, categoria, celula, modo_acesso, ip, porta_vnc, sistema_operacional, tipo_dispositivo, criticidade, responsavel, observacao,
                     fabricante, modelo, numero_serie, mac, velocidade_rede, placa_rede, usuario_logado, usuario_nome_completo,
                     versao_so, data_instalacao_so, ultimo_boot, tempo_inicializacao, tempo_total_ligado, processador, placa_video,
                     qtd_monitores, monitores, total_gb_ram, tipo_armazenamento, disco_c_total_gb, disco_c_livre_gb, ultima_importacao_inventario,
                     ativo, criado_em, atualizado_em)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        data.get("host") or data.get("ip") or "Computador importado",
                        data.get("host", ""),
                        opts.get("default_setor") or "Inventário",
                        opts.get("default_categoria") or "Produção",
                        opts.get("default_celula") or "",
                        opts.get("default_modo_acesso") or "auto",
                        data.get("ip", ""),
                        int(opts.get("default_porta") or 5900),
                        data.get("sistema_operacional", ""),
                        data.get("tipo_dispositivo") or "Não informado",
                        opts.get("default_criticidade") or "Normal",
                        (data.get("usuario_nome_completo") or data.get("usuario_logado") or "")
                        if opts.get("update_responsavel_new", True)
                        else "",
                        "Importado automaticamente do Inventário TI.",
                        data.get("fabricante", ""),
                        data.get("modelo", ""),
                        data.get("numero_serie", ""),
                        data.get("mac", ""),
                        data.get("velocidade_rede", ""),
                        data.get("placa_rede", ""),
                        data.get("usuario_logado", ""),
                        data.get("usuario_nome_completo", ""),
                        data.get("versao_so", ""),
                        data.get("data_instalacao_so", ""),
                        data.get("ultimo_boot", ""),
                        data.get("tempo_inicializacao", ""),
                        data.get("tempo_total_ligado", ""),
                        data.get("processador", ""),
                        data.get("placa_video", ""),
                        data.get("qtd_monitores", ""),
                        data.get("monitores", ""),
                        data.get("total_gb_ram", ""),
                        data.get("tipo_armazenamento", ""),
                        data.get("disco_c_total_gb", ""),
                        data.get("disco_c_livre_gb", ""),
                        now,
                        1 if opts.get("default_ativo", True) else 0,
                        now,
                        now,
                    ),
                )
                pc_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                result["novos"] += 1
                log_event(
                    conn,
                    pc_id,
                    data.get("host") or data.get("ip") or "Computador importado",
                    "importacao",
                    "Computador criado pela importação do Inventário TI.",
                )
                result["row_results"].append(_row_result(row, "criado", "Computador criado com sucesso."))

            elif action in {"atualizar", "sem_alteracao"}:
                current = conn.execute("SELECT * FROM computadores WHERE id = ?", (pc_id,)).fetchone() if pc_id else None
                if not current:
                    result["falhas"] += 1
                    result["row_results"].append(
                        _row_result(row, "não aplicado", "O computador não existe mais; gere uma nova prévia.")
                    )
                    continue

                if action == "atualizar":
                    assignments: list[str] = []
                    params: list = []
                    allowed_fields = {
                        "nome",
                        "ip",
                        "responsavel",
                        "sistema_operacional",
                        "tipo_dispositivo",
                        *TECHNICAL_COMPUTER_FIELDS,
                    }
                    for change in row.get("changes", []):
                        field = change.get("field")
                        if field in allowed_fields:
                            assignments.append(f"{field} = ?")
                            params.append(change.get("new", ""))
                    if assignments:
                        assignments.extend(["ultima_importacao_inventario = ?", "atualizado_em = ?"])
                        params.extend([now, now, pc_id])
                        conn.execute(f"UPDATE computadores SET {', '.join(assignments)} WHERE id = ?", params)
                        result["atualizados"] += 1
                        desc_changes = "; ".join(
                            f"{change['field']}: '{change.get('old', '')}' -> '{change.get('new', '')}'"
                            for change in row.get("changes", [])[:8]
                        )
                        log_event(
                            conn,
                            pc_id,
                            row.get("pc_nome") or data.get("host") or "Computador",
                            "importacao",
                            f"Computador atualizado pela importação. {desc_changes}",
                        )
                        result["row_results"].append(
                            _row_result(row, "atualizado", f"{len(assignments) - 2} campo(s) atualizado(s).")
                        )
                    else:
                        result["sem_alteracao"] += 1
                        result["row_results"].append(
                            _row_result(row, "sem alteração", "Nenhum campo do computador precisou ser atualizado.")
                        )
                else:
                    result["sem_alteracao"] += 1
                    result["row_results"].append(
                        _row_result(row, "sem alteração", "Nenhum campo do computador precisou ser atualizado.")
                    )
            else:
                result["falhas"] += 1
                result["row_results"].append(_row_result(row, "não aplicado", "Ação de importação desconhecida."))
                continue

            if opts.get("import_users"):
                username = row.get("usuario_username")
                if username:
                    nome = data.get("usuario_nome_completo") or username
                    existing_user = conn.execute("SELECT * FROM usuarios WHERE username = ?", (username,)).fetchone()
                    usuario_id = None
                    if not existing_user:
                        conn.execute(
                            """
                            INSERT INTO usuarios
                            (username, password_hash, nome, perfil, ativo, criado_em, atualizado_em, tipo_usuario, origem, computador_host)
                            VALUES (?, ?, ?, 'usuario_computador', 1, ?, ?, 'computador', 'Inventário TI', ?)
                            """,
                            (
                                username,
                                generate_password_hash(secrets.token_urlsafe(32)),
                                nome,
                                now,
                                now,
                                data.get("host", ""),
                            ),
                        )
                        usuario_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                        result["usuarios_criados"] += 1
                    else:
                        usuario_id = existing_user["id"]
                        if (existing_user["tipo_usuario"] if "tipo_usuario" in existing_user.keys() else "sistema") == "computador":
                            conn.execute(
                                """
                                UPDATE usuarios
                                SET nome = ?, atualizado_em = ?, origem = 'Inventário TI', computador_host = ?
                                WHERE id = ?
                                """,
                                (nome, now, data.get("host", ""), usuario_id),
                            )
                            result["usuarios_atualizados"] += 1
                        else:
                            result["usuarios_preservados"] += 1

                    if usuario_id and pc_id:
                        link_host = (
                            data.get("host")
                            or (current["host"] if action in {"atualizar", "sem_alteracao"} and current else "")
                            or data.get("ip")
                            or row.get("pc_nome")
                            or "Computador"
                        )
                        link_status = upsert_usuario_computador_link(
                            conn,
                            usuario_id,
                            pc_id,
                            link_host,
                            row.get("pc_nome") or data.get("host") or data.get("ip") or "Computador",
                        )
                        if link_status == "criado":
                            result["vinculos_criados"] += 1
                        elif link_status == "atualizado":
                            result["vinculos_atualizados"] += 1

        log_event(
            conn,
            None,
            "Sistema",
            "importacao",
            (
                "Importação do Inventário TI confirmada. "
                f"Novos: {result['novos']}; Atualizados: {result['atualizados']}; "
                f"Ignorados: {result['ignorados']}; Falhas: {result['falhas']}; "
                f"Usuários criados: {result['usuarios_criados']}; "
                f"Vínculos criados: {result['vinculos_criados']}."
            ),
        )
        conn.commit()
    return result


def upsert_usuario_computador_link(
    conn: sqlite3.Connection,
    usuario_id: int,
    computador_id: Optional[int],
    computador_host: str,
    computador_nome: str,
) -> str:
    host = (computador_host or "").strip()
    if not usuario_id or not host:
        return "ignorado"

    existente = conn.execute(
        "SELECT id FROM usuario_computadores WHERE usuario_id = ? AND UPPER(computador_host) = UPPER(?)",
        (usuario_id, host),
    ).fetchone()

    if existente:
        conn.execute(
            """
            UPDATE usuario_computadores
            SET computador_id = ?, computador_nome = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (computador_id, computador_nome or host, now_str(), existente["id"]),
        )
        return "atualizado"

    conn.execute(
        """
        INSERT INTO usuario_computadores
        (usuario_id, computador_id, computador_host, computador_nome, criado_em, atualizado_em)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (usuario_id, computador_id, host, computador_nome or host, now_str(), now_str()),
    )
    return "criado"