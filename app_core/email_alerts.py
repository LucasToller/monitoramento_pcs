from __future__ import annotations

import html
import json
import smtplib
import ssl
import threading
import time
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr
from typing import Any, Iterable

from app_core import config as env_config
from app_core.database import get_db
from app_core.utils import now_str

_ALLOWED_SECURITY = {"none", "starttls", "ssl"}
_delivery_lock = threading.Lock()


def _is_gmail_smtp_host(host: str) -> bool:
    normalized = str(host or "").strip().lower().rstrip(".")
    return normalized in {"smtp.gmail.com", "smtp.googlemail.com"}


def _runtime_smtp_password(host: str) -> str:
    """Lê a senha SMTP atual sem persistir ou expor o segredo.

    O Gmail apresenta senhas de app em grupos de quatro caracteres. Espaços
    copiados junto com esse código não fazem parte da credencial e precisam ser
    removidos antes do LOGIN SMTP. Para outros servidores, espaços internos são
    preservados porque podem fazer parte de uma senha comum.
    """
    raw_password = env_config.runtime_env_value(
        "SMTP_PASSWORD",
        env_config.SMTP_PASSWORD,
        prefer_file=True,
    )
    password = str(raw_password or "").strip()
    if _is_gmail_smtp_host(host):
        password = "".join(password.split())
    return password


@dataclass(frozen=True)
class EmailChannelConfig:
    enabled: bool
    host: str
    port: int
    security: str
    username: str
    password: str
    sender_email: str
    sender_name: str
    reply_to: str
    subject_prefix: str
    timeout_seconds: float
    tls_verify: bool
    source: str

    @property
    def password_configured(self) -> bool:
        return bool(self.password)

    @property
    def authentication_required(self) -> bool:
        return bool(self.username)

    @property
    def complete(self) -> bool:
        if not self.host or not self.sender_email or self.port <= 0:
            return False
        if self.security not in _ALLOWED_SECURITY:
            return False
        if self.authentication_required and not self.password_configured:
            return False
        return is_valid_email(self.sender_email) and (not self.reply_to or is_valid_email(self.reply_to))


def is_valid_email(value: str) -> bool:
    text = str(value or "").strip()
    if not text or len(text) > 254 or any(character in text for character in "\r\n"):
        return False
    _display_name, address = parseaddr(text)
    if address != text or "@" not in address:
        return False
    local, domain = address.rsplit("@", 1)
    return bool(local and domain and "." in domain and " " not in address)


def normalize_email_list(values: str | Iterable[Any]) -> list[str]:
    if isinstance(values, str):
        raw_values = values.replace(";", ",").replace("\n", ",").split(",")
    else:
        raw_values = list(values)

    result: list[str] = []
    seen: set[str] = set()
    for raw in raw_values:
        address = str(raw or "").strip()
        key = address.casefold()
        if not address or key in seen:
            continue
        if not is_valid_email(address):
            raise ValueError(f"Endereço de e-mail inválido: {address}")
        seen.add(key)
        result.append(address)
    return result


def encode_email_list(values: str | Iterable[Any]) -> str:
    return json.dumps(normalize_email_list(values), ensure_ascii=False)


def decode_email_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        raw_values = list(value)
    else:
        text = str(value or "").strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            raw_values = parsed if isinstance(parsed, list) else [text]
        except (TypeError, ValueError, json.JSONDecodeError):
            raw_values = text.replace(";", ",").split(",")

    result: list[str] = []
    seen: set[str] = set()
    for raw in raw_values:
        address = str(raw or "").strip()
        key = address.casefold()
        if not address or key in seen or not is_valid_email(address):
            continue
        seen.add(key)
        result.append(address)
    return result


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


def get_email_channel_config(conn) -> EmailChannelConfig:
    """Retorna a configuração SMTP efetiva.

    Valores presentes no `.env` do projeto têm prioridade sobre o SQLite. Isso
    permite usar o mesmo banco em casa e na empresa sem reaproveitar host,
    remetente ou autenticação do outro ambiente. A interface continua salvando
    uma configuração de contingência no banco para instalações sem essas chaves.
    """
    row = conn.execute("SELECT * FROM alerta_email_configuracao WHERE id = 1").fetchone()
    file_values = env_config.read_env_file()
    env_keys = {
        "SMTP_ENABLED",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_SECURITY",
        "SMTP_USERNAME",
        "SMTP_FROM_EMAIL",
        "SMTP_FROM_NAME",
        "SMTP_REPLY_TO",
        "SMTP_SUBJECT_PREFIX",
        "SMTP_TIMEOUT_SECONDS",
        "SMTP_TLS_VERIFY",
    }

    def effective(env_key: str, row_key: str, default: Any) -> Any:
        if env_key in file_values:
            return file_values[env_key]
        return _row_value(row, row_key, default)

    security = str(effective("SMTP_SECURITY", "seguranca", env_config.SMTP_SECURITY) or "starttls").strip().lower()
    if security not in _ALLOWED_SECURITY:
        security = "starttls"
    host = str(effective("SMTP_HOST", "host", env_config.SMTP_HOST) or "").strip()
    try:
        port = int(effective("SMTP_PORT", "porta", env_config.SMTP_PORT) or 587)
    except (TypeError, ValueError):
        port = 587
    try:
        timeout_seconds = float(
            str(effective("SMTP_TIMEOUT_SECONDS", "timeout_segundos", env_config.SMTP_TIMEOUT_SECONDS) or 15)
            .strip()
            .replace(",", ".")
        )
    except (TypeError, ValueError):
        timeout_seconds = 15.0

    has_env_override = any(key in file_values for key in env_keys)
    if has_env_override:
        source = ".env (prioridade)"
    elif row is not None:
        source = "banco"
    else:
        source = ".env"

    return EmailChannelConfig(
        enabled=_as_bool(
            effective("SMTP_ENABLED", "ativo", env_config.SMTP_ENABLED),
            env_config.SMTP_ENABLED,
        ),
        host=host,
        port=max(1, min(65535, port)),
        security=security,
        username=str(effective("SMTP_USERNAME", "usuario", env_config.SMTP_USERNAME) or "").strip(),
        password=_runtime_smtp_password(host),
        sender_email=str(
            effective("SMTP_FROM_EMAIL", "remetente_email", env_config.SMTP_FROM_EMAIL) or ""
        ).strip(),
        sender_name=str(
            effective("SMTP_FROM_NAME", "remetente_nome", env_config.SMTP_FROM_NAME) or ""
        ).strip(),
        reply_to=str(effective("SMTP_REPLY_TO", "responder_para", env_config.SMTP_REPLY_TO) or "").strip(),
        subject_prefix=str(
            effective("SMTP_SUBJECT_PREFIX", "prefixo_assunto", env_config.SMTP_SUBJECT_PREFIX) or ""
        ).strip(),
        timeout_seconds=max(1.0, timeout_seconds),
        tls_verify=_as_bool(
            effective("SMTP_TLS_VERIFY", "verificar_tls", env_config.SMTP_TLS_VERIFY),
            env_config.SMTP_TLS_VERIFY,
        ),
        source=source,
    )


def build_email_channel_view(conn) -> dict[str, Any]:
    config = get_email_channel_config(conn)
    last_attempt = conn.execute(
        """
        SELECT status, erro, criado_em, enviado_em
        FROM alerta_notificacoes
        WHERE canal = 'email'
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    pending = conn.execute(
        "SELECT COUNT(*) FROM alerta_notificacoes WHERE canal = 'email' AND status = 'pendente'"
    ).fetchone()[0]
    recipients = conn.execute(
        """
        SELECT emails_para, emails_cc
        FROM alerta_grupos_destinatarios
        WHERE ativo = 1
        """
    ).fetchall()
    recipient_count = sum(
        len(decode_email_list(row["emails_para"])) + len(decode_email_list(row["emails_cc"]))
        for row in recipients
    )
    return {
        "config": config,
        "configured": config.complete,
        "ready": config.enabled and config.complete,
        "password_configured": config.password_configured,
        "authentication_required": config.authentication_required,
        "last_attempt": dict(last_attempt) if last_attempt else None,
        "pending": int(pending or 0),
        "recipient_count": recipient_count,
    }


def validate_email_config_form(form) -> tuple[dict[str, Any], dict[str, str]]:
    cleaned: dict[str, Any] = {}
    errors: dict[str, str] = {}

    cleaned["ativo"] = 1 if form.get("ativo") == "on" else 0
    cleaned["host"] = str(form.get("host") or "").strip()
    if not cleaned["host"]:
        errors["host"] = "Informe o host ou IP do servidor SMTP."
    elif len(cleaned["host"]) > 255 or any(character in cleaned["host"] for character in "\r\n"):
        errors["host"] = "Informe um host SMTP válido."

    try:
        cleaned["porta"] = int(str(form.get("porta") or "").strip())
    except ValueError:
        cleaned["porta"] = 0
    if not 1 <= cleaned["porta"] <= 65535:
        errors["porta"] = "Informe uma porta entre 1 e 65535."

    cleaned["seguranca"] = str(form.get("seguranca") or "").strip().lower()
    if cleaned["seguranca"] not in _ALLOWED_SECURITY:
        errors["seguranca"] = "Selecione uma segurança SMTP válida."

    cleaned["usuario"] = str(form.get("usuario") or "").strip()
    if len(cleaned["usuario"]) > 255 or any(character in cleaned["usuario"] for character in "\r\n"):
        errors["usuario"] = "Informe um usuário SMTP válido."

    cleaned["remetente_email"] = str(form.get("remetente_email") or "").strip()
    if not is_valid_email(cleaned["remetente_email"]):
        errors["remetente_email"] = "Informe um e-mail de remetente válido."

    cleaned["remetente_nome"] = str(form.get("remetente_nome") or "").strip()
    if not cleaned["remetente_nome"]:
        errors["remetente_nome"] = "Informe o nome do remetente."
    elif len(cleaned["remetente_nome"]) > 120 or any(character in cleaned["remetente_nome"] for character in "\r\n"):
        errors["remetente_nome"] = "Use no máximo 120 caracteres."

    cleaned["responder_para"] = str(form.get("responder_para") or "").strip()
    if cleaned["responder_para"] and not is_valid_email(cleaned["responder_para"]):
        errors["responder_para"] = "Informe um e-mail de resposta válido."

    cleaned["prefixo_assunto"] = str(form.get("prefixo_assunto") or "").strip()
    if len(cleaned["prefixo_assunto"]) > 80 or any(character in cleaned["prefixo_assunto"] for character in "\r\n"):
        errors["prefixo_assunto"] = "Use no máximo 80 caracteres."

    try:
        cleaned["timeout_segundos"] = float(str(form.get("timeout_segundos") or "").replace(",", "."))
    except ValueError:
        cleaned["timeout_segundos"] = 0
    if not 1 <= cleaned["timeout_segundos"] <= 120:
        errors["timeout_segundos"] = "Informe um timeout entre 1 e 120 segundos."

    cleaned["verificar_tls"] = 1 if form.get("verificar_tls") == "on" else 0

    if cleaned["usuario"] and not env_config.SMTP_PASSWORD:
        errors["usuario"] = "O usuário exige que SMTP_PASSWORD esteja configurado no arquivo .env."

    return cleaned, errors


def save_email_channel_config(conn, values: dict[str, Any], user_id: int | None) -> None:
    timestamp = now_str()
    conn.execute(
        """
        INSERT INTO alerta_email_configuracao (
            id, ativo, host, porta, seguranca, usuario, remetente_email,
            remetente_nome, responder_para, prefixo_assunto, timeout_segundos,
            verificar_tls, atualizado_em, atualizado_por
        ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            ativo = excluded.ativo,
            host = excluded.host,
            porta = excluded.porta,
            seguranca = excluded.seguranca,
            usuario = excluded.usuario,
            remetente_email = excluded.remetente_email,
            remetente_nome = excluded.remetente_nome,
            responder_para = excluded.responder_para,
            prefixo_assunto = excluded.prefixo_assunto,
            timeout_segundos = excluded.timeout_segundos,
            verificar_tls = excluded.verificar_tls,
            atualizado_em = excluded.atualizado_em,
            atualizado_por = excluded.atualizado_por
        """,
        (
            values["ativo"],
            values["host"],
            values["porta"],
            values["seguranca"],
            values["usuario"],
            values["remetente_email"],
            values["remetente_nome"],
            values["responder_para"],
            values["prefixo_assunto"],
            values["timeout_segundos"],
            values["verificar_tls"],
            timestamp,
            user_id,
        ),
    )


def _ssl_context(verify: bool) -> ssl.SSLContext:
    if verify:
        return ssl.create_default_context()
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _safe_html_value(value: Any, fallback: str = "—") -> str:
    text = str(value or "").strip()
    return html.escape(text or fallback)


def _event_presentation(event_type: str) -> dict[str, str]:
    key = str(event_type or "alerta").strip().lower()
    return {
        "abertura": {
            "label": "ALERTA ATIVO",
            "title": "Falha confirmada pelo monitoramento",
            "accent": "#dc2626",
            "soft": "#fef2f2",
            "text": "#991b1b",
        },
        "reenvio": {
            "label": "ALERTA PERSISTENTE",
            "title": "A condição continua fora do esperado",
            "accent": "#d97706",
            "soft": "#fffbeb",
            "text": "#92400e",
        },
        "recuperacao": {
            "label": "RECUPERADO",
            "title": "O computador voltou à condição normal",
            "accent": "#16a34a",
            "soft": "#f0fdf4",
            "text": "#166534",
        },
        "teste_smtp": {
            "label": "TESTE SMTP",
            "title": "Canal de e-mail validado",
            "accent": "#2563eb",
            "soft": "#eff6ff",
            "text": "#1d4ed8",
        },
    }.get(
        key,
        {
            "label": key.replace("_", " ").upper() or "ALERTA",
            "title": "Notificação do sistema de monitoramento",
            "accent": "#475569",
            "soft": "#f8fafc",
            "text": "#334155",
        },
    )


def _format_metric(value: Any, suffix: str = "") -> str:
    if value is None or value == "":
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    formatted = f"{number:.1f}".replace(".", ",")
    if formatted.endswith(",0"):
        formatted = formatted[:-2]
    return f"{formatted}{suffix}"


def _email_access_address(host: Any, ip: Any, access_mode: Any) -> str:
    host_value = str(host or "").strip()
    ip_value = str(ip or "").strip()
    mode = str(access_mode or "auto").strip().lower()
    if mode == "ip":
        return ip_value
    if mode == "host":
        return host_value
    return host_value or ip_value


def _build_alert_email_html(
    *,
    text_body: str,
    event_type: str,
    context: dict[str, Any] | None,
) -> str:
    data = dict(context or {})
    visual = _event_presentation(event_type)
    generated_at = data.get("generated_at") or now_str()
    computer_name = data.get("computer_name") or ("Canal SMTP" if event_type == "teste_smtp" else "Não informado")
    criticality = data.get("criticality") or ("Validação" if event_type == "teste_smtp" else "Não informada")
    rule_name = data.get("rule_name") or ("Teste de envio" if event_type == "teste_smtp" else "Não informada")
    status_label = data.get("status_label") or visual["label"]

    summary_cards = [
        ("Estado", status_label),
        ("Computador", computer_name),
        ("Criticidade", criticality),
        ("Gerado em", generated_at),
    ]
    summary_html = "".join(
        """
        <td class="summary-cell" width="25%%" valign="top" style="padding:0 5px 0 0;">
          <table role="presentation" width="100%%" cellspacing="0" cellpadding="0" style="border-collapse:separate;background:#ffffff;border:1px solid #d8dee8;">
            <tr><td style="padding:11px 12px;color:#64748b;font-size:11px;text-transform:uppercase;letter-spacing:.04em;">%s</td></tr>
            <tr><td style="padding:0 12px 12px;color:#172033;font-size:15px;font-weight:700;line-height:1.3;word-break:break-word;">%s</td></tr>
          </table>
        </td>
        """ % (_safe_html_value(label), _safe_html_value(value))
        for label, value in summary_cards
    )

    detail_rows: list[tuple[str, str]] = []
    possible_rows = [
        ("Computador", data.get("computer_name")),
        ("Host / Nome do PC", data.get("host_name")),
        ("Endereço de acesso", data.get("access_address")),
        ("IP", data.get("ip_address")),
        ("Categoria", data.get("category")),
        ("Setor / Local", data.get("sector")),
        ("Criticidade", data.get("criticality")),
        ("Regra aplicada", rule_name),
        ("Primeira detecção", data.get("detected_at")),
        ("Confirmação", data.get("confirmed_at")),
        ("Recuperação", data.get("recovered_at")),
        ("Falhas consecutivas", data.get("failure_count")),
        ("Valor atual", data.get("current_value_display")),
        ("Limite configurado", data.get("limit_value_display")),
        ("Servidor SMTP", data.get("smtp_server")),
        ("Segurança", data.get("smtp_security")),
        ("Executado por", data.get("executed_by")),
    ]
    for label, value in possible_rows:
        if value is not None and str(value).strip():
            detail_rows.append((label, str(value)))

    detail_html = "".join(
        """
        <tr>
          <td class="detail-label" width="34%%" valign="top" style="padding:10px 12px;border-bottom:1px solid #e5e7eb;background:#f8fafc;color:#475569;font-size:12px;font-weight:700;">%s</td>
          <td class="detail-value" valign="top" style="padding:10px 12px;border-bottom:1px solid #e5e7eb;color:#172033;font-size:13px;line-height:1.4;word-break:break-word;overflow-wrap:anywhere;">%s</td>
        </tr>
        """ % (_safe_html_value(label), _safe_html_value(value))
        for label, value in detail_rows
    )
    if not detail_html:
        detail_html = """
        <tr><td style="padding:14px;color:#64748b;font-size:13px;">Nenhum detalhe adicional disponível.</td></tr>
        """

    body_html = html.escape(str(text_body or "").strip()).replace("\n", "<br>")
    org_label = env_config.ORG_LABEL or "TI"

    return """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style type="text/css">
  @media only screen and (max-width:640px) {
    .email-outer-padding { padding:12px 6px !important; }
    .email-shell { width:100%% !important; max-width:100%% !important; }
    .header-primary, .header-secondary { display:block !important; width:100%% !important; box-sizing:border-box !important; text-align:left !important; }
    .header-primary { padding:16px 16px 8px !important; }
    .header-secondary { padding:0 16px 16px !important; }
    .summary-cell { display:block !important; width:100%% !important; box-sizing:border-box !important; padding:0 0 8px !important; }
    .detail-label, .detail-value { display:block !important; width:100%% !important; box-sizing:border-box !important; }
    .detail-label { border-bottom:0 !important; padding-bottom:4px !important; }
    .detail-value { padding-top:4px !important; }
  }
</style>
</head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:Arial,Helvetica,sans-serif;color:#172033;">
<table role="presentation" width="100%%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;background:#f3f4f6;">
  <tr>
    <td class="email-outer-padding" align="center" style="padding:24px 12px;">
      <table class="email-shell" role="presentation" width="860" cellspacing="0" cellpadding="0" style="width:100%%;max-width:860px;border-collapse:collapse;">
        <tr>
          <td style="padding:0 0 12px;">
            <table role="presentation" width="100%%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;background:#ffffff;border:1px solid #d8dee8;">
              <tr>
                <td class="header-primary" valign="top" style="padding:20px 22px;">
                  <div style="color:#172033;font-size:22px;font-weight:700;line-height:1.2;">%s</div>
                  <div style="margin-top:7px;color:#64748b;font-size:12px;">Central de alertas e disponibilidade</div>
                </td>
                <td class="header-secondary" valign="top" align="right" style="padding:20px 22px;">
                  <div style="color:#172033;font-size:14px;font-weight:700;">%s</div>
                  <div style="margin-top:7px;color:#64748b;font-size:11px;">Notificação automática</div>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:0 0 12px;">
            <table role="presentation" width="100%%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;background:%s;border-left:6px solid %s;">
              <tr>
                <td style="padding:15px 18px;">
                  <div style="color:%s;font-size:11px;font-weight:700;letter-spacing:.06em;">%s</div>
                  <div style="margin-top:5px;color:#172033;font-size:18px;font-weight:700;line-height:1.3;">%s</div>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:0 0 12px;">
            <table role="presentation" width="100%%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;table-layout:fixed;">
              <tr>%s</tr>
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:0 0 12px;">
            <table role="presentation" width="100%%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;background:#ffffff;border:1px solid #d8dee8;">
              <tr><td style="padding:13px 16px;background:#111827;color:#ffffff;font-size:13px;font-weight:700;">Resumo do evento</td></tr>
              <tr><td style="padding:18px 16px;color:#172033;font-size:14px;line-height:1.55;">%s</td></tr>
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:0 0 12px;">
            <table role="presentation" width="100%%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;background:#ffffff;border:1px solid #d8dee8;">
              <tr><td colspan="2" style="padding:13px 16px;background:#111827;color:#ffffff;font-size:13px;font-weight:700;">Detalhes do monitoramento</td></tr>
              %s
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:13px 16px;background:#e9eef5;border:1px solid #d8dee8;color:#64748b;font-size:11px;line-height:1.45;">
            Mensagem automática gerada pelo sistema de monitoramento. Consulte a tela de Alertas para o histórico completo, regras aplicadas e tentativas de envio.
          </td>
        </tr>
      </table>
    </td>
  </tr>
</table>
</body>
</html>""" % (
        html.escape(env_config.APP_TITLE),
        html.escape(org_label),
        visual["soft"],
        visual["accent"],
        visual["text"],
        html.escape(visual["label"]),
        html.escape(visual["title"]),
        summary_html,
        body_html or "—",
        detail_html,
    )


def _build_message(
    config: EmailChannelConfig,
    *,
    to_addresses: list[str],
    cc_addresses: list[str],
    subject: str,
    text_body: str,
    event_type: str = "alerta",
    context: dict[str, Any] | None = None,
) -> EmailMessage:
    message = EmailMessage()
    sender_name = config.sender_name or env_config.APP_TITLE
    message["From"] = formataddr((sender_name, config.sender_email))
    message["To"] = ", ".join(to_addresses)
    if cc_addresses:
        message["Cc"] = ", ".join(cc_addresses)
    if config.reply_to:
        message["Reply-To"] = config.reply_to
    prefix = config.subject_prefix.strip()
    message["Subject"] = f"{prefix} {subject}".strip()
    message["Message-ID"] = make_msgid(domain=config.sender_email.rsplit("@", 1)[-1])
    message.set_content(text_body)
    message.add_alternative(
        _build_alert_email_html(text_body=text_body, event_type=event_type, context=context),
        subtype="html",
    )
    return message


def send_email_message(
    config: EmailChannelConfig,
    *,
    to_addresses: list[str],
    cc_addresses: list[str] | None,
    subject: str,
    text_body: str,
    event_type: str = "alerta",
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not config.enabled:
        raise RuntimeError("O canal SMTP está desativado.")
    if not config.complete:
        raise RuntimeError("A configuração SMTP está incompleta.")

    to_list = normalize_email_list(to_addresses)
    cc_list = normalize_email_list(cc_addresses or [])
    if not to_list and not cc_list:
        raise ValueError("Nenhum destinatário de e-mail foi informado.")

    message = _build_message(
        config,
        to_addresses=to_list,
        cc_addresses=cc_list,
        subject=subject,
        text_body=text_body,
        event_type=event_type,
        context=context,
    )
    all_recipients = [*to_list, *cc_list]
    started = time.monotonic()
    ssl_context = _ssl_context(config.tls_verify)

    smtp = None
    try:
        if config.security == "ssl":
            smtp = smtplib.SMTP_SSL(
                config.host,
                config.port,
                timeout=config.timeout_seconds,
                context=ssl_context,
            )
        else:
            smtp = smtplib.SMTP(config.host, config.port, timeout=config.timeout_seconds)
            smtp.ehlo()
            if config.security == "starttls":
                smtp.starttls(context=ssl_context)
                smtp.ehlo()

        if config.username:
            smtp.login(config.username, config.password)

        refused = smtp.send_message(message, to_addrs=all_recipients)
        if len(refused) == len(all_recipients):
            raise RuntimeError("O servidor SMTP recusou todos os destinatários.")
        return {
            "message_id": str(message.get("Message-ID") or ""),
            "duration_ms": int((time.monotonic() - started) * 1000),
            "refused": {str(key): str(value) for key, value in refused.items()},
            "accepted": len(all_recipients) - len(refused),
        }
    finally:
        if smtp is not None:
            try:
                smtp.quit()
            except Exception:
                try:
                    smtp.close()
                except Exception:
                    pass


def safe_smtp_error(exc: Exception, config: EmailChannelConfig | None = None) -> str:
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        if config is not None and _is_gmail_smtp_host(config.host):
            return (
                "Falha de autenticação no Gmail. Use a senha de app de 16 caracteres da mesma conta "
                "informada em SMTP_USERNAME. O sistema já remove espaços copiados junto com a senha."
            )
        return "Falha de autenticação no servidor SMTP. Revise SMTP_USERNAME e SMTP_PASSWORD."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "O servidor SMTP recusou os destinatários informados."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "O servidor SMTP recusou o remetente configurado."
    if isinstance(exc, smtplib.SMTPConnectError):
        return "O servidor SMTP recusou a conexão."
    if isinstance(exc, TimeoutError):
        return "Tempo limite excedido ao conectar ao servidor SMTP."
    text = str(exc or type(exc).__name__).replace("\r", " ").replace("\n", " ").strip()
    return text[:500] or type(exc).__name__


def deliver_pending_email_notifications(limit: int = 25) -> dict[str, int]:
    stats = {"selected": 0, "sent": 0, "failed": 0}
    if not _delivery_lock.acquire(blocking=False):
        return stats
    try:
        with get_db() as conn:
            config = get_email_channel_config(conn)
            rows = conn.execute(
                """
                SELECT n.id, n.tipo_evento, n.assunto, n.mensagem,
                       n.destinatarios_para, n.destinatarios_cc, n.criado_em,
                       i.computador_nome, i.estado AS incidente_estado,
                       i.primeira_deteccao_em, i.confirmado_em, i.recuperado_em,
                       i.quantidade_falhas, i.valor_atual, i.valor_limite,
                       r.nome AS regra_nome, r.tipo_problema,
                       c.ip, c.host, c.modo_acesso, c.categoria, c.setor, c.criticidade
                FROM alerta_notificacoes n
                LEFT JOIN alerta_incidentes i ON i.id = n.incidente_id
                LEFT JOIN alerta_regras r ON r.id = n.regra_id
                LEFT JOIN computadores c ON c.id = i.computador_id
                WHERE n.canal = 'email' AND n.status = 'pendente'
                ORDER BY n.id
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        stats["selected"] = len(rows)
        if not rows:
            return stats

        for row in rows:
            try:
                result = send_email_message(
                    config,
                    to_addresses=decode_email_list(row["destinatarios_para"]),
                    cc_addresses=decode_email_list(row["destinatarios_cc"]),
                    subject=row["assunto"],
                    text_body=row["mensagem"],
                    event_type=row["tipo_evento"],
                    context={
                        "generated_at": row["criado_em"],
                        "computer_name": row["computador_nome"],
                        "host_name": row["host"],
                        "access_address": _email_access_address(
                            row["host"], row["ip"], row["modo_acesso"]
                        ),
                        "ip_address": row["ip"],
                        "category": row["categoria"],
                        "sector": row["setor"],
                        "criticality": row["criticidade"],
                        "rule_name": row["regra_nome"],
                        "status_label": _event_presentation(row["tipo_evento"])["label"],
                        "detected_at": row["primeira_deteccao_em"],
                        "confirmed_at": row["confirmado_em"],
                        "recovered_at": (
                            row["recuperado_em"] if row["tipo_evento"] == "recuperacao" else None
                        ),
                        "failure_count": row["quantidade_falhas"],
                        "current_value_display": _format_metric(
                            row["valor_atual"],
                            "%" if row["tipo_problema"] == "perda_pacotes_elevada" else (
                                " ms" if row["tipo_problema"] == "latencia_elevada" else ""
                            ),
                        ),
                        "limit_value_display": _format_metric(
                            row["valor_limite"],
                            "%" if row["tipo_problema"] == "perda_pacotes_elevada" else (
                                " ms" if row["tipo_problema"] == "latencia_elevada" else ""
                            ),
                        ),
                    },
                )
                refused_text = ""
                if result["refused"]:
                    refused_text = "Destinatários recusados: " + ", ".join(result["refused"].keys())
                with get_db() as conn:
                    conn.execute(
                        """
                        UPDATE alerta_notificacoes
                        SET status = 'enviado', erro = ?, enviado_em = ?,
                            message_id = ?, duracao_ms = ?
                        WHERE id = ? AND status = 'pendente'
                        """,
                        (
                            refused_text or None,
                            now_str(),
                            result["message_id"],
                            result["duration_ms"],
                            row["id"],
                        ),
                    )
                    conn.commit()
                stats["sent"] += 1
            except Exception as exc:
                with get_db() as conn:
                    conn.execute(
                        """
                        UPDATE alerta_notificacoes
                        SET status = 'falha', erro = ?
                        WHERE id = ? AND status = 'pendente'
                        """,
                        (safe_smtp_error(exc, config), row["id"]),
                    )
                    conn.commit()
                stats["failed"] += 1
        return stats
    finally:
        _delivery_lock.release()