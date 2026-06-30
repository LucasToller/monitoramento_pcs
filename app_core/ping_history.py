from __future__ import annotations

import math
import os
import re
import sqlite3
import subprocess
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app_core.utils import now_str


@dataclass(frozen=True)
class PingResult:
    sent: int
    received: int
    latency_ms: float | None
    failure_type: str | None
    failure_detail: str | None

    @property
    def success(self) -> bool:
        return self.received > 0


_LATENCY_PATTERNS = (
    re.compile(r"(?:time|tempo)\s*[=<]\s*(\d+(?:[\.,]\d+)?)\s*ms", re.IGNORECASE),
    re.compile(r"(?:time|tempo)\s*=\s*(\d+(?:[\.,]\d+)?)\s*ms", re.IGNORECASE),
)


def _decode_output(output: bytes | str | None) -> str:
    if output is None:
        return ""
    if isinstance(output, str):
        return output
    for encoding in ("utf-8", "cp850", "cp1252", "latin-1"):
        try:
            return output.decode(encoding)
        except UnicodeDecodeError:
            continue
    return output.decode("utf-8", errors="replace")


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    return "".join(char for char in normalized if not unicodedata.combining(char)).lower()


def _extract_latency_ms(output_text: str) -> float | None:
    for pattern in _LATENCY_PATTERNS:
        match = pattern.search(output_text or "")
        if not match:
            continue
        try:
            return max(0.0, float(match.group(1).replace(",", ".")))
        except ValueError:
            continue
    return None


def _classify_failure(output_text: str, return_code: int | None) -> tuple[str, str]:
    normalized = _normalize_text(output_text)

    if any(
        marker in normalized
        for marker in (
            "request timed out",
            "tempo limite do pedido",
            "esgotado o tempo limite",
            "100% packet loss",
            "100% de perda",
        )
    ):
        return "timeout", "Tempo limite sem resposta ICMP."

    if any(
        marker in normalized
        for marker in (
            "destination host unreachable",
            "host de destino inacessivel",
            "rede de destino inacessivel",
            "destination net unreachable",
        )
    ):
        return "unreachable", "Destino ou rede inacessível."

    if any(
        marker in normalized
        for marker in (
            "could not find host",
            "nao pode encontrar o host",
            "nao foi possivel encontrar o host",
            "name or service not known",
            "temporary failure in name resolution",
        )
    ):
        return "dns", "Nome do destino não pôde ser resolvido."

    if return_code not in (None, 0):
        return "no_reply", f"Ping encerrado sem resposta (código {return_code})."

    return "no_reply", "Ping concluído sem resposta ICMP válida."


def execute_ping(host: str, timeout_ms: int) -> PingResult:
    target = str(host or "").strip()
    if not target:
        return PingResult(1, 0, None, "no_target", "Computador sem destino configurado.")

    safe_timeout_ms = max(100, int(timeout_ms))
    process_timeout = max(1.0, (safe_timeout_ms / 1000.0) + 1.5)

    try:
        if os.name == "nt":
            command = ["ping", "-4", "-n", "1", "-w", str(safe_timeout_ms), target]
            creationflags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
            )
        else:
            timeout_seconds = max(1, math.ceil(safe_timeout_ms / 1000.0))
            command = ["ping", "-c", "1", "-W", str(timeout_seconds), target]
            creationflags = 0

        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=process_timeout,
            creationflags=creationflags,
            check=False,
        )
        output_text = _decode_output(result.stdout)
        normalized = output_text.lower()

        if os.name == "nt":
            valid_reply = result.returncode == 0 and "ttl=" in normalized
        else:
            valid_reply = result.returncode == 0 and (
                "ttl=" in normalized or "1 received" in normalized or "1 packets received" in normalized
            )

        if valid_reply:
            return PingResult(
                sent=1,
                received=1,
                latency_ms=_extract_latency_ms(output_text),
                failure_type=None,
                failure_detail=None,
            )

        failure_type, failure_detail = _classify_failure(output_text, result.returncode)
        return PingResult(1, 0, None, failure_type, failure_detail)
    except subprocess.TimeoutExpired:
        return PingResult(1, 0, None, "timeout", "Processo de ping excedeu o tempo máximo.")
    except OSError as exc:
        return PingResult(1, 0, None, "execution_error", f"Falha ao executar ping: {type(exc).__name__}.")
    except subprocess.SubprocessError as exc:
        return PingResult(1, 0, None, "execution_error", f"Falha no processo de ping: {type(exc).__name__}.")


def save_ping_sample(
    conn: sqlite3.Connection,
    *,
    computer_id: int,
    computer_name: str,
    address: str,
    origin: str,
    result: PingResult,
    created_at: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO ping_amostras (
            computador_id,
            computador_nome,
            endereco,
            origem,
            pacotes_enviados,
            pacotes_recebidos,
            latencia_ms,
            falha_tipo,
            falha_detalhe,
            criado_em
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(computer_id),
            str(computer_name or "")[:200],
            str(address or "")[:255],
            str(origin or "automatico")[:30],
            int(result.sent),
            int(result.received),
            result.latency_ms,
            result.failure_type,
            result.failure_detail,
            created_at or now_str(),
        ),
    )


def purge_ping_samples(
    conn: sqlite3.Connection,
    *,
    retention_days: int,
    max_rows: int,
) -> int:
    removed = 0
    safe_days = max(0, int(retention_days))
    safe_max_rows = max(0, int(max_rows))

    if safe_days > 0:
        cutoff = datetime.now() - timedelta(days=safe_days)
        result = conn.execute(
            "DELETE FROM ping_amostras WHERE criado_em < ?",
            (cutoff.strftime("%Y-%m-%d %H:%M:%S"),),
        )
        removed += max(0, int(result.rowcount or 0))

    if safe_max_rows > 0:
        total = int(conn.execute("SELECT COUNT(*) FROM ping_amostras").fetchone()[0])
        overflow = total - safe_max_rows
        if overflow > 0:
            result = conn.execute(
                """
                DELETE FROM ping_amostras
                WHERE id IN (
                    SELECT id
                    FROM ping_amostras
                    ORDER BY id ASC
                    LIMIT ?
                )
                """,
                (overflow,),
            )
            removed += max(0, int(result.rowcount or 0))

    return removed


def ping_summary_for_computer(
    conn: sqlite3.Connection,
    computer_id: int,
    *,
    hours: int = 24,
) -> dict[str, Any]:
    safe_hours = max(1, min(24 * 31, int(hours)))
    cutoff = datetime.now() - timedelta(hours=safe_hours)
    row = conn.execute(
        """
        SELECT
            COALESCE(SUM(pacotes_enviados), 0) AS sent,
            COALESCE(SUM(pacotes_recebidos), 0) AS received,
            MIN(CASE WHEN pacotes_recebidos > 0 THEN latencia_ms END) AS latency_min,
            MAX(CASE WHEN pacotes_recebidos > 0 THEN latencia_ms END) AS latency_max,
            AVG(CASE WHEN pacotes_recebidos > 0 THEN latencia_ms END) AS latency_avg,
            MAX(criado_em) AS last_sample
        FROM ping_amostras
        WHERE computador_id = ? AND criado_em >= ?
        """,
        (computer_id, cutoff.strftime("%Y-%m-%d %H:%M:%S")),
    ).fetchone()

    sent = int(row["sent"] or 0)
    received = int(row["received"] or 0)
    lost = max(0, sent - received)
    loss_percent = round((lost / sent) * 100.0, 2) if sent else 0.0

    def rounded(value: Any) -> float | None:
        return round(float(value), 2) if value is not None else None

    return {
        "hours": safe_hours,
        "sent": sent,
        "received": received,
        "lost": lost,
        "loss_percent": loss_percent,
        "latency_min": rounded(row["latency_min"]),
        "latency_max": rounded(row["latency_max"]),
        "latency_avg": rounded(row["latency_avg"]),
        "last_sample": row["last_sample"],
    }


def recent_ping_samples(
    conn: sqlite3.Connection,
    computer_id: int,
    *,
    limit: int = 20,
) -> list[sqlite3.Row]:
    safe_limit = max(1, min(200, int(limit)))
    return conn.execute(
        """
        SELECT
            id,
            endereco,
            origem,
            pacotes_enviados,
            pacotes_recebidos,
            latencia_ms,
            falha_tipo,
            falha_detalhe,
            criado_em
        FROM ping_amostras
        WHERE computador_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (computer_id, safe_limit),
    ).fetchall()