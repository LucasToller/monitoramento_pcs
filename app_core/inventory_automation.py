from __future__ import annotations

import json
import logging
import os
import queue
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app_core.config import (
    INVENTORY_TI_AUTOMATION_TIMEOUT_SECONDS,
    INVENTORY_TI_PROJECT_DIR,
    INVENTORY_TI_PYTHON_EXECUTABLE,
    INVENTORY_TI_SCHEDULER_INTERVAL_SECONDS,
)
from app_core.database import get_db
from app_core.events import log_event
from app_core.inventory_governance import sync_administrative_proposals
from app_core.inventory_health import evaluate_inventory_health
from app_core.services.inventory_import import apply_inventory_plan, build_inventory_plan, read_inventory_xlsx
from app_core.utils import now_str


LOGGER = logging.getLogger("monitoramento.inventario")
RESULT_MARKER = "INVENTARIO_AUTOMATICO_RESULTADO="
PROGRESS_MARKER = "INVENTARIO_PROGRESSO="
ACTIVE_STATUSES = ("aguardando", "em_execucao", "cancelamento_solicitado")
FINAL_STATUSES = ("concluida", "parcial", "falha", "cancelada", "interrompida")
WEEKDAY_LABELS = (
    (0, "Segunda-feira"),
    (1, "Terça-feira"),
    (2, "Quarta-feira"),
    (3, "Quinta-feira"),
    (4, "Sexta-feira"),
    (5, "Sábado"),
    (6, "Domingo"),
)

_RUN_LOCK = threading.Lock()
_SCHEDULER_LOCK = threading.Lock()
_SCHEDULER_STARTED = False
_ACTIVE_PROCESSES: dict[int, subprocess.Popen] = {}


def _default_schedule_rows(data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    source = data or {}
    first = str(source.get("horario_1") or "07:00").strip() or "07:00"
    second = str(source.get("horario_2") or "13:00").strip() or "13:00"
    third = "17:30"
    if third in {first, second}:
        third = "22:00"
    return [
        {"hora": first, "ativo": True},
        {"hora": second, "ativo": True},
        {"hora": third, "ativo": False},
    ]


def _normalize_schedule_rows(raw_value: Any, fallback: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    rows: Any = raw_value
    if isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            rows = []
        else:
            try:
                rows = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError("A lista de horários é inválida.") from exc

    if not isinstance(rows, list) or not rows:
        rows = _default_schedule_rows(fallback)

    normalized: list[dict[str, Any]] = []
    active_times: set[str] = set()
    for index, item in enumerate(rows, start=1):
        if not isinstance(item, dict):
            continue
        value = str(item.get("hora") or "").strip()
        enabled = _bool(item.get("ativo"))
        if not value:
            if enabled:
                raise ValueError(f"Informe o horário da linha {index}.")
            continue
        try:
            parsed = datetime.strptime(value, "%H:%M")
        except ValueError as exc:
            raise ValueError(f"Horário inválido na linha {index}.") from exc
        formatted = parsed.strftime("%H:%M")
        if enabled and formatted in active_times:
            raise ValueError("Os horários ativos precisam ser diferentes.")
        if enabled:
            active_times.add(formatted)
        normalized.append({"hora": formatted, "ativo": enabled})

    if not normalized:
        normalized = _default_schedule_rows(fallback)
    return normalized


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "sim", "yes", "on"}


def _safe_text(value: Any, limit: int = 60000) -> str:
    text = str(value or "").replace("\x00", "").strip()
    if len(text) <= limit:
        return text
    return "... saída truncada ...\n" + text[-limit:]


def _resolve_collector_paths() -> tuple[Path, Path, Path]:
    configured = str(INVENTORY_TI_PROJECT_DIR or "").strip()
    project_dir = Path(configured).expanduser()
    python_dir = project_dir / "src" / "python"
    powershell_dir = project_dir / "src" / "powershell"
    main_script = python_dir / "main.py"

    if not project_dir.is_dir():
        raise RuntimeError(f"A pasta integrada do Inventário TI não existe: {project_dir}")

    required_files = (
        project_dir / "config" / "configuracoes.json",
        main_script,
        python_dir / "configuracoes.py",
        python_dir / "execucao_powershell.py",
        python_dir / "menu.py",
        python_dir / "saida_relatorios.py",
        python_dir / "tratamento_dados.py",
        powershell_dir / "coleta_inventario.ps1",
        powershell_dir / "listar_computadores.ps1",
        powershell_dir / "obter_nome_usuario.ps1",
    )
    missing_files = [str(path) for path in required_files if not path.is_file()]
    if missing_files:
        raise RuntimeError(
            "O coletor integrado está incompleto. Arquivo(s) ausente(s): "
            + "; ".join(missing_files)
        )
    return project_dir, python_dir, main_script


def collector_environment_status() -> dict[str, Any]:
    try:
        project_dir, _, main_script = _resolve_collector_paths()
        python_executable = Path(INVENTORY_TI_PYTHON_EXECUTABLE).expanduser() if INVENTORY_TI_PYTHON_EXECUTABLE else Path(sys.executable)
        python_ok = python_executable.is_file()
        return {
            "ok": python_ok,
            "project_dir": str(project_dir),
            "main_script": str(main_script),
            "python_executable": str(python_executable),
            "message": "Coletor integrado pronto para executar." if python_ok else f"Executável Python não encontrado: {python_executable}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "project_dir": str(INVENTORY_TI_PROJECT_DIR or ""),
            "main_script": "",
            "python_executable": str(INVENTORY_TI_PYTHON_EXECUTABLE or sys.executable),
            "message": str(exc),
        }


def _settings_row_to_dict(row) -> dict[str, Any]:
    data = dict(row)
    data["ativo"] = bool(data.get("ativo"))
    for key in (
        "create_new",
        "update_nome",
        "update_ip",
        "update_responsavel",
        "update_sistema",
        "update_tecnicos",
        "import_users",
        "somente_ip_valido",
        "default_ativo",
    ):
        data[key] = bool(data.get(key))
    selected_days = {
        int(value)
        for value in str(data.get("dias_semana") or "").split(",")
        if value.strip().isdigit() and 0 <= int(value) <= 6
    }
    data["dias_selecionados"] = selected_days
    data["weekdays"] = WEEKDAY_LABELS
    data["horarios"] = _normalize_schedule_rows(data.get("horarios_json"), data)
    data["horarios_ativos"] = [item["hora"] for item in data["horarios"] if item.get("ativo")]
    return data


def get_inventory_settings() -> dict[str, Any]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM inventario_configuracao WHERE id = 1").fetchone()
    if row is None:
        raise RuntimeError("A configuração do Inventário TI ainda não foi inicializada.")
    return _settings_row_to_dict(row)


def save_inventory_settings(values: dict[str, Any], user_id: int | None) -> None:
    now = now_str()
    days = sorted({int(day) for day in values.get("dias_semana", []) if str(day).isdigit() and 0 <= int(day) <= 6})
    if not days:
        raise ValueError("Selecione pelo menos um dia da semana.")

    schedule_rows = _normalize_schedule_rows(values.get("horarios_json"))
    active_times = [item["hora"] for item in schedule_rows if item.get("ativo")]
    if _bool(values.get("ativo")) and not active_times:
        raise ValueError("Ative pelo menos um horário para habilitar a coleta automática.")

    legacy_times = active_times or [item["hora"] for item in schedule_rows]
    first_time = legacy_times[0] if legacy_times else "07:00"
    second_time = legacy_times[1] if len(legacy_times) > 1 else first_time

    default_port = int(values.get("default_porta") or 5900)
    if not 1 <= default_port <= 65535:
        raise ValueError("A porta UltraVNC padrão deve estar entre 1 e 65535.")

    default_sector = str(values.get("default_setor") or "Inventário").strip()
    default_cell = str(values.get("default_celula") or "").strip()
    default_criticality = str(values.get("default_criticidade") or "Normal").strip()
    if len(default_sector) > 60:
        raise ValueError("O setor padrão deve possuir no máximo 60 caracteres.")
    if len(default_cell) > 80:
        raise ValueError("A célula/local padrão deve possuir no máximo 80 caracteres.")
    if default_criticality not in {"Baixa", "Normal", "Alta", "Crítica"}:
        raise ValueError("A criticidade padrão é inválida.")

    with get_db() as conn:
        conn.execute(
            """
            UPDATE inventario_configuracao
               SET ativo = ?, horario_1 = ?, horario_2 = ?, horarios_json = ?, dias_semana = ?,
                   create_new = ?, update_nome = ?, update_ip = ?, update_responsavel = ?,
                   update_sistema = ?, update_tecnicos = ?, import_users = ?, somente_ip_valido = ?,
                   default_setor = ?, default_celula = ?, default_criticidade = ?,
                   default_porta = ?, default_ativo = ?, atualizado_em = ?, atualizado_por = ?
             WHERE id = 1
            """,
            (
                1 if _bool(values.get("ativo")) else 0,
                first_time,
                second_time,
                json.dumps(schedule_rows, ensure_ascii=False),
                ",".join(str(day) for day in days),
                1 if _bool(values.get("create_new")) else 0,
                1 if _bool(values.get("update_nome")) else 0,
                1 if _bool(values.get("update_ip")) else 0,
                1 if _bool(values.get("update_responsavel")) else 0,
                1 if _bool(values.get("update_sistema")) else 0,
                1 if _bool(values.get("update_tecnicos")) else 0,
                1 if _bool(values.get("import_users")) else 0,
                1 if _bool(values.get("somente_ip_valido")) else 0,
                default_sector,
                default_cell,
                default_criticality,
                default_port,
                1 if _bool(values.get("default_ativo")) else 0,
                now,
                user_id,
            ),
        )
        log_event(
            conn,
            None,
            "Inventário TI",
            "configuracao",
            "Configuração da coleta automática do Inventário TI atualizada.",
            usuario_id=user_id,
        )
        conn.commit()


def _import_options(settings: dict[str, Any]) -> dict[str, Any]:
    # Nome, responsável e vínculos são dados administrativos. A coleta automática
    # apenas cria propostas para aprovação; nunca os sobrescreve diretamente.
    return {
        "create_new": bool(settings.get("create_new")),
        "update_nome": False,
        "update_ip": bool(settings.get("update_ip")),
        "update_responsavel": False,
        "update_sistema": bool(settings.get("update_sistema")),
        "update_tecnicos": bool(settings.get("update_tecnicos")),
        "import_users": False,
        "somente_ip_valido": bool(settings.get("somente_ip_valido")),
        "default_setor": settings.get("default_setor") or "Inventário",
        "default_celula": settings.get("default_celula") or "",
        "default_criticidade": settings.get("default_criticidade") or "Normal",
        "default_porta": int(settings.get("default_porta") or 5900),
        "default_ativo": bool(settings.get("default_ativo", True)),
        "update_responsavel_new": False,
    }


def list_inventory_executions(limit: int = 30) -> list[dict[str, Any]]:
    safe_limit = max(1, min(200, int(limit)))
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT ie.*, u.username AS solicitado_por_username
            FROM inventario_execucoes ie
            LEFT JOIN usuarios u ON u.id = ie.solicitado_por
            ORDER BY ie.id DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def delete_inventory_executions(
    execution_ids: list[int] | None = None,
    *,
    delete_all: bool = False,
) -> tuple[int, int]:
    ids: list[int] = []
    for value in execution_ids or []:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            continue
        if parsed > 0:
            ids.append(parsed)
    ids = sorted(set(ids))
    with get_db() as conn:
        protected_count = 0
        if delete_all:
            rows = conn.execute(
                "SELECT id FROM inventario_execucoes WHERE status NOT IN (?, ?, ?)",
                ACTIVE_STATUSES,
            ).fetchall()
            protected_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM inventario_execucoes WHERE status IN (?, ?, ?)",
                    ACTIVE_STATUSES,
                ).fetchone()[0]
            )
        elif ids:
            placeholders = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT id FROM inventario_execucoes WHERE id IN ({placeholders}) AND status NOT IN (?, ?, ?)",
                (*ids, *ACTIVE_STATUSES),
            ).fetchall()
        else:
            return 0, 0
        deletable_ids = [int(row["id"]) for row in rows]
        if not deletable_ids:
            return 0, len(ids) if not delete_all else protected_count
        placeholders = ",".join("?" for _ in deletable_ids)
        conn.execute(f"DELETE FROM inventario_execucoes WHERE id IN ({placeholders})", deletable_ids)
        conn.commit()
    skipped = max(0, len(ids) - len(deletable_ids)) if not delete_all else protected_count
    return len(deletable_ids), skipped


def get_inventory_execution(execution_id: int) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM inventario_execucoes WHERE id = ?", (execution_id,)).fetchone()
    return dict(row) if row else None


def get_active_inventory_execution() -> dict[str, Any] | None:
    placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
    with get_db() as conn:
        row = conn.execute(
            f"SELECT * FROM inventario_execucoes WHERE status IN ({placeholders}) ORDER BY id DESC LIMIT 1",
            ACTIVE_STATUSES,
        ).fetchone()
    return dict(row) if row else None


def list_inventory_execution_items(execution_id: int, limit: int = 250) -> list[dict[str, Any]]:
    safe_limit = max(1, min(500, int(limit)))
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT *
              FROM inventario_execucao_itens
             WHERE execucao_id = ?
             ORDER BY
                 CASE status
                     WHEN 'em_execucao' THEN 0
                     WHEN 'falha' THEN 1
                     WHEN 'concluido' THEN 2
                     ELSE 3
                 END,
                 COALESCE(ordem_conclusao, 999999),
                 computador COLLATE NOCASE
             LIMIT ?
            """,
            (execution_id, safe_limit),
        ).fetchall()
    return [dict(row) for row in rows]


def _seed_execution_items(execution_id: int, computers: list[str]) -> None:
    normalized = list(dict.fromkeys(str(item or "").strip() for item in computers if str(item or "").strip()))
    if not normalized:
        return
    with get_db() as conn:
        conn.executemany(
            """
            INSERT OR IGNORE INTO inventario_execucao_itens
                (execucao_id, computador, status)
            VALUES (?, ?, 'pendente')
            """,
            [(execution_id, computer) for computer in normalized],
        )
        conn.commit()


def _upsert_execution_item(
    execution_id: int,
    computer: str,
    *,
    status: str,
    category: str = "",
    message: str = "",
    order: int | None = None,
) -> None:
    computer_name = str(computer or "").strip()
    if not computer_name:
        return
    now = now_str()
    started_at = now if status == "em_execucao" else None
    finished_at = now if status in {"concluido", "falha"} else None
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO inventario_execucao_itens
                (execucao_id, computador, status, categoria, mensagem, iniciado_em, finalizado_em, ordem_conclusao)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(execucao_id, computador) DO UPDATE SET
                status = excluded.status,
                categoria = CASE WHEN excluded.categoria <> '' THEN excluded.categoria ELSE inventario_execucao_itens.categoria END,
                mensagem = CASE WHEN excluded.mensagem <> '' THEN excluded.mensagem ELSE inventario_execucao_itens.mensagem END,
                iniciado_em = COALESCE(inventario_execucao_itens.iniciado_em, excluded.iniciado_em),
                finalizado_em = COALESCE(excluded.finalizado_em, inventario_execucao_itens.finalizado_em),
                ordem_conclusao = COALESCE(excluded.ordem_conclusao, inventario_execucao_itens.ordem_conclusao)
            """,
            (
                execution_id,
                computer_name,
                status,
                str(category or "").strip(),
                str(message or "").strip(),
                started_at,
                finished_at,
                order,
            ),
        )
        conn.commit()


def _insert_execution(
    origin: str,
    user_id: int | None,
    username: str | None,
    schedule_key: str | None,
) -> tuple[bool, str, int | None]:
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if schedule_key:
            existing = conn.execute(
                "SELECT id, status FROM inventario_execucoes WHERE chave_agendamento = ? LIMIT 1",
                (schedule_key,),
            ).fetchone()
            if existing:
                conn.rollback()
                return False, "Este horário agendado já foi processado.", int(existing["id"])

        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        active = conn.execute(
            f"SELECT id FROM inventario_execucoes WHERE status IN ({placeholders}) ORDER BY id DESC LIMIT 1",
            ACTIVE_STATUSES,
        ).fetchone()
        if active:
            conn.rollback()
            return False, "Já existe uma coleta do Inventário TI em andamento.", int(active["id"])

        try:
            cursor = conn.execute(
                """
                INSERT INTO inventario_execucoes
                (origem, status, solicitado_em, solicitado_por, solicitado_por_username, chave_agendamento)
                VALUES (?, 'aguardando', ?, ?, ?, ?)
                """,
                (origin, now_str(), user_id, username, schedule_key),
            )
        except sqlite3.IntegrityError:
            conn.rollback()
            return False, "Este horário agendado já foi processado.", None
        execution_id = int(cursor.lastrowid)
        conn.commit()
    return True, "Coleta adicionada à fila de execução.", execution_id


def request_inventory_run(
    origin: str,
    *,
    user_id: int | None = None,
    username: str | None = None,
    schedule_key: str | None = None,
) -> tuple[bool, str, int | None]:
    created, message, execution_id = _insert_execution(origin, user_id, username, schedule_key)
    if not created or execution_id is None:
        return created, message, execution_id

    thread = threading.Thread(
        target=_run_execution,
        args=(execution_id,),
        name=f"inventario-ti-{execution_id}",
        daemon=True,
    )
    thread.start()
    return True, message, execution_id


def _terminate_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except Exception:
        LOGGER.exception("Falha ao encerrar a árvore do processo %s", process.pid)
        try:
            process.kill()
        except OSError:
            pass


def cancel_inventory_run(execution_id: int, user_id: int | None = None) -> tuple[bool, str]:
    with get_db() as conn:
        row = conn.execute("SELECT status FROM inventario_execucoes WHERE id = ?", (execution_id,)).fetchone()
        if not row:
            return False, "Execução não encontrada."
        if row["status"] not in ACTIVE_STATUSES:
            return False, "Esta execução já foi finalizada."
        conn.execute(
            """
            UPDATE inventario_execucoes
               SET status = 'cancelamento_solicitado', cancelamento_solicitado = 1,
                   cancelado_por = ?, mensagem = 'Cancelamento solicitado pelo administrador.'
             WHERE id = ?
            """,
            (user_id, execution_id),
        )
        conn.commit()

    with _RUN_LOCK:
        process = _ACTIVE_PROCESSES.get(execution_id)
    if process and process.poll() is None:
        _terminate_process_tree(process)
    return True, "Cancelamento solicitado."


def _update_execution(execution_id: int, **fields: Any) -> None:
    allowed = {
        "status", "iniciado_em", "finalizado_em", "duracao_segundos", "planilha_path", "log_falhas_path",
        "total_alvos", "coleta_sucessos", "coleta_falhas", "total_linhas", "novos", "atualizados",
        "sem_alteracao", "ignorados", "duplicados", "conflitos", "falhas_importacao", "mensagem",
        "erro", "saida_coletor", "cancelamento_solicitado", "propostas_criadas",
        "ocorrencias_saude_abertas",
    }
    assignments = []
    params = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        assignments.append(f"{key} = ?")
        params.append(value)
    if not assignments:
        return
    params.append(execution_id)
    with get_db() as conn:
        conn.execute(f"UPDATE inventario_execucoes SET {', '.join(assignments)} WHERE id = ?", params)
        conn.commit()


def _was_cancelled(execution_id: int) -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT cancelamento_solicitado FROM inventario_execucoes WHERE id = ?",
            (execution_id,),
        ).fetchone()
    return bool(row and row["cancelamento_solicitado"])


def _parse_collector_result(stdout: str) -> dict[str, Any]:
    for line in reversed((stdout or "").splitlines()):
        if line.startswith(RESULT_MARKER):
            payload = line[len(RESULT_MARKER):].strip()
            result = json.loads(payload)
            if not isinstance(result, dict):
                break
            return result
    raise RuntimeError("O coletor terminou sem informar o caminho da planilha gerada.")


def _apply_progress_event(execution_id: int, payload: dict[str, Any]) -> None:
    event = str(payload.get("evento") or "").strip().lower()
    if event == "etapa":
        message = str(payload.get("mensagem") or "").strip()
        if message:
            _update_execution(execution_id, mensagem=message)
        return

    if event == "alvos":
        computers = payload.get("computadores")
        if isinstance(computers, list):
            _seed_execution_items(execution_id, [str(item) for item in computers])
        total = int(payload.get("total") or (len(computers) if isinstance(computers, list) else 0))
        _update_execution(
            execution_id,
            total_alvos=max(0, total),
            mensagem=f"{max(0, total)} computador(es) preparado(s) para coleta.",
        )
        return

    if event != "computador":
        return

    computer = str(payload.get("computador") or "").strip()
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"pendente", "em_execucao", "concluido", "falha"}:
        return
    category = str(payload.get("categoria") or "").strip()
    message = str(payload.get("mensagem") or "").strip()
    completed = max(0, int(payload.get("concluidos") or 0))
    total = max(0, int(payload.get("total") or 0))
    successes = max(0, int(payload.get("sucessos") or 0))
    failures = max(0, int(payload.get("falhas") or 0))
    _upsert_execution_item(
        execution_id,
        computer,
        status=status,
        category=category,
        message=message,
        order=completed if status in {"concluido", "falha"} and completed else None,
    )

    if status == "em_execucao":
        live_message = f"Coletando dados de {computer}..."
    else:
        label = "concluído" if status == "concluido" else "falhou"
        live_message = f"Coleta {completed}/{total}: {computer} {label}."
    fields: dict[str, Any] = {"mensagem": live_message}
    if total:
        fields["total_alvos"] = total
    if completed or status in {"concluido", "falha"}:
        fields["coleta_sucessos"] = successes
        fields["coleta_falhas"] = failures
    _update_execution(execution_id, **fields)


def _consume_process_output(
    execution_id: int,
    process: subprocess.Popen,
) -> tuple[str, str, dict[str, Any] | None]:
    output_queue: queue.Queue[tuple[str, str | None]] = queue.Queue()
    stdout_lines: list[str] = []
    stderr_lines: list[str] = []
    collector_result: dict[str, Any] | None = None

    def pump(stream, source: str) -> None:
        try:
            for line in iter(stream.readline, ""):
                output_queue.put((source, line))
        finally:
            output_queue.put((source, None))

    stdout_thread = threading.Thread(target=pump, args=(process.stdout, "stdout"), daemon=True)
    stderr_thread = threading.Thread(target=pump, args=(process.stderr, "stderr"), daemon=True)
    stdout_thread.start()
    stderr_thread.start()

    closed_streams: set[str] = set()
    deadline = time.monotonic() + INVENTORY_TI_AUTOMATION_TIMEOUT_SECONDS
    while len(closed_streams) < 2 or process.poll() is None or not output_queue.empty():
        if time.monotonic() >= deadline and process.poll() is None:
            _terminate_process_tree(process)
            raise RuntimeError(
                f"A coleta excedeu o limite de {INVENTORY_TI_AUTOMATION_TIMEOUT_SECONDS} segundos e foi encerrada."
            )
        try:
            source, line = output_queue.get(timeout=0.25)
        except queue.Empty:
            continue
        if line is None:
            closed_streams.add(source)
            continue

        if source == "stdout":
            stdout_lines.append(line)
            stripped = line.strip()
            if stripped.startswith(PROGRESS_MARKER):
                try:
                    payload = json.loads(stripped[len(PROGRESS_MARKER):].strip())
                    if isinstance(payload, dict):
                        _apply_progress_event(execution_id, payload)
                except Exception:
                    LOGGER.exception("Falha ao processar progresso do Inventário TI")
            elif stripped.startswith(RESULT_MARKER):
                try:
                    payload = json.loads(stripped[len(RESULT_MARKER):].strip())
                    if isinstance(payload, dict):
                        collector_result = payload
                except json.JSONDecodeError:
                    LOGGER.warning("Resultado final inválido retornado pelo Inventário TI")
        else:
            stderr_lines.append(line)

    stdout_thread.join(timeout=1)
    stderr_thread.join(timeout=1)
    return "".join(stdout_lines), "".join(stderr_lines), collector_result


def _run_execution(execution_id: int) -> None:
    started_at = datetime.now()
    if _was_cancelled(execution_id):
        _update_execution(
            execution_id,
            status="cancelada",
            finalizado_em=started_at.strftime("%Y-%m-%d %H:%M:%S"),
            duracao_segundos=0.0,
            mensagem="Coleta cancelada antes de iniciar.",
        )
        return

    _update_execution(execution_id, status="em_execucao", iniciado_em=started_at.strftime("%Y-%m-%d %H:%M:%S"), mensagem="Coleta em andamento.")

    process: subprocess.Popen | None = None
    stdout = ""
    stderr = ""
    try:
        settings = get_inventory_settings()
        project_dir, python_dir, main_script = _resolve_collector_paths()
        python_executable = str(Path(INVENTORY_TI_PYTHON_EXECUTABLE).expanduser()) if INVENTORY_TI_PYTHON_EXECUTABLE else sys.executable
        command = [python_executable, str(main_script), "--automatico"]

        popen_options: dict[str, Any] = {}
        if os.name == "nt":
            popen_options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_options["start_new_session"] = True

        child_environment = os.environ.copy()
        child_environment["PYTHONUNBUFFERED"] = "1"
        child_environment["PYTHONIOENCODING"] = "utf-8"

        process = subprocess.Popen(
            command,
            cwd=str(python_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=child_environment,
            **popen_options,
        )
        with _RUN_LOCK:
            _ACTIVE_PROCESSES[execution_id] = process

        stdout, stderr, streamed_result = _consume_process_output(execution_id, process)
        process.wait(timeout=10)

        if _was_cancelled(execution_id):
            raise InterruptedError("Coleta cancelada pelo administrador.")
        if process.returncode != 0:
            technical_error = _safe_text(stderr or stdout, 4000)
            raise RuntimeError(f"O coletor terminou com código {process.returncode}. {technical_error}")

        collector_result = streamed_result or _parse_collector_result(stdout)
        if not collector_result.get("ok"):
            raise RuntimeError("O coletor não gerou uma planilha válida.")

        spreadsheet_path = Path(str(collector_result.get("planilha") or "")).expanduser()
        if not spreadsheet_path.is_file():
            raise RuntimeError(f"A planilha informada pelo coletor não foi encontrada: {spreadsheet_path}")

        _update_execution(execution_id, mensagem="Coleta concluída. Importando os dados para o sistema...")
        rows = read_inventory_xlsx(spreadsheet_path)
        plan = build_inventory_plan(rows, _import_options(settings))
        result = apply_inventory_plan(plan)

        secondary_warnings: list[str] = []
        proposal_result: dict[str, Any] = {}
        health_result: dict[str, Any] = {}
        try:
            proposal_result = sync_administrative_proposals(execution_id, rows, settings)
        except Exception as exc:
            LOGGER.exception("Falha ao gerar propostas administrativas da execução %s", execution_id)
            secondary_warnings.append(f"Propostas administrativas: {_safe_text(exc, 700)}")
        try:
            health_result = evaluate_inventory_health(execution_id)
        except Exception as exc:
            LOGGER.exception("Falha ao avaliar a saúde técnica da execução %s", execution_id)
            secondary_warnings.append(f"Saúde técnica: {_safe_text(exc, 700)}")

        collector_failures = int(collector_result.get("falhas") or 0)
        import_failures = int(result.get("falhas") or 0)
        conflicts = int(result.get("conflitos") or 0)
        final_status = (
            "parcial"
            if collector_failures or import_failures or conflicts or secondary_warnings
            else "concluida"
        )
        finished_at = datetime.now()
        duration = round((finished_at - started_at).total_seconds(), 2)
        proposals_created = int(proposal_result.get("criadas") or 0)
        health_opened = int(health_result.get("abertas") or 0)
        message = (
            f"Coleta concluída: {int(collector_result.get('sucessos') or 0)} sucesso(s), "
            f"{collector_failures} falha(s); {result.get('novos', 0)} novo(s), "
            f"{result.get('atualizados', 0)} atualizado(s), {proposals_created} proposta(s) "
            f"administrativa(s) e {health_opened} nova(s) ocorrência(s) de saúde."
        )
        if secondary_warnings:
            message += " Etapas complementares concluídas com aviso."

        _update_execution(
            execution_id,
            status=final_status,
            finalizado_em=finished_at.strftime("%Y-%m-%d %H:%M:%S"),
            duracao_segundos=duration,
            planilha_path=str(spreadsheet_path),
            log_falhas_path=str(collector_result.get("log_falhas") or ""),
            total_alvos=int(collector_result.get("total_alvos") or 0),
            coleta_sucessos=int(collector_result.get("sucessos") or 0),
            coleta_falhas=collector_failures,
            total_linhas=len(rows),
            novos=int(result.get("novos") or 0),
            atualizados=int(result.get("atualizados") or 0),
            sem_alteracao=int(result.get("sem_alteracao") or 0),
            ignorados=int(result.get("ignorados") or 0),
            duplicados=int(result.get("duplicados") or 0),
            conflitos=conflicts,
            falhas_importacao=import_failures,
            propostas_criadas=proposals_created,
            ocorrencias_saude_abertas=health_opened,
            mensagem=message,
            erro=_safe_text("\n".join(secondary_warnings), 5000),
            saida_coletor=_safe_text(stdout),
        )
        with get_db() as conn:
            log_event(
                conn,
                None,
                "Inventário TI",
                "importacao_automatica",
                message,
                usuario_username="Sistema",
            )
            conn.commit()
        LOGGER.info("Execução %s finalizada com status %s", execution_id, final_status)

    except InterruptedError as exc:
        finished_at = datetime.now()
        _update_execution(
            execution_id,
            status="cancelada",
            finalizado_em=finished_at.strftime("%Y-%m-%d %H:%M:%S"),
            duracao_segundos=round((finished_at - started_at).total_seconds(), 2),
            mensagem=str(exc),
            erro="",
            saida_coletor=_safe_text("\n".join(part for part in (stdout, stderr) if part)),
        )
        LOGGER.warning("Execução %s cancelada", execution_id)
    except Exception as exc:
        finished_at = datetime.now()
        _update_execution(
            execution_id,
            status="falha",
            finalizado_em=finished_at.strftime("%Y-%m-%d %H:%M:%S"),
            duracao_segundos=round((finished_at - started_at).total_seconds(), 2),
            mensagem="A coleta não foi concluída.",
            erro=_safe_text(exc, 5000),
            saida_coletor=_safe_text("\n".join(part for part in (stdout, stderr) if part)),
        )
        LOGGER.exception("Falha na execução automática do Inventário TI %s", execution_id)
    finally:
        with _RUN_LOCK:
            _ACTIVE_PROCESSES.pop(execution_id, None)


def _schedule_slots(settings: dict[str, Any], now: datetime) -> list[tuple[str, str]]:
    if not settings.get("ativo") or now.weekday() not in settings.get("dias_selecionados", set()):
        return []
    current_minutes = now.hour * 60 + now.minute
    due: list[tuple[str, str]] = []
    for hour_text in settings.get("horarios_ativos", []):
        hour_text = str(hour_text or "").strip()
        try:
            parsed = datetime.strptime(hour_text, "%H:%M")
        except ValueError:
            continue
        target_minutes = parsed.hour * 60 + parsed.minute
        if current_minutes >= target_minutes:
            due.append((f"{now:%Y-%m-%d}:{hour_text}", hour_text))
    return due


def _recover_interrupted_executions() -> None:
    placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
    with get_db() as conn:
        conn.execute(
            f"""
            UPDATE inventario_execucoes
               SET status = 'interrompida', finalizado_em = ?,
                   mensagem = 'Execução interrompida por reinicialização do servidor.'
             WHERE status IN ({placeholders})
            """,
            (now_str(), *ACTIVE_STATUSES),
        )
        conn.commit()


def _scheduler_loop() -> None:
    LOGGER.info("Agendador do Inventário TI iniciado")
    while True:
        try:
            settings = get_inventory_settings()
            now = datetime.now()
            for schedule_key, _ in _schedule_slots(settings, now):
                created, _, _ = request_inventory_run(
                    "agendada",
                    username="Sistema",
                    schedule_key=schedule_key,
                )
                if created:
                    break
        except Exception:
            LOGGER.exception("Falha ao avaliar o agendamento do Inventário TI")
        time.sleep(INVENTORY_TI_SCHEDULER_INTERVAL_SECONDS)


def start_inventory_scheduler_thread() -> None:
    global _SCHEDULER_STARTED
    with _SCHEDULER_LOCK:
        if _SCHEDULER_STARTED:
            return
        _recover_interrupted_executions()
        thread = threading.Thread(
            target=_scheduler_loop,
            name="inventario-ti-scheduler",
            daemon=True,
        )
        thread.start()
        _SCHEDULER_STARTED = True


def next_scheduled_run(settings: dict[str, Any], reference: datetime | None = None) -> str:
    if not settings.get("ativo"):
        return "Automação desativada"
    now = reference or datetime.now()
    selected_days = settings.get("dias_selecionados", set())
    candidates: list[datetime] = []
    for day_offset in range(0, 8):
        date = now.date()
        candidate_date = date.fromordinal(date.toordinal() + day_offset)
        if candidate_date.weekday() not in selected_days:
            continue
        for hour_text in settings.get("horarios_ativos", []):
            try:
                parsed = datetime.strptime(str(hour_text or ""), "%H:%M")
            except ValueError:
                continue
            candidate = datetime.combine(candidate_date, parsed.time())
            if candidate > now:
                candidates.append(candidate)
    if not candidates:
        return "Sem próximo horário válido"
    next_run = min(candidates)
    return next_run.strftime("%d/%m/%Y %H:%M")