from __future__ import annotations

import json
import os
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from app_core import config as env_config
from app_core.database import get_db
from app_core.utils import now_str

_delivery_lock = threading.Lock()
_MAX_PAYLOAD_BYTES = 26_000
_MAX_QUEUE_ATTEMPTS = 4
_QUEUE_RETRY_DELAYS_SECONDS = (30, 60, 120)


class TeamsHTTPError(RuntimeError):
    def __init__(self, status_code: int):
        self.status_code = int(status_code)
        super().__init__(f"Webhook retornou HTTP {self.status_code}.")


@dataclass(frozen=True)
class TeamsChannelConfig:
    enabled: bool
    webhook_url: str
    destination_name: str
    title_prefix: str
    timeout_seconds: float
    tls_verify: bool
    transport: str
    use_system_proxy: bool
    proxy_url: str
    proxy_use_default_credentials: bool
    source: str

    @property
    def webhook_configured(self) -> bool:
        return is_valid_webhook_url(self.webhook_url)

    @property
    def complete(self) -> bool:
        return self.webhook_configured and bool(self.destination_name)

    @property
    def masked_endpoint(self) -> str:
        # Nunca exponha host, domínio ou qualquer parte da URL do Workflow na interface.
        return "Configurada no .env" if self.webhook_configured else "Não configurada"


def is_valid_webhook_url(value: str) -> bool:
    text = str(value or "").strip()
    if not text or len(text) > 4096 or any(character in text for character in "\r\n"):
        return False
    parsed = urlparse(text)
    return parsed.scheme.lower() == "https" and bool(parsed.netloc) and not parsed.username


def _runtime_webhook_url() -> str:
    return str(
        env_config.runtime_env_value(
            "TEAMS_WEBHOOK_URL",
            env_config.TEAMS_WEBHOOK_URL,
            prefer_file=True,
        )
        or ""
    ).strip()


def _row_value(row: Any, key: str, default: Any) -> Any:
    if row is None:
        return default
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "sim", "on"}


def get_teams_channel_config(conn) -> TeamsChannelConfig:
    """Retorna a configuração efetiva do Teams com prioridade para o `.env`."""
    row = conn.execute("SELECT * FROM alerta_teams_configuracao WHERE id = 1").fetchone()
    file_values = env_config.read_env_file()
    env_keys = {
        "TEAMS_ENABLED",
        "TEAMS_WEBHOOK_URL",
        "TEAMS_DESTINATION_NAME",
        "TEAMS_TITLE_PREFIX",
        "TEAMS_TIMEOUT_SECONDS",
        "TEAMS_TLS_VERIFY",
        "TEAMS_TRANSPORT",
        "TEAMS_USE_SYSTEM_PROXY",
        "TEAMS_PROXY_URL",
        "TEAMS_PROXY_USE_DEFAULT_CREDENTIALS",
    }

    def effective(env_key: str, row_key: str, default: Any) -> Any:
        if env_key in file_values:
            return file_values[env_key]
        return _row_value(row, row_key, default)

    try:
        timeout_seconds = float(
            str(effective("TEAMS_TIMEOUT_SECONDS", "timeout_segundos", env_config.TEAMS_TIMEOUT_SECONDS) or 45)
            .strip()
            .replace(",", ".")
        )
    except (TypeError, ValueError):
        timeout_seconds = 45.0

    has_env_override = any(key in file_values for key in env_keys)
    if has_env_override:
        source = ".env (prioridade)"
    elif row is not None:
        source = "banco"
    else:
        source = ".env"

    return TeamsChannelConfig(
        enabled=_as_bool(
            effective("TEAMS_ENABLED", "ativo", env_config.TEAMS_ENABLED),
            env_config.TEAMS_ENABLED,
        ),
        webhook_url=_runtime_webhook_url(),
        destination_name=str(
            effective("TEAMS_DESTINATION_NAME", "nome_destino", env_config.TEAMS_DESTINATION_NAME)
            or "Microsoft Teams"
        ).strip(),
        title_prefix=str(
            effective("TEAMS_TITLE_PREFIX", "prefixo_titulo", env_config.TEAMS_TITLE_PREFIX)
            or "[Monitoramento]"
        ).strip(),
        # Workflows pode aceitar a requisição e demorar para concluir a resposta.
        # O mínimo de 30 s reduz falsos timeouts sem bloquear a requisição web,
        # pois testes e alertas são processados pela fila em segundo plano.
        timeout_seconds=max(30.0, min(120.0, timeout_seconds)),
        tls_verify=_as_bool(
            effective("TEAMS_TLS_VERIFY", "verificar_tls", env_config.TEAMS_TLS_VERIFY),
            env_config.TEAMS_TLS_VERIFY,
        ),
        transport=str(
            env_config.runtime_env_value(
                "TEAMS_TRANSPORT",
                env_config.TEAMS_TRANSPORT,
                prefer_file=True,
            )
            or "auto"
        ).strip().lower(),
        use_system_proxy=_as_bool(
            env_config.runtime_env_value(
                "TEAMS_USE_SYSTEM_PROXY",
                str(env_config.TEAMS_USE_SYSTEM_PROXY),
                prefer_file=True,
            ),
            env_config.TEAMS_USE_SYSTEM_PROXY,
        ),
        proxy_url=str(
            env_config.runtime_env_value(
                "TEAMS_PROXY_URL",
                env_config.TEAMS_PROXY_URL,
                prefer_file=True,
            )
            or ""
        ).strip(),
        proxy_use_default_credentials=_as_bool(
            env_config.runtime_env_value(
                "TEAMS_PROXY_USE_DEFAULT_CREDENTIALS",
                str(env_config.TEAMS_PROXY_USE_DEFAULT_CREDENTIALS),
                prefer_file=True,
            ),
            env_config.TEAMS_PROXY_USE_DEFAULT_CREDENTIALS,
        ),
        source=source,
    )


def _teams_queue_state(conn, current_time: str | None = None) -> dict[str, Any]:
    timestamp = current_time or now_str()
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS pending_total,
            SUM(CASE WHEN proxima_tentativa_em IS NULL OR proxima_tentativa_em <= ? THEN 1 ELSE 0 END) AS ready_now,
            SUM(CASE WHEN proxima_tentativa_em > ? THEN 1 ELSE 0 END) AS scheduled,
            MIN(CASE WHEN proxima_tentativa_em > ? THEN proxima_tentativa_em END) AS next_attempt_at
        FROM alerta_notificacoes
        WHERE canal = 'teams' AND status = 'pendente'
        """,
        (timestamp, timestamp, timestamp),
    ).fetchone()
    return {
        "pending_total": int(_row_value(row, "pending_total", 0) or 0),
        "ready_now": int(_row_value(row, "ready_now", 0) or 0),
        "scheduled": int(_row_value(row, "scheduled", 0) or 0),
        "next_attempt_at": _row_value(row, "next_attempt_at", None),
    }


def build_teams_channel_view(conn) -> dict[str, Any]:
    config = get_teams_channel_config(conn)
    last_attempt = conn.execute(
        """
        SELECT status, erro, criado_em, enviado_em, duracao_ms
        FROM alerta_notificacoes
        WHERE canal = 'teams'
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    queue_state = _teams_queue_state(conn)
    active_groups = conn.execute(
        """
        SELECT COUNT(*)
        FROM alerta_grupos_destinatarios
        WHERE ativo = 1 AND COALESCE(teams_ativo, 1) = 1
        """
    ).fetchone()[0]
    return {
        "config": config,
        "configured": config.complete,
        "ready": config.enabled and config.complete,
        "webhook_configured": config.webhook_configured,
        "last_attempt": dict(last_attempt) if last_attempt else None,
        "pending": queue_state["pending_total"],
        "ready_now": queue_state["ready_now"],
        "scheduled": queue_state["scheduled"],
        "next_attempt_at": queue_state["next_attempt_at"],
        "transport": _effective_transport(config),
        "proxy_mode": (
            "proxy definido no .env"
            if config.proxy_url
            else ("proxy do Windows/sistema" if config.use_system_proxy else "conexão direta")
        ),
        "active_groups": int(active_groups or 0),
    }


def validate_teams_config_form(form) -> tuple[dict[str, Any], dict[str, str]]:
    cleaned: dict[str, Any] = {}
    errors: dict[str, str] = {}

    cleaned["ativo"] = 1 if form.get("ativo") == "on" else 0
    cleaned["nome_destino"] = str(form.get("nome_destino") or "").strip()
    if not cleaned["nome_destino"]:
        errors["nome_destino"] = "Informe um nome para o canal, chat ou destino do Teams."
    elif len(cleaned["nome_destino"]) > 120 or any(
        character in cleaned["nome_destino"] for character in "\r\n"
    ):
        errors["nome_destino"] = "Use no máximo 120 caracteres."

    cleaned["prefixo_titulo"] = str(form.get("prefixo_titulo") or "").strip()
    if len(cleaned["prefixo_titulo"]) > 80 or any(
        character in cleaned["prefixo_titulo"] for character in "\r\n"
    ):
        errors["prefixo_titulo"] = "Use no máximo 80 caracteres."

    try:
        cleaned["timeout_segundos"] = float(
            str(form.get("timeout_segundos") or "").replace(",", ".")
        )
    except ValueError:
        cleaned["timeout_segundos"] = 0
    if not 30 <= cleaned["timeout_segundos"] <= 120:
        errors["timeout_segundos"] = "Informe um timeout entre 30 e 120 segundos."

    cleaned["verificar_tls"] = 1 if form.get("verificar_tls") == "on" else 0
    return cleaned, errors


def save_teams_channel_config(conn, cleaned: dict[str, Any], user_id: int) -> None:
    timestamp = now_str()
    conn.execute(
        """
        INSERT INTO alerta_teams_configuracao (
            id, ativo, nome_destino, prefixo_titulo, timeout_segundos,
            verificar_tls, atualizado_em, atualizado_por
        ) VALUES (1, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            ativo = excluded.ativo,
            nome_destino = excluded.nome_destino,
            prefixo_titulo = excluded.prefixo_titulo,
            timeout_segundos = excluded.timeout_segundos,
            verificar_tls = excluded.verificar_tls,
            atualizado_em = excluded.atualizado_em,
            atualizado_por = excluded.atualizado_por
        """,
        (
            int(cleaned["ativo"]),
            cleaned["nome_destino"],
            cleaned["prefixo_titulo"],
            float(cleaned["timeout_segundos"]),
            int(cleaned["verificar_tls"]),
            timestamp,
            int(user_id),
        ),
    )


def _compact_text(value: Any, maximum: int = 900) -> str:
    text = " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())
    if len(text) <= maximum:
        return text
    return text[: max(0, maximum - 1)].rstrip() + "…"


def _event_presentation(event_type: str) -> dict[str, str]:
    presentations = {
        "abertura": {
            "label": "🔴 ALERTA DE MONITORAMENTO",
            "style": "attention",
        },
        "reenvio": {
            "label": "🟠 ALERTA PERSISTENTE",
            "style": "warning",
        },
        "recuperacao": {
            "label": "🟢 MONITORAMENTO NORMALIZADO",
            "style": "good",
        },
        "teste_teams": {
            "label": "🔵 TESTE DO CANAL TEAMS",
            "style": "accent",
        },
    }
    return presentations.get(
        event_type,
        {"label": "NOTIFICAÇÃO DO MONITORAMENTO", "style": "default"},
    )


def _format_datetime_br(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    for date_format in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], date_format).strftime("%d/%m/%Y %H:%M:%S")
        except ValueError:
            continue
    return _compact_text(text, 40)


def _condition_summary(event_type: str, data: dict[str, Any]) -> str:
    if event_type == "teste_teams":
        return "Integração validada"
    if event_type == "recuperacao":
        return "Comunicação normalizada"

    problem_type = str(data.get("problem_type") or "").strip().lower()
    current_value = _compact_text(data.get("current_value_display"), 80)
    limit_value = _compact_text(data.get("limit_value_display"), 80)
    failure_count = _compact_text(data.get("failure_count"), 30)

    if problem_type == "latencia_elevada":
        if current_value and limit_value:
            return f"Latência {current_value} (limite {limit_value})"
        return "Latência elevada"
    if problem_type == "perda_pacotes_elevada":
        if current_value and limit_value:
            return f"Perda {current_value} (limite {limit_value})"
        return "Perda de pacotes elevada"
    if failure_count:
        try:
            count = int(float(failure_count.replace(",", ".")))
        except (TypeError, ValueError):
            count = None
        if count == 1:
            return "Sem resposta — 1 falha consecutiva"
        if count is not None:
            return f"Sem resposta — {count} falhas consecutivas"
        return f"Sem resposta — {failure_count} falhas consecutivas"
    return "Sem resposta ao monitoramento"


def _event_timestamp(event_type: str, data: dict[str, Any]) -> str:
    if event_type == "abertura":
        value = data.get("confirmed_at") or data.get("generated_at")
    elif event_type == "recuperacao":
        value = data.get("recovered_at") or data.get("generated_at")
    else:
        value = data.get("generated_at")
    return _format_datetime_br(value)


def build_teams_payload(
    config: TeamsChannelConfig,
    *,
    subject: str,
    message: str,
    event_type: str,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = dict(context or {})
    presentation = _event_presentation(event_type)

    facts: list[dict[str, str]] = []
    if event_type == "teste_teams":
        fact_items = (
            ("Destino", data.get("group_name") or config.destination_name),
            ("Status", _condition_summary(event_type, data)),
            ("Executado por", data.get("executed_by")),
            ("Hora", _event_timestamp(event_type, data)),
        )
    else:
        condition_label = "Status" if event_type == "recuperacao" else "Motivo"
        fact_items = (
            ("Setor", data.get("sector")),
            ("Computador", data.get("computer_name")),
            ("Host", data.get("host_name")),
            ("IP", data.get("ip_address")),
            (condition_label, _condition_summary(event_type, data)),
            ("Hora", _event_timestamp(event_type, data)),
        )

    for label, value in fact_items:
        text = _compact_text(value, 220)
        if text and text not in {"None", "-"}:
            facts.append({"title": label, "value": text})

    body: list[dict[str, Any]] = [
        {
            "type": "Container",
            "style": presentation["style"],
            "bleed": True,
            "items": [
                {
                    "type": "TextBlock",
                    "text": presentation["label"],
                    "weight": "Bolder",
                    "size": "Medium",
                    "wrap": True,
                }
            ],
        },
        {
            "type": "FactSet",
            "facts": facts,
            "spacing": "Medium",
        },
    ]

    payload = {
        "type": "message",
        "summary": _compact_text(subject, 200),
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.2",
                    "msteams": {"width": "Full"},
                    "body": body,
                },
            }
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > _MAX_PAYLOAD_BYTES:
        raise RuntimeError("O cartão do Teams ultrapassou o limite seguro de tamanho.")
    return payload


def _powershell_executable() -> str | None:
    return shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")


def _effective_transport(config: TeamsChannelConfig) -> str:
    requested = str(config.transport or "auto").strip().lower()
    if requested not in {"auto", "python", "powershell"}:
        requested = "auto"
    if requested == "python":
        return "python"
    if requested == "powershell":
        return "powershell"
    if os.name == "nt" and _powershell_executable():
        return "powershell"
    return "python"


def _send_with_python(
    config: TeamsChannelConfig,
    request: urllib.request.Request,
    context_ssl: ssl.SSLContext,
) -> dict[str, Any]:
    handlers: list[Any] = []
    if config.proxy_url:
        handlers.append(
            urllib.request.ProxyHandler(
                {"http": config.proxy_url, "https": config.proxy_url}
            )
        )
    elif not config.use_system_proxy:
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(urllib.request.HTTPSHandler(context=context_ssl))
    opener = urllib.request.build_opener(*handlers)

    started = time.monotonic()
    with opener.open(request, timeout=config.timeout_seconds) as response:
        status_code = int(getattr(response, "status", response.getcode()))
        response_body = response.read(2048).decode("utf-8", errors="replace").strip()
        if not 200 <= status_code < 300:
            raise TeamsHTTPError(status_code)
        response_id = (
            response.headers.get("x-ms-workflow-run-id")
            or response.headers.get("x-ms-request-id")
            or response.headers.get("request-id")
            or ""
        )
        return {
            "message_id": str(response_id),
            "duration_ms": int((time.monotonic() - started) * 1000),
            "status_code": status_code,
            "response": _compact_text(response_body, 300),
            "transport": "python",
        }


_POWERSHELL_TEAMS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Net.Http
$OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$url = [Environment]::GetEnvironmentVariable('MONITOR_TEAMS_WEBHOOK_URL')
$payload = [Environment]::GetEnvironmentVariable('MONITOR_TEAMS_PAYLOAD')
$timeoutSeconds = [int][Environment]::GetEnvironmentVariable('MONITOR_TEAMS_TIMEOUT')
$verifyTls = [Environment]::GetEnvironmentVariable('MONITOR_TEAMS_TLS_VERIFY') -eq 'true'
$useSystemProxy = [Environment]::GetEnvironmentVariable('MONITOR_TEAMS_USE_SYSTEM_PROXY') -eq 'true'
$proxyUrl = [Environment]::GetEnvironmentVariable('MONITOR_TEAMS_PROXY_URL')
$proxyDefaultCredentials = [Environment]::GetEnvironmentVariable('MONITOR_TEAMS_PROXY_DEFAULT_CREDENTIALS') -eq 'true'

$handler = New-Object System.Net.Http.HttpClientHandler
if (-not $verifyTls) {
    try {
        $handler.ServerCertificateCustomValidationCallback = { param($message, $certificate, $chain, $errors) return $true }
    } catch {
        [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    }
}

if (-not [string]::IsNullOrWhiteSpace($proxyUrl)) {
    $proxy = [System.Net.WebProxy]::new($proxyUrl, $true)
    if ($proxyDefaultCredentials) {
        $proxy.Credentials = [System.Net.CredentialCache]::DefaultNetworkCredentials
    }
    $handler.Proxy = $proxy
    $handler.UseProxy = $true
} elseif ($useSystemProxy) {
    $proxy = [System.Net.WebRequest]::DefaultWebProxy
    if ($null -ne $proxy) {
        if ($proxyDefaultCredentials) {
            $proxy.Credentials = [System.Net.CredentialCache]::DefaultNetworkCredentials
        }
        $handler.Proxy = $proxy
        $handler.UseProxy = $true
    }
} else {
    $handler.UseProxy = $false
}

$client = [System.Net.Http.HttpClient]::new($handler)
$client.Timeout = [TimeSpan]::FromSeconds($timeoutSeconds)
$content = [System.Net.Http.StringContent]::new($payload, [System.Text.Encoding]::UTF8, 'application/json')
$watch = [System.Diagnostics.Stopwatch]::StartNew()
try {
    $response = $client.PostAsync($url, $content).GetAwaiter().GetResult()
    $body = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
    $watch.Stop()
    $status = [int]$response.StatusCode
    [PSCustomObject]@{
        status_code = $status
        duration_ms = [int]$watch.ElapsedMilliseconds
        message_id = ''
        response = [string]$body
    } | ConvertTo-Json -Compress
} finally {
    $content.Dispose()
    $client.Dispose()
    $handler.Dispose()
}
"""


def _send_with_powershell(
    config: TeamsChannelConfig,
    payload_json: str,
) -> dict[str, Any]:
    executable = _powershell_executable()
    if not executable:
        raise RuntimeError(
            "O transporte PowerShell foi solicitado, mas o executável não foi encontrado."
        )

    child_env = os.environ.copy()
    child_env.update(
        {
            "MONITOR_TEAMS_WEBHOOK_URL": config.webhook_url,
            "MONITOR_TEAMS_PAYLOAD": payload_json,
            "MONITOR_TEAMS_TIMEOUT": str(max(30, int(config.timeout_seconds))),
            "MONITOR_TEAMS_TLS_VERIFY": "true" if config.tls_verify else "false",
            "MONITOR_TEAMS_USE_SYSTEM_PROXY": "true" if config.use_system_proxy else "false",
            "MONITOR_TEAMS_PROXY_URL": config.proxy_url,
            "MONITOR_TEAMS_PROXY_DEFAULT_CREDENTIALS": (
                "true" if config.proxy_use_default_credentials else "false"
            ),
        }
    )
    command = [
        executable,
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        _POWERSHELL_TEAMS_SCRIPT,
    ]
    started = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=child_env,
            timeout=config.timeout_seconds + 15,
            check=False,
            creationflags=(
                getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            ),
        )
    except subprocess.TimeoutExpired as exc:
        raise socket.timeout("PowerShell excedeu o tempo limite do Teams.") from exc

    stdout_lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    if completed.returncode != 0:
        detail = _compact_text(completed.stderr or completed.stdout, 500)
        lowered = detail.lower()
        if "timed out" in lowered or "tempo limite" in lowered or "taskcanceled" in lowered:
            raise socket.timeout(detail or "PowerShell excedeu o tempo limite do Teams.")
        raise urllib.error.URLError(detail or "Falha no transporte PowerShell do Teams.")
    if not stdout_lines:
        raise urllib.error.URLError("O transporte PowerShell não retornou confirmação do Workflow.")

    try:
        parsed = json.loads(stdout_lines[-1])
    except json.JSONDecodeError as exc:
        raise urllib.error.URLError(
            _compact_text("Resposta inválida do transporte PowerShell: " + stdout_lines[-1], 500)
        ) from exc

    status_code = int(parsed.get("status_code") or 0)
    if not 200 <= status_code < 300:
        raise TeamsHTTPError(status_code)
    return {
        "message_id": str(parsed.get("message_id") or ""),
        "duration_ms": int(parsed.get("duration_ms") or ((time.monotonic() - started) * 1000)),
        "status_code": status_code,
        "response": _compact_text(parsed.get("response"), 300),
        "transport": "powershell",
    }


def send_teams_message(
    config: TeamsChannelConfig,
    *,
    subject: str,
    message: str,
    event_type: str,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Executa uma única tentativa HTTP pelo transporte configurado.

    Em Windows, o modo ``auto`` usa PowerShell/.NET para aproveitar o proxy do
    sistema e as credenciais integradas do serviço. Em outros ambientes, usa a
    biblioteca padrão do Python. As retentativas continuam na fila persistente.
    """
    if not config.enabled:
        raise RuntimeError("O canal Microsoft Teams está desativado.")
    if not config.complete:
        raise RuntimeError("A configuração do Microsoft Teams está incompleta.")

    payload = build_teams_payload(
        config,
        subject=subject,
        message=message,
        event_type=event_type,
        context=context,
    )
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    data = payload_json.encode("utf-8")
    if len(data) > 28_000:
        raise RuntimeError("O cartão do Teams ultrapassou o limite de 28 KB.")

    transport = _effective_transport(config)
    if transport == "powershell":
        return _send_with_powershell(config, payload_json)

    request = urllib.request.Request(
        config.webhook_url,
        data=data,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": "Monitoramento-PCs/1.0",
        },
        method="POST",
    )
    context_ssl = ssl.create_default_context()
    if not config.tls_verify:
        context_ssl.check_hostname = False
        context_ssl.verify_mode = ssl.CERT_NONE
    return _send_with_python(config, request, context_ssl)

def safe_teams_error(exc: Exception) -> str:
    if isinstance(exc, TeamsHTTPError):
        code = exc.status_code
        if code == 400:
            return "O Teams rejeitou o conteúdo do cartão (HTTP 400). Revise o Workflow e o formato aceito."
        if code in {401, 403}:
            return "O webhook do Teams recusou a autenticação. Gere ou copie novamente a URL do Workflow."
        if code == 404:
            return "O webhook do Teams não foi encontrado. O Workflow pode ter sido removido ou recriado."
        if code == 429:
            return "O Teams limitou temporariamente os envios (HTTP 429). Tente novamente depois."
        return f"O webhook do Teams retornou HTTP {code}."
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 400:
            return "O Teams rejeitou o conteúdo do cartão (HTTP 400). Revise o Workflow e o formato aceito."
        if exc.code in {401, 403}:
            return "O webhook do Teams recusou a autenticação. Gere ou copie novamente a URL do Workflow."
        if exc.code == 404:
            return "O webhook do Teams não foi encontrado. O Workflow pode ter sido removido ou recriado."
        if exc.code == 429:
            return "O Teams limitou temporariamente os envios (HTTP 429). Tente novamente depois."
        return f"O webhook do Teams retornou HTTP {exc.code}."
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "Tempo limite excedido ao enviar a mensagem ao Microsoft Teams."
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        reason_text = str(reason or exc)
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in reason_text.lower():
            return (
                "Tempo limite excedido ao aguardar o Workflow do Teams. "
                "A tentativa permanecerá na fila; verifique também a liberação HTTPS/proxy do servidor."
            )
        return _compact_text(f"Falha de conexão com o webhook do Teams: {reason_text}", 500)
    text = _compact_text(exc or type(exc).__name__, 500)
    return text or type(exc).__name__


def _is_transient_teams_error(exc: Exception) -> bool:
    """Retorna True quando uma nova tentativa pode resolver a falha sem intervenção."""
    if isinstance(exc, TeamsHTTPError):
        return exc.status_code == 429 or 500 <= exc.status_code <= 599
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429 or 500 <= exc.code <= 599
    return isinstance(exc, (urllib.error.URLError, TimeoutError, socket.timeout))


def _queue_retry_delay_seconds(current_attempt: int) -> int:
    index = max(0, min(current_attempt - 1, len(_QUEUE_RETRY_DELAYS_SECONDS) - 1))
    return int(_QUEUE_RETRY_DELAYS_SECONDS[index])


def _access_address(host: Any, ip: Any, mode: Any) -> str:
    normalized = str(mode or "auto").strip().lower()
    host_text = str(host or "").strip()
    ip_text = str(ip or "").strip()
    if normalized == "host":
        return host_text or ip_text
    if normalized == "ip":
        return ip_text or host_text
    return host_text or ip_text


def _format_metric(value: Any, suffix: str = "") -> str:
    if value is None or value == "":
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _compact_text(value, 80)
    text = f"{number:.1f}".rstrip("0").rstrip(".")
    return f"{text}{suffix}"


def deliver_pending_teams_notifications(
    limit: int = 25,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Processa a fila do Teams.

    ``force=True`` ignora o horário de retentativa e é usado somente quando o
    administrador solicita processamento manual. O processamento automático
    continua respeitando o backoff da fila.
    """
    stats: dict[str, Any] = {
        "selected": 0,
        "sent": 0,
        "failed": 0,
        "retrying": 0,
        "busy": 0,
        "pending_total": 0,
        "ready_now": 0,
        "scheduled": 0,
        "next_attempt_at": None,
    }
    if not _delivery_lock.acquire(blocking=False):
        stats["busy"] = 1
        with get_db() as conn:
            stats.update(_teams_queue_state(conn))
        return stats

    try:
        current_time = now_str()
        with get_db() as conn:
            config = get_teams_channel_config(conn)
            schedule_filter = "" if force else (
                "AND (n.proxima_tentativa_em IS NULL OR n.proxima_tentativa_em <= ?)"
            )
            params: list[Any] = []
            if not force:
                params.append(current_time)
            params.append(max(1, int(limit)))
            rows = conn.execute(
                f"""
                SELECT n.id, n.tipo_evento, n.assunto, n.mensagem, n.criado_em,
                       n.tentativa_numero, n.proxima_tentativa_em,
                       i.computador_nome, i.primeira_deteccao_em, i.confirmado_em,
                       i.recuperado_em, i.quantidade_falhas, i.valor_atual, i.valor_limite,
                       r.nome AS regra_nome, r.tipo_problema,
                       g.nome AS grupo_nome,
                       c.ip, c.host, c.modo_acesso, c.categoria, c.setor, c.criticidade
                FROM alerta_notificacoes n
                LEFT JOIN alerta_incidentes i ON i.id = n.incidente_id
                LEFT JOIN alerta_regras r ON r.id = n.regra_id
                LEFT JOIN alerta_grupos_destinatarios g ON g.id = n.grupo_destinatario_id
                LEFT JOIN computadores c ON c.id = i.computador_id
                WHERE n.canal = 'teams'
                  AND n.status = 'pendente'
                  {schedule_filter}
                ORDER BY n.id
                LIMIT ?
                """,
                params,
            ).fetchall()
        stats["selected"] = len(rows)
        if not rows:
            with get_db() as conn:
                stats.update(_teams_queue_state(conn))
            return stats

        transport_name = _effective_transport(config)
        transport_label = "PowerShell/Windows" if transport_name == "powershell" else "Python"

        for row in rows:
            current_attempt = max(1, int(row["tentativa_numero"] or 1))
            try:
                result = send_teams_message(
                    config,
                    subject=row["assunto"],
                    message=row["mensagem"],
                    event_type=row["tipo_evento"],
                    context={
                        "generated_at": row["criado_em"],
                        "problem_type": row["tipo_problema"],
                        "computer_name": row["computador_nome"],
                        "host_name": row["host"],
                        "access_address": _access_address(
                            row["host"], row["ip"], row["modo_acesso"]
                        ),
                        "ip_address": row["ip"],
                        "category": row["categoria"],
                        "sector": row["setor"],
                        "criticality": row["criticidade"],
                        "rule_name": row["regra_nome"],
                        "group_name": row["grupo_nome"],
                        "detected_at": row["primeira_deteccao_em"],
                        "confirmed_at": row["confirmado_em"],
                        "recovered_at": (
                            row["recuperado_em"]
                            if row["tipo_evento"] == "recuperacao"
                            else None
                        ),
                        "failure_count": row["quantidade_falhas"],
                        "current_value_display": _format_metric(
                            row["valor_atual"],
                            "%"
                            if row["tipo_problema"] == "perda_pacotes_elevada"
                            else (
                                " ms"
                                if row["tipo_problema"] == "latencia_elevada"
                                else ""
                            ),
                        ),
                        "limit_value_display": _format_metric(
                            row["valor_limite"],
                            "%"
                            if row["tipo_problema"] == "perda_pacotes_elevada"
                            else (
                                " ms"
                                if row["tipo_problema"] == "latencia_elevada"
                                else ""
                            ),
                        ),
                    },
                )
                timestamp = now_str()
                with get_db() as conn:
                    conn.execute(
                        """
                        UPDATE alerta_notificacoes
                        SET status = 'enviado', erro = NULL, enviado_em = ?,
                            message_id = ?, duracao_ms = ?, ultima_tentativa_em = ?,
                            proxima_tentativa_em = NULL
                        WHERE id = ? AND status = 'pendente'
                        """,
                        (
                            timestamp,
                            result["message_id"] or None,
                            result["duration_ms"],
                            timestamp,
                            row["id"],
                        ),
                    )
                    conn.commit()
                stats["sent"] += 1
            except Exception as exc:
                timestamp = now_str()
                error_message = f"{transport_label}: {safe_teams_error(exc)}"
                can_retry = (
                    _is_transient_teams_error(exc)
                    and current_attempt < _MAX_QUEUE_ATTEMPTS
                )
                with get_db() as conn:
                    if can_retry:
                        next_attempt_number = current_attempt + 1
                        delay_seconds = _queue_retry_delay_seconds(current_attempt)
                        next_attempt_at = (
                            datetime.now() + timedelta(seconds=delay_seconds)
                        ).strftime("%Y-%m-%d %H:%M:%S")
                        conn.execute(
                            """
                            UPDATE alerta_notificacoes
                            SET status = 'pendente', tentativa_numero = ?, erro = ?,
                                ultima_tentativa_em = ?, proxima_tentativa_em = ?
                            WHERE id = ? AND status = 'pendente'
                            """,
                            (
                                next_attempt_number,
                                f"{error_message} Nova tentativa automática agendada.",
                                timestamp,
                                next_attempt_at,
                                row["id"],
                            ),
                        )
                        stats["retrying"] += 1
                    else:
                        conn.execute(
                            """
                            UPDATE alerta_notificacoes
                            SET status = 'falha', erro = ?, ultima_tentativa_em = ?,
                                proxima_tentativa_em = NULL
                            WHERE id = ? AND status = 'pendente'
                            """,
                            (error_message, timestamp, row["id"]),
                        )
                        stats["failed"] += 1
                    conn.commit()

        with get_db() as conn:
            stats.update(_teams_queue_state(conn))
        return stats
    finally:
        _delivery_lock.release()

