from __future__ import annotations

import ctypes
import importlib.util
import os
import socket
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app_core.config import (
    APP_HOST,
    APP_PORT,
    BACKUP_DIR,
    DB_PATH,
    LOG_DIR,
    PUBLIC_SERVER_HOST,
    SECRET_KEY,
)


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def ok(self, message: str) -> None:
        print(f"[OK] {message}")

    def warning(self, message: str) -> None:
        self.warnings.append(message)
        print(f"[AVISO] {message}")

    def error(self, message: str) -> None:
        self.errors.append(message)
        print(f"[ERRO] {message}")


def _windows_drive_type(path: Path) -> int | None:
    if os.name != "nt":
        return None
    drive = path.drive
    if not drive:
        return None
    root = f"{drive}\\"
    return int(ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)))


def _check_writable(report: Report, path: Path, label: str) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix="monitoramento_test_", dir=path, delete=True):
            pass
        report.ok(f"{label} gravável: {path}")
    except OSError as exc:
        report.error(f"{label} sem permissão de gravação: {path} ({exc})")


def _server_already_running() -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{APP_PORT}/health/live", timeout=2) as response:
            return response.status == 200
    except (URLError, OSError, TimeoutError):
        return False


def _port_available(host: str, port: int) -> bool:
    bind_host = "0.0.0.0" if host in {"", "0.0.0.0"} else host
    family = socket.AF_INET6 if ":" in bind_host else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((bind_host, port))
        return True
    except OSError:
        return False


def main() -> int:
    report = Report()
    print("Verificação prévia do piloto 24x7\n")

    if sys.version_info >= (3, 10):
        report.ok(f"Python compatível: {sys.version.split()[0]}")
    else:
        report.error(f"Python {sys.version.split()[0]} incompatível; utilize Python 3.10 ou superior.")

    if str(ROOT_DIR).startswith("\\\\"):
        report.error("O projeto está em caminho UNC. Use um caminho local fixo no servidor, como C:\\Monitoramento_PCs.")
    else:
        drive_type = _windows_drive_type(ROOT_DIR)
        if drive_type == 4:
            report.error("O projeto está em unidade de rede mapeada. A Tarefa Agendada deve usar disco local do servidor.")
        else:
            report.ok(f"Pasta do projeto adequada para o piloto: {ROOT_DIR}")

    env_path = ROOT_DIR / ".env"
    if env_path.is_file():
        report.ok("Arquivo .env encontrado.")
    else:
        report.error("Arquivo .env não encontrado.")

    if len(SECRET_KEY or "") >= 32 and SECRET_KEY not in {"troque-esta-chave", "change-me", "secret"}:
        report.ok("SECRET_KEY possui tamanho mínimo adequado.")
    else:
        report.error("SECRET_KEY ausente, curta ou com valor de exemplo.")

    venv_python = ROOT_DIR / ".venv" / "Scripts" / "python.exe"
    if os.name == "nt":
        if venv_python.is_file():
            report.ok("Python da .venv encontrado.")
        else:
            report.error(f"Python da .venv não encontrado: {venv_python}")

    modules = ("flask", "waitress", "websockify", "openpyxl", "reportlab")
    missing = [name for name in modules if importlib.util.find_spec(name) is None]
    if missing:
        report.error("Dependências ausentes no Python atual: " + ", ".join(missing))
    else:
        report.ok("Dependências principais importáveis.")

    novnc_file = ROOT_DIR / "static" / "novnc" / "core" / "rfb.js"
    if novnc_file.is_file():
        report.ok("noVNC encontrado em static/novnc/core/rfb.js.")
    else:
        report.error("noVNC não encontrado em static/novnc/core/rfb.js.")

    _check_writable(report, DB_PATH.parent, "Pasta do banco")
    _check_writable(report, LOG_DIR, "Pasta de logs")
    _check_writable(report, BACKUP_DIR, "Pasta de backups")
    _check_writable(report, ROOT_DIR / "imports", "Pasta de importações")

    if os.name == "nt":
        backup_text = str(BACKUP_DIR)
        backup_drive_type = _windows_drive_type(BACKUP_DIR)
        if backup_text.startswith("\\") or backup_drive_type == 4:
            report.error(
                "BACKUP_DIR está em caminho de rede. A tarefa padrão executa como SYSTEM; "
                "use pasta local no piloto ou configure posteriormente uma conta de serviço com acesso ao compartilhamento."
            )

    if DB_PATH.is_file():
        try:
            with sqlite3.connect(DB_PATH, timeout=10) as conn:
                result = conn.execute("PRAGMA quick_check(1)").fetchone()
            if result and str(result[0]).lower() == "ok":
                report.ok("Integridade rápida do banco SQLite: OK.")
            else:
                report.error(f"PRAGMA quick_check retornou: {result}")
        except sqlite3.Error as exc:
            report.error(f"Não foi possível validar o banco SQLite: {exc}")
    else:
        report.warning("Banco SQLite ainda não existe; será criado na primeira inicialização.")

    if _server_already_running():
        report.ok(f"Servidor já responde localmente na porta {APP_PORT}.")
    elif _port_available(APP_HOST, APP_PORT):
        report.ok(f"Porta {APP_PORT} disponível para o Waitress.")
    else:
        report.error(f"Porta {APP_PORT} ocupada e o endpoint /health/live não respondeu.")

    if PUBLIC_SERVER_HOST in {"127.0.0.1", "localhost", "0.0.0.0", ""}:
        report.warning("PUBLIC_SERVER_HOST ainda está local/genérico; ajuste para o IP ou DNS usado pelos usuários.")
    else:
        report.ok(f"PUBLIC_SERVER_HOST configurado: {PUBLIC_SERVER_HOST}")

    print("\nResumo")
    print(f"Erros: {len(report.errors)} | Avisos: {len(report.warnings)}")
    if report.errors:
        print("O piloto não deve ser iniciado antes de corrigir os erros acima.")
        return 1
    print("Pré-requisitos básicos aprovados. Execute também scripts\\verificar_rede_portas.bat no servidor.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())