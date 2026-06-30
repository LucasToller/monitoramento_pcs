from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from app_core import config as env_config
from app_core.utils import now_str


@dataclass(frozen=True)
class OperationalSettingDefinition:
    key: str
    label: str
    description: str
    section: str
    value_type: str
    env_default: Any
    minimum: float | int | None = None
    maximum: float | int | None = None
    step: str | None = None
    unit: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    restart_required: bool = False


_WAITRESS_RESERVED_HTTP_THREADS = max(2, min(4, env_config.WAITRESS_THREADS // 3))
_WAITRESS_MAX_START_THREADS = max(1, env_config.WAITRESS_THREADS - _WAITRESS_RESERVED_HTTP_THREADS)
_WAITRESS_MAX_QUEUE_WITH_ONE_START = max(0, _WAITRESS_MAX_START_THREADS - 1)


CAPACITY_PROFILES: dict[str, dict[str, int | float]] = {
    "expanded": {
        "WALLBOARD_VNC_MAX_ACTIVE": 25,
        "VNC_MAX_CLIENTS_PER_USER": 35,
        "VNC_MAX_CLIENTS_PER_PC": 4,
        "VNC_GLOBAL_MAX_CLIENTS": 60,
        "WEBSOCKIFY_MAX_ACTIVE_PROXIES": min(40, max(1, env_config.WEBSOCKIFY_PORT_RANGE_SIZE)),
    },
}


def get_capacity_profile(name: str) -> dict[str, int | float]:
    """Retorna uma cópia de um perfil de capacidade conhecido.

    O perfil ampliado aumenta somente os limites de uso contínuo. A quantidade
    de inicializações simultâneas, a fila e as threads do Waitress permanecem
    inalteradas para evitar picos durante a abertura de vários Wallboards.
    """
    profile = CAPACITY_PROFILES.get(str(name or "").strip().lower())
    if profile is None:
        raise KeyError(f"Perfil de capacidade desconhecido: {name}")
    return dict(profile)


SETTING_DEFINITIONS: tuple[OperationalSettingDefinition, ...] = (
    OperationalSettingDefinition(
        key="CHECK_INTERVAL_SECONDS",
        label="Intervalo do monitoramento",
        description="Tempo entre o início de um ciclo de verificação e o próximo.",
        section="monitoramento",
        value_type="int",
        env_default=env_config.CHECK_INTERVAL_SECONDS,
        minimum=5,
        maximum=3600,
        step="1",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="PING_TIMEOUT_MS",
        label="Timeout do ping",
        description="Tempo máximo aguardado por uma resposta ICMP de cada computador.",
        section="monitoramento",
        value_type="int",
        env_default=env_config.PING_TIMEOUT_MS,
        minimum=100,
        maximum=10000,
        step="100",
        unit="ms",
    ),
    OperationalSettingDefinition(
        key="PING_HISTORY_ENABLED",
        label="Salvar histórico de ping",
        description="Mantém a coleta contínua de ping e também registra os testes manuais.",
        section="monitoramento",
        value_type="bool",
        env_default=env_config.PING_HISTORY_ENABLED,
    ),
    OperationalSettingDefinition(
        key="PING_HISTORY_INTERVAL_SECONDS",
        label="Intervalo da coleta contínua de ping",
        description="Pausa aplicada depois que uma rodada completa de ping termina. Evita coleta contínua sem folga quando há muitos computadores.",
        section="monitoramento",
        value_type="int",
        env_default=env_config.PING_HISTORY_INTERVAL_SECONDS,
        minimum=2,
        maximum=300,
        step="1",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="PING_HISTORY_MAX_WORKERS",
        label="Pings simultâneos do histórico",
        description="Limite exclusivo da coleta histórica. Valores menores preservam recursos para o Wallboard e para o monitoramento de status.",
        section="monitoramento",
        value_type="int",
        env_default=env_config.PING_HISTORY_MAX_WORKERS,
        minimum=1,
        maximum=8,
        step="1",
        unit="workers",
    ),
    OperationalSettingDefinition(
        key="TCP_TIMEOUT_SECONDS",
        label="Timeout da porta VNC",
        description="Tempo máximo aguardado ao testar a porta UltraVNC do computador.",
        section="monitoramento",
        value_type="float",
        env_default=env_config.TCP_TIMEOUT_SECONDS,
        minimum=0.1,
        maximum=30,
        step="0.1",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="MONITOR_MAX_WORKERS",
        label="Verificações simultâneas",
        description="Quantidade máxima de computadores verificados em paralelo em cada ciclo.",
        section="monitoramento",
        value_type="int",
        env_default=env_config.MONITOR_MAX_WORKERS,
        minimum=1,
        maximum=32,
        step="1",
        unit="workers",
    ),
    OperationalSettingDefinition(
        key="ALERT_ENGINE_ENABLED",
        label="Motor central de alertas",
        description="Ativa a avaliação das regras, deduplicação, reenvios e recuperação. Os canais externos são configurados separadamente.",
        section="alertas",
        value_type="bool",
        env_default=env_config.ALERT_ENGINE_ENABLED,
    ),
    OperationalSettingDefinition(
        key="ALERT_ENGINE_INTERVAL_SECONDS",
        label="Intervalo de avaliação dos alertas",
        description="Tempo entre as execuções do motor central. A coleta de ping continua independente deste intervalo.",
        section="alertas",
        value_type="int",
        env_default=env_config.ALERT_ENGINE_INTERVAL_SECONDS,
        minimum=5,
        maximum=300,
        step="1",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="ALERT_SAMPLE_STALE_SECONDS",
        label="Limite de amostra desatualizada",
        description="Se a última amostra for mais antiga que este limite, o motor não abre nem recupera incidentes para evitar confundir parada da coleta com falha do computador.",
        section="alertas",
        value_type="int",
        env_default=env_config.ALERT_SAMPLE_STALE_SECONDS,
        minimum=30,
        maximum=3600,
        step="10",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_DEFAULT_MODE",
        label="Modo padrão do Wallboard",
        description="Modo inicial usado pelos administradores quando não existe preferência pessoal salva.",
        section="wallboard",
        value_type="choice",
        env_default=env_config.WALLBOARD_DEFAULT_MODE,
        choices=(("compacto", "Compacto"), ("vnc", "Ao vivo")),
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_REFRESH_SECONDS",
        label="Atualização visual do Wallboard",
        description="Intervalo do contador e da atualização automática dos dados exibidos.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_REFRESH_SECONDS,
        minimum=5,
        maximum=3600,
        step="1",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_ROTATION_SECONDS",
        label="Intervalo da rotação",
        description="Tempo entre telas quando o Wallboard é aberto explicitamente com rotação ativada. Use 0 para desativar.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_ROTATION_SECONDS,
        minimum=0,
        maximum=3600,
        step="1",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_VNC_MAX_ACTIVE",
        label="Conexões VNC simultâneas",
        description="Limite de conexões noVNC ativas no Wallboard para controlar o consumo do servidor.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_VNC_MAX_ACTIVE,
        minimum=1,
        maximum=100,
        step="1",
        unit="conexões",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_VNC_LOAD_BATCH_SIZE",
        label="Tamanho do lote VNC",
        description="Quantidade de conexões iniciadas em cada etapa do carregamento progressivo.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_VNC_LOAD_BATCH_SIZE,
        minimum=1,
        maximum=20,
        step="1",
        unit="conexões",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_VNC_LOAD_DELAY_MS",
        label="Intervalo entre lotes VNC",
        description="Pausa entre os lotes de conexões noVNC para reduzir picos de processamento.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_VNC_LOAD_DELAY_MS,
        minimum=0,
        maximum=10000,
        step="100",
        unit="ms",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_HIDDEN_PAUSE_SECONDS",
        label="Pausa de aba oculta",
        description="Tempo que uma aba ao vivo pode permanecer oculta antes de liberar suas conexões VNC. Use 0 para desativar a pausa automática.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_HIDDEN_PAUSE_SECONDS,
        minimum=0,
        maximum=3600,
        step="5",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_HIDDEN_REFRESH_SECONDS",
        label="Atualização com aba oculta",
        description="Intervalo mínimo entre consultas de status enquanto a aba estiver em segundo plano.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_HIDDEN_REFRESH_SECONDS,
        minimum=30,
        maximum=3600,
        step="10",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_REFRESH_JITTER_MS",
        label="Espalhamento das atualizações",
        description="Atraso aleatório máximo aplicado a cada atualização visível para evitar que vários Wallboards consultem a API no mesmo instante. Use 0 para desativar.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_REFRESH_JITTER_MS,
        minimum=0,
        maximum=30000,
        step="100",
        unit="ms",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_STATUS_CACHE_SECONDS",
        label="Cache curto da API de status",
        description="Reaproveita por poucos segundos respostas idênticas do mesmo usuário e filtros. Use 0 para desativar.",
        section="wallboard",
        value_type="float",
        env_default=env_config.WALLBOARD_STATUS_CACHE_SECONDS,
        minimum=0,
        maximum=30,
        step="0.5",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_API_SLOW_MS",
        label="Limite de resposta lenta da API",
        description="Duração a partir da qual uma atualização de status é registrada como lenta nas métricas e nos logs.",
        section="wallboard",
        value_type="int",
        env_default=env_config.WALLBOARD_API_SLOW_MS,
        minimum=100,
        maximum=30000,
        step="100",
        unit="ms",
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_DUPLICATE_DETECTION_ENABLED",
        label="Avisar sobre Wallboards duplicados",
        description="Detecta outro Wallboard ao vivo do mesmo usuário no mesmo navegador e oferece pausar esta aba.",
        section="wallboard",
        value_type="bool",
        env_default=env_config.WALLBOARD_DUPLICATE_DETECTION_ENABLED,
    ),
    OperationalSettingDefinition(
        key="WALLBOARD_MAX_LIVE_TABS_PER_USER",
        label="Abas ao vivo por usuário",
        description="Quantidade máxima de abas do Wallboard em modo ao vivo para o mesmo usuário.",
        section="capacidade",
        value_type="int",
        env_default=env_config.WALLBOARD_MAX_LIVE_TABS_PER_USER,
        minimum=1,
        maximum=20,
        step="1",
        unit="abas",
    ),
    OperationalSettingDefinition(
        key="VNC_MAX_CLIENTS_PER_USER",
        label="Clientes VNC por usuário",
        description="Limite total de telas ao vivo abertas pelo mesmo usuário, somando Wallboards e acessos individuais.",
        section="capacidade",
        value_type="int",
        env_default=env_config.VNC_MAX_CLIENTS_PER_USER,
        minimum=1,
        maximum=200,
        step="1",
        unit="clientes",
    ),
    OperationalSettingDefinition(
        key="VNC_MAX_CLIENTS_PER_PC",
        label="Visualizadores por computador",
        description="Quantidade máxima de usuários ou abas conectados simultaneamente ao mesmo computador.",
        section="capacidade",
        value_type="int",
        env_default=env_config.VNC_MAX_CLIENTS_PER_PC,
        minimum=1,
        maximum=50,
        step="1",
        unit="clientes",
    ),
    OperationalSettingDefinition(
        key="VNC_GLOBAL_MAX_CLIENTS",
        label="Clientes VNC no servidor",
        description="Limite global de telas noVNC ativas para proteger CPU, memória, rede e computadores monitorados.",
        section="capacidade",
        value_type="int",
        env_default=env_config.VNC_GLOBAL_MAX_CLIENTS,
        minimum=1,
        maximum=1000,
        step="1",
        unit="clientes",
    ),
    OperationalSettingDefinition(
        key="WEBSOCKIFY_MAX_ACTIVE_PROXIES",
        label="Proxies Websockify ativos",
        description="Quantidade máxima de computadores diferentes com proxy Websockify ativo ao mesmo tempo.",
        section="capacidade",
        value_type="int",
        env_default=env_config.WEBSOCKIFY_MAX_ACTIVE_PROXIES,
        minimum=1,
        maximum=max(1, env_config.WEBSOCKIFY_PORT_RANGE_SIZE),
        step="1",
        unit="proxies",
    ),
    OperationalSettingDefinition(
        key="WEBSOCKIFY_MAX_CONCURRENT_STARTS",
        label="Inicializações simultâneas",
        description="Quantidade máxima de subprocessos Websockify entrando em inicialização ao mesmo tempo.",
        section="capacidade",
        value_type="int",
        env_default=env_config.WEBSOCKIFY_MAX_CONCURRENT_STARTS,
        minimum=1,
        maximum=min(8, _WAITRESS_MAX_START_THREADS),
        step="1",
        unit="processos",
    ),
    OperationalSettingDefinition(
        key="WEBSOCKIFY_START_QUEUE_SIZE",
        label="Tamanho da fila de inicialização",
        description="Quantidade máxima de solicitações aguardando uma vaga para iniciar Websockify. Parte das threads do Waitress permanece reservada para login, status e demais páginas. Use 0 para rejeitar imediatamente quando todas as vagas estiverem ocupadas.",
        section="capacidade",
        value_type="int",
        env_default=env_config.WEBSOCKIFY_START_QUEUE_SIZE,
        minimum=0,
        maximum=_WAITRESS_MAX_QUEUE_WITH_ONE_START,
        step="1",
        unit="solicitações",
    ),
    OperationalSettingDefinition(
        key="WEBSOCKIFY_START_QUEUE_TIMEOUT_SECONDS",
        label="Tempo máximo na fila",
        description="Tempo máximo que uma nova tela ao vivo pode aguardar por uma vaga de inicialização.",
        section="capacidade",
        value_type="float",
        env_default=env_config.WEBSOCKIFY_START_QUEUE_TIMEOUT_SECONDS,
        minimum=1,
        maximum=300,
        step="1",
        unit="segundos",
    ),
    OperationalSettingDefinition(
        key="PING_HISTORY_RETENTION_DAYS",
        label="Retenção das amostras de ping",
        description="Quantidade de dias mantidos para as amostras brutas. O padrão de três dias permite investigar ocorrências do fim de semana.",
        section="manutencao",
        value_type="int",
        env_default=env_config.PING_HISTORY_RETENTION_DAYS,
        minimum=1,
        maximum=90,
        step="1",
        unit="dias",
    ),
    OperationalSettingDefinition(
        key="PING_HISTORY_MAX_ROWS",
        label="Limite de amostras de ping",
        description="Proteção adicional contra crescimento excessivo do SQLite. Registros mais antigos são removidos ao ultrapassar o limite. Use 0 para não limitar por quantidade.",
        section="manutencao",
        value_type="int",
        env_default=env_config.PING_HISTORY_MAX_ROWS,
        minimum=0,
        maximum=5000000,
        step="10000",
        unit="registros",
    ),
    OperationalSettingDefinition(
        key="ALERT_HISTORY_RETENTION_DAYS",
        label="Retenção do histórico de alertas",
        description="Mantém incidentes recuperados e notificações internas para auditoria. Incidentes ainda abertos nunca são removidos.",
        section="manutencao",
        value_type="int",
        env_default=env_config.ALERT_HISTORY_RETENTION_DAYS,
        minimum=30,
        maximum=3650,
        step="1",
        unit="dias",
    ),
    OperationalSettingDefinition(
        key="EVENT_RETENTION_DAYS",
        label="Retenção de eventos por idade",
        description="Remove eventos mais antigos que o período informado. Use 0 para não limitar por idade.",
        section="manutencao",
        value_type="int",
        env_default=env_config.EVENT_RETENTION_DAYS,
        minimum=0,
        maximum=3650,
        step="1",
        unit="dias",
    ),
    OperationalSettingDefinition(
        key="EVENT_RETENTION_MAX_ROWS",
        label="Quantidade máxima de eventos",
        description="Mantém apenas os eventos mais recentes até o limite informado. Use 0 para não limitar por quantidade.",
        section="manutencao",
        value_type="int",
        env_default=env_config.EVENT_RETENTION_MAX_ROWS,
        minimum=0,
        maximum=1000000,
        step="1000",
        unit="registros",
    ),
)

SETTING_BY_KEY = {definition.key: definition for definition in SETTING_DEFINITIONS}

SECTION_INFO = {
    "monitoramento": {
        "title": "Monitoramento",
        "description": "Parâmetros usados nas verificações de disponibilidade e porta VNC.",
    },
    "alertas": {
        "title": "Motor de alertas",
        "description": "Execução do motor central, proteção contra amostras desatualizadas e preparação dos canais de notificação.",
    },
    "wallboard": {
        "title": "Wallboard",
        "description": "Comportamento padrão, atualização e carregamento das visualizações ao vivo.",
    },
    "capacidade": {
        "title": "Capacidade do modo ao vivo",
        "description": "Limites aplicados pelo backend para vários usuários, abas, clientes VNC e processos Websockify.",
    },
    "manutencao": {
        "title": "Retenção e manutenção",
        "description": "Limites automáticos para impedir crescimento indefinido do histórico.",
    },
}


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "sim", "on"}


def _canonical_value(definition: OperationalSettingDefinition, value: Any) -> Any:
    if definition.value_type == "bool":
        return _parse_bool(value)

    if definition.value_type == "int":
        try:
            parsed = int(str(value).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError("informe um número inteiro válido") from exc
    elif definition.value_type == "float":
        try:
            parsed = float(str(value).strip().replace(",", "."))
        except (TypeError, ValueError) as exc:
            raise ValueError("informe um número válido") from exc
    elif definition.value_type == "choice":
        parsed = str(value or "").strip().lower()
        allowed = {choice_value for choice_value, _label in definition.choices}
        if parsed not in allowed:
            raise ValueError("selecione uma opção válida")
        return parsed
    else:
        return str(value or "").strip()

    if definition.minimum is not None and parsed < definition.minimum:
        raise ValueError(f"o valor mínimo é {definition.minimum:g}")
    if definition.maximum is not None and parsed > definition.maximum:
        raise ValueError(f"o valor máximo é {definition.maximum:g}")
    return parsed


def _serialize(definition: OperationalSettingDefinition, value: Any) -> str:
    canonical = _canonical_value(definition, value)
    if definition.value_type == "bool":
        return "1" if canonical else "0"
    if definition.value_type == "float":
        return format(float(canonical), "g")
    return str(canonical)


def _display_value(definition: OperationalSettingDefinition, value: Any) -> str:
    if definition.value_type == "bool":
        return "Ativado" if _parse_bool(value) else "Desativado"
    if definition.value_type == "choice":
        labels = dict(definition.choices)
        return labels.get(str(value), str(value))
    if definition.value_type == "float":
        return format(float(value), "g")
    return str(value)


def _fetch_override_rows(conn: sqlite3.Connection, keys: Iterable[str] | None = None) -> dict[str, sqlite3.Row]:
    requested = [key for key in (keys or SETTING_BY_KEY.keys()) if key in SETTING_BY_KEY]
    if not requested:
        return {}
    placeholders = ", ".join("?" for _ in requested)
    rows = conn.execute(
        f"""
        SELECT co.chave, co.valor, co.criado_em, co.atualizado_em, co.atualizado_por,
               u.username AS atualizado_por_username, u.nome AS atualizado_por_nome
        FROM configuracoes_operacionais co
        LEFT JOIN usuarios u ON u.id = co.atualizado_por
        WHERE co.chave IN ({placeholders})
        """,
        requested,
    ).fetchall()
    return {row["chave"]: row for row in rows}


def get_operational_values(
    conn: sqlite3.Connection,
    keys: Iterable[str] | None = None,
) -> dict[str, Any]:
    requested = [key for key in (keys or SETTING_BY_KEY.keys()) if key in SETTING_BY_KEY]
    overrides = _fetch_override_rows(conn, requested)
    result: dict[str, Any] = {}
    for key in requested:
        definition = SETTING_BY_KEY[key]
        row = overrides.get(key)
        if row:
            try:
                result[key] = _canonical_value(definition, row["valor"])
                continue
            except ValueError:
                pass
        result[key] = _canonical_value(definition, definition.env_default)
    return result


def get_operational_value(conn: sqlite3.Connection, key: str) -> Any:
    if key not in SETTING_BY_KEY:
        raise KeyError(f"Configuração operacional desconhecida: {key}")
    return get_operational_values(conn, [key])[key]


def build_settings_view(
    conn: sqlite3.Connection,
    submitted_values: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    overrides = _fetch_override_rows(conn)
    current_values = get_operational_values(conn)
    submitted_values = submitted_values or {}
    items: list[dict[str, Any]] = []
    for definition in SETTING_DEFINITIONS:
        row = overrides.get(definition.key)
        current_value = current_values[definition.key]
        form_name = f"setting_{definition.key}"
        submitted = form_name in submitted_values
        input_value = submitted_values.get(form_name) if submitted else current_value
        if definition.value_type == "bool" and submitted_values:
            input_value = form_name in submitted_values

        items.append(
            {
                "definition": definition,
                "key": definition.key,
                "form_name": form_name,
                "value": input_value,
                "current_value": current_value,
                "current_display": _display_value(definition, current_value),
                "env_display": _display_value(definition, definition.env_default),
                "customized": row is not None,
                "updated_at": row["atualizado_em"] if row else "",
                "updated_by": (
                    row["atualizado_por_nome"]
                    or row["atualizado_por_username"]
                    or "Usuário removido"
                ) if row else "",
            }
        )
    return items


def group_settings_for_view(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: list[dict[str, Any]] = []
    for section_key, info in SECTION_INFO.items():
        grouped.append(
            {
                "key": section_key,
                "title": info["title"],
                "description": info["description"],
                "items": [item for item in items if item["definition"].section == section_key],
            }
        )
    return grouped


def validate_submitted_settings(values: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    cleaned: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for definition in SETTING_DEFINITIONS:
        form_name = f"setting_{definition.key}"
        raw_value = values.get(form_name)
        if definition.value_type == "bool":
            raw_value = form_name in values
        try:
            cleaned[definition.key] = _canonical_value(definition, raw_value)
        except ValueError as exc:
            errors[definition.key] = str(exc)

    if not errors:
        global_clients = int(cleaned["VNC_GLOBAL_MAX_CLIENTS"])
        if int(cleaned["VNC_MAX_CLIENTS_PER_USER"]) > global_clients:
            errors["VNC_MAX_CLIENTS_PER_USER"] = "não pode ser maior que o limite global de clientes"
        if int(cleaned["VNC_MAX_CLIENTS_PER_PC"]) > global_clients:
            errors["VNC_MAX_CLIENTS_PER_PC"] = "não pode ser maior que o limite global de clientes"
        concurrent_starts = int(cleaned["WEBSOCKIFY_MAX_CONCURRENT_STARTS"])
        if concurrent_starts > int(cleaned["WEBSOCKIFY_MAX_ACTIVE_PROXIES"]):
            errors["WEBSOCKIFY_MAX_CONCURRENT_STARTS"] = "não pode ser maior que o limite de proxies ativos"

        safe_queue_size = max(
            0,
            env_config.WAITRESS_THREADS - _WAITRESS_RESERVED_HTTP_THREADS - concurrent_starts,
        )
        if int(cleaned["WEBSOCKIFY_START_QUEUE_SIZE"]) > safe_queue_size:
            errors["WEBSOCKIFY_START_QUEUE_SIZE"] = (
                f"com {env_config.WAITRESS_THREADS} threads do Waitress e {concurrent_starts} "
                f"inicialização(ões), o máximo seguro é {safe_queue_size}"
            )

    return cleaned, errors


def save_operational_settings(
    conn: sqlite3.Connection,
    values: Mapping[str, Any],
    user_id: int | None,
) -> list[dict[str, Any]]:
    current_values = get_operational_values(conn)
    timestamp = now_str()
    changes: list[dict[str, Any]] = []

    for definition in SETTING_DEFINITIONS:
        if definition.key not in values:
            continue
        new_value = _canonical_value(definition, values[definition.key])
        old_value = current_values[definition.key]
        serialized_new = _serialize(definition, new_value)
        serialized_env = _serialize(definition, definition.env_default)

        if serialized_new == serialized_env:
            conn.execute(
                "DELETE FROM configuracoes_operacionais WHERE chave = ?",
                (definition.key,),
            )
            source = "env"
        else:
            conn.execute(
                """
                INSERT INTO configuracoes_operacionais
                (chave, valor, criado_em, atualizado_em, atualizado_por)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(chave) DO UPDATE SET
                    valor = excluded.valor,
                    atualizado_em = excluded.atualizado_em,
                    atualizado_por = excluded.atualizado_por
                """,
                (definition.key, serialized_new, timestamp, timestamp, user_id),
            )
            source = "banco"

        if _serialize(definition, old_value) != serialized_new:
            changes.append(
                {
                    "key": definition.key,
                    "label": definition.label,
                    "old": old_value,
                    "new": new_value,
                    "old_display": _display_value(definition, old_value),
                    "new_display": _display_value(definition, new_value),
                    "source": source,
                }
            )

    return changes


def reset_operational_settings(conn: sqlite3.Connection) -> int:
    result = conn.execute("DELETE FROM configuracoes_operacionais")
    return int(result.rowcount or 0)


def format_changes_for_event(changes: list[dict[str, Any]], limit: int = 8) -> str:
    if not changes:
        return "Nenhuma configuração operacional foi alterada."
    parts = [
        f"{change['key']}: {change['old_display']} -> {change['new_display']}"
        for change in changes[:limit]
    ]
    if len(changes) > limit:
        parts.append(f"e mais {len(changes) - limit} alteração(ões)")
    return "; ".join(parts) + "."