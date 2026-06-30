import logging
import sqlite3
from typing import Optional

from app_core.config import LOG_DIR
from app_core.auth import current_user
from app_core.utils import now_str


def log_file(message: str, filename: str = "sistema.log") -> None:
    with open(LOG_DIR / filename, "a", encoding="utf-8") as f:
        f.write(f"{now_str()} - {message}\n")

    logger_name = "monitoramento"
    if filename:
        logger_name = f"monitoramento.{filename.replace('.log', '').replace('_', '.')}"
    logging.getLogger(logger_name).info(message)


def actor_info(usuario_id: Optional[int] = None, usuario_username: Optional[str] = None):
    if usuario_id or usuario_username:
        return usuario_id, usuario_username
    try:
        user = current_user()
    except RuntimeError:
        user = None
    if user:
        return user["id"], user["username"]
    return None, None


def log_event(
    conn: sqlite3.Connection,
    pc_id: Optional[int],
    pc_nome: str,
    tipo: str,
    descricao: str,
    status_anterior: Optional[str] = None,
    status_novo: Optional[str] = None,
    usuario_id: Optional[int] = None,
    usuario_username: Optional[str] = None,
) -> None:
    usuario_id, usuario_username = actor_info(usuario_id, usuario_username)
    conn.execute(
        """
        INSERT INTO eventos
        (computador_id, computador_nome, tipo, status_anterior, status_novo, descricao, criado_em, usuario_id, usuario_username)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (pc_id, pc_nome, tipo, status_anterior, status_novo, descricao, now_str(), usuario_id, usuario_username),
    )