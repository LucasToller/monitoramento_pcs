"""Padronização e validação dos dados de computadores e do Inventário TI.

Este módulo não acessa o banco. Ele centraliza limites, domínios, normalizações e
validações para que cadastro, edição, importação e auditoria usem as mesmas regras.
"""

from __future__ import annotations

import ipaddress
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping


COMPUTER_FIELD_LIMITS: dict[str, int] = {
    "nome": 80,
    "host": 64,
    "ip": 15,
    "setor": 60,
    "celula": 80,
    "sistema_operacional": 120,
    "tipo_dispositivo": 40,
    "responsavel": 80,
    "observacao": 500,
    "usuario_logado": 120,
    "usuario_nome_completo": 160,
    "fabricante": 120,
    "modelo": 160,
    "numero_serie": 120,
    "mac": 120,
    "velocidade_rede": 120,
    "placa_rede": 240,
    "versao_so": 120,
    "data_instalacao_so": 160,
    "ultimo_boot": 160,
    "tempo_inicializacao": 120,
    "tempo_total_ligado": 120,
    "processador": 240,
    "placa_video": 300,
    "qtd_monitores": 20,
    "monitores": 300,
    "total_gb_ram": 80,
    "tipo_armazenamento": 160,
    "disco_c_total_gb": 80,
    "disco_c_livre_gb": 80,
}

CATEGORIES = ("Produção", "Administrativo", "Outro")
ACCESS_MODES = ("auto", "host", "ip")
CRITICALITIES = ("Baixa", "Normal", "Alta", "Crítica")
DEVICE_TYPES = ("Desktop", "Notebook / Laptop", "Mini PC", "PC industrial", "Outro", "Não informado")
OPERATING_SYSTEMS = (
    "",
    "Windows 98",
    "Windows XP",
    "Windows Vista",
    "Windows 7",
    "Windows 10",
    "Windows 11",
    "Outro",
)

TECHNICAL_INVENTORY_FIELDS = (
    "usuario_logado",
    "usuario_nome_completo",
    "fabricante",
    "modelo",
    "numero_serie",
    "mac",
    "velocidade_rede",
    "placa_rede",
    "versao_so",
    "data_instalacao_so",
    "ultimo_boot",
    "tempo_inicializacao",
    "tempo_total_ligado",
    "processador",
    "placa_video",
    "qtd_monitores",
    "monitores",
    "total_gb_ram",
    "tipo_armazenamento",
    "disco_c_total_gb",
    "disco_c_livre_gb",
)

FORM_TECHNICAL_INVENTORY_FIELDS = tuple(
    field
    for field in TECHNICAL_INVENTORY_FIELDS
    if field not in {"tempo_inicializacao", "tempo_total_ligado", "qtd_monitores"}
)

PLACEHOLDER_VALUES = {
    "none",
    "nan",
    "null",
    "n/a",
    "n.d.",
    "n/d",
    "nd",
    "não informado",
    "nao informado",
    "não identificado",
    "nao identificado",
}

HOST_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
MAC_HEX_PATTERN = re.compile(r"^[0-9A-Fa-f]{12}$")
SPACE_PATTERN = re.compile(r"\s+")

FIELD_LABELS = {
    "nome": "Nome de exibição",
    "host": "Host/Nome do PC",
    "ip": "IP",
    "setor": "Setor",
    "categoria": "Categoria",
    "celula": "Célula/Local",
    "modo_acesso": "Método de acesso",
    "porta_vnc": "Porta UltraVNC",
    "sistema_operacional": "Sistema operacional",
    "tipo_dispositivo": "Tipo de dispositivo",
    "criticidade": "Criticidade",
    "responsavel": "Responsável",
    "observacao": "Observação",
    "usuario_logado": "Usuário logado",
    "usuario_nome_completo": "Nome do usuário",
    "fabricante": "Fabricante",
    "modelo": "Modelo",
    "numero_serie": "Número de série",
    "mac": "MAC",
    "velocidade_rede": "Velocidade de rede",
    "placa_rede": "Placa de rede",
    "versao_so": "Versão do SO",
    "data_instalacao_so": "Instalação do SO",
    "ultimo_boot": "Último boot",
    "tempo_inicializacao": "Tempo de inicialização",
    "tempo_total_ligado": "Tempo total ligado",
    "processador": "Processador",
    "placa_video": "Placa de vídeo",
    "qtd_monitores": "Quantidade de monitores",
    "monitores": "Monitores",
    "total_gb_ram": "RAM total",
    "tipo_armazenamento": "Tipo de armazenamento",
    "disco_c_total_gb": "Disco C total",
    "disco_c_livre_gb": "Disco C livre",
}


def clean_text(value: Any, *, collapse_spaces: bool = True) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if text.casefold() in PLACEHOLDER_VALUES:
        return ""
    return SPACE_PATTERN.sub(" ", text) if collapse_spaces else text



def clean_multiline_text(value: Any) -> str:
    text = clean_text(value, collapse_spaces=False)
    if not text:
        return ""
    lines = [SPACE_PATTERN.sub(" ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def normalize_host(value: Any) -> str:
    return re.sub(r"\s+", "", clean_text(value, collapse_spaces=False)).upper()


def normalize_ipv4(value: Any) -> str:
    text = clean_text(value, collapse_spaces=False)
    if not text:
        return ""
    try:
        return str(ipaddress.IPv4Address(text))
    except ipaddress.AddressValueError:
        return text


def is_valid_ipv4(value: Any) -> bool:
    text = clean_text(value, collapse_spaces=False)
    if not text:
        return False
    try:
        ipaddress.IPv4Address(text)
        return True
    except ipaddress.AddressValueError:
        return False


def normalize_mac(value: Any) -> str:
    text = clean_text(value)
    if not text:
        return ""
    compact = re.sub(r"[^0-9A-Fa-f]", "", text)
    if MAC_HEX_PATTERN.fullmatch(compact):
        compact = compact.upper()
        return "-".join(compact[index : index + 2] for index in range(0, 12, 2))
    return text.upper()


def is_valid_mac(value: Any) -> bool:
    text = clean_text(value)
    if not text:
        return True
    compact = re.sub(r"[^0-9A-Fa-f]", "", text)
    return bool(MAC_HEX_PATTERN.fullmatch(compact))


def normalize_decimal_gb(value: Any) -> str:
    text = clean_text(value)
    if not text:
        return ""
    candidate = text.casefold().replace("gib", "").replace("gb", "").strip().replace(",", ".")
    try:
        number = Decimal(candidate)
    except InvalidOperation:
        return text
    if not number.is_finite() or number < 0:
        return text
    normalized = format(number.quantize(Decimal("0.01")), "f").rstrip("0").rstrip(".")
    return normalized or "0"


def is_valid_decimal_gb(value: Any) -> bool:
    text = clean_text(value)
    if not text:
        return True
    candidate = text.casefold().replace("gib", "").replace("gb", "").strip().replace(",", ".")
    try:
        number = Decimal(candidate)
    except InvalidOperation:
        return False
    return number.is_finite() and number >= 0


def normalize_integer(value: Any) -> str:
    text = clean_text(value)
    if not text:
        return ""
    try:
        number = Decimal(text.replace(",", "."))
    except InvalidOperation:
        return text
    if number != number.to_integral_value() or number < 0:
        return text
    return str(int(number))


def normalize_operating_system(value: Any) -> str:
    text = clean_text(value)
    if not text:
        return ""
    folded = text.casefold()
    version_patterns = (
        (r"\bwindows\s*11\b", "Windows 11"),
        (r"\bwindows\s*10\b", "Windows 10"),
        (r"\bwindows\s*7\b", "Windows 7"),
        (r"\bwindows\s*(?:vista)\b", "Windows Vista"),
        (r"\bwindows\s*(?:xp)\b", "Windows XP"),
        (r"\bwindows\s*98\b", "Windows 98"),
    )
    for pattern, canonical in version_patterns:
        if re.search(pattern, folded):
            return canonical
    return text


def normalize_device_type(value: Any) -> str:
    text = clean_text(value)
    if not text:
        return "Não informado"
    aliases = {
        "desktop": "Desktop",
        "notebook": "Notebook / Laptop",
        "laptop": "Notebook / Laptop",
        "notebook / laptop": "Notebook / Laptop",
        "mini pc": "Mini PC",
        "minipc": "Mini PC",
        "pc industrial": "PC industrial",
        "industrial": "PC industrial",
        "outro": "Outro",
        "não informado": "Não informado",
        "nao informado": "Não informado",
    }
    return aliases.get(text.casefold(), text)


def normalize_inventory_value(field: str, value: Any) -> str:
    if field == "host":
        return normalize_host(value)
    if field == "ip":
        return normalize_ipv4(value)
    if field == "mac":
        return normalize_mac(value)
    if field in {"total_gb_ram", "disco_c_total_gb", "disco_c_livre_gb"}:
        return normalize_decimal_gb(value)
    if field == "qtd_monitores":
        return normalize_integer(value)
    if field == "sistema_operacional":
        return normalize_operating_system(value)
    if field == "tipo_dispositivo":
        return normalize_device_type(value) if clean_text(value) else ""
    if field == "usuario_logado":
        return clean_text(value).lower()
    return clean_text(value)


def normalize_computer_payload(source: Mapping[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = {
        "nome": clean_text(source.get("nome")),
        "host": normalize_host(source.get("host")),
        "setor": clean_text(source.get("setor")),
        "categoria": clean_text(source.get("categoria")) or "Produção",
        "celula": clean_text(source.get("celula")),
        "modo_acesso": clean_text(source.get("modo_acesso")).lower() or "auto",
        "ip": normalize_ipv4(source.get("ip")),
        "sistema_operacional": normalize_operating_system(source.get("sistema_operacional")),
        "tipo_dispositivo": normalize_device_type(source.get("tipo_dispositivo")),
        "criticidade": clean_text(source.get("criticidade")) or "Normal",
        "responsavel": clean_text(source.get("responsavel")),
        "observacao": clean_multiline_text(source.get("observacao")),
    }
    try:
        data["porta_vnc"] = int(clean_text(source.get("porta_vnc")) or "5900")
    except (TypeError, ValueError):
        data["porta_vnc"] = source.get("porta_vnc")

    for field in TECHNICAL_INVENTORY_FIELDS:
        data[field] = normalize_inventory_value(field, source.get(field))
    return data


def _length_errors(data: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    for field, limit in COMPUTER_FIELD_LIMITS.items():
        value = clean_text(data.get(field), collapse_spaces=False)
        if len(value) > limit:
            errors.append(f"{FIELD_LABELS.get(field, field)} excede o limite de {limit} caracteres.")
    return errors


def validate_computer_payload(data: Mapping[str, Any]) -> list[str]:
    errors = _length_errors(data)
    nome = clean_text(data.get("nome"))
    setor = clean_text(data.get("setor"))
    host = normalize_host(data.get("host"))
    ip = clean_text(data.get("ip"), collapse_spaces=False)
    modo = clean_text(data.get("modo_acesso")).lower() or "auto"

    if not nome:
        errors.append("Nome de exibição é obrigatório.")
    if not setor:
        errors.append("Setor é obrigatório.")
    if host and not HOST_PATTERN.fullmatch(host):
        errors.append("Host/Nome do PC aceita somente letras, números, ponto, hífen e underline.")
    if ip and not is_valid_ipv4(ip):
        errors.append("IP deve ser um endereço IPv4 válido, como 192.168.10.55.")
    if modo not in ACCESS_MODES:
        errors.append("Método de acesso inválido.")
    elif modo == "host" and not host:
        errors.append("Host/Nome do PC é obrigatório quando o método de acesso é Host.")
    elif modo == "ip" and not ip:
        errors.append("IP é obrigatório quando o método de acesso é IP.")
    elif modo == "auto" and not host and not ip:
        errors.append("Informe Host/Nome do PC ou IP para o método de acesso automático.")

    if clean_text(data.get("categoria")) not in CATEGORIES:
        errors.append("Categoria inválida.")
    if clean_text(data.get("criticidade")) not in CRITICALITIES:
        errors.append("Criticidade inválida.")
    if normalize_device_type(data.get("tipo_dispositivo")) not in DEVICE_TYPES:
        errors.append("Tipo de dispositivo inválido.")

    porta = data.get("porta_vnc")
    if not isinstance(porta, int) or isinstance(porta, bool) or not 1 <= porta <= 65535:
        errors.append("Porta UltraVNC deve ser um número entre 1 e 65535.")

    if not is_valid_mac(data.get("mac")):
        errors.append("MAC deve conter 12 caracteres hexadecimais, por exemplo AA-BB-CC-DD-EE-FF.")

    for field in ("total_gb_ram", "disco_c_total_gb", "disco_c_livre_gb"):
        if not is_valid_decimal_gb(data.get(field)):
            errors.append(f"{FIELD_LABELS[field]} deve ser um número não negativo em GB.")

    qtd_monitores = clean_text(data.get("qtd_monitores"))
    if qtd_monitores and not qtd_monitores.isdigit():
        errors.append("Quantidade de monitores deve ser um número inteiro não negativo.")

    # Preserva a ordem e elimina mensagens repetidas.
    return list(dict.fromkeys(errors))


def validate_inventory_payload(data: Mapping[str, Any]) -> list[str]:
    errors = _length_errors(data)
    host = normalize_host(data.get("host"))
    ip = clean_text(data.get("ip"), collapse_spaces=False)
    if host and not HOST_PATTERN.fullmatch(host):
        errors.append("Host inválido.")
    if ip and not is_valid_ipv4(ip):
        errors.append("IPv4 inválido.")
    if not host and not ip:
        errors.append("A linha não possui Host nem IP.")
    tipo_dispositivo = clean_text(data.get("tipo_dispositivo"))
    if tipo_dispositivo and normalize_device_type(tipo_dispositivo) not in DEVICE_TYPES:
        errors.append("Tipo de dispositivo inválido.")
    if not is_valid_mac(data.get("mac")):
        errors.append("MAC inválido.")
    for field in ("total_gb_ram", "disco_c_total_gb", "disco_c_livre_gb"):
        if not is_valid_decimal_gb(data.get(field)):
            errors.append(f"{FIELD_LABELS[field]} inválido.")
    qtd_monitores = clean_text(data.get("qtd_monitores"))
    if qtd_monitores and not qtd_monitores.isdigit():
        errors.append("Quantidade de monitores inválida.")
    return list(dict.fromkeys(errors))