"""Auditoria somente leitura do banco SQLite do Monitoramento de Computadores.

O script não executa INSERT, UPDATE, DELETE, ALTER, CREATE ou migrações.
A conexão é aberta em modo ``ro`` e protegida com ``PRAGMA query_only = ON``.

Verificações principais:
- integridade interna do SQLite e referências de chaves estrangeiras;
- estrutura esperada das tabelas e índices;
- registros obrigatórios vazios e valores fora dos domínios usados pelo sistema;
- hosts, IPv4, portas, datas e limites atuais dos formulários;
- duplicidades em computadores, usuários, setores e vínculos;
- vínculos órfãos ou divergentes entre usuários e computadores;
- referências inconsistentes na tabela de eventos.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import re
import sqlite3
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app_core.config import ULTRAVNC_PASSWORD_SLOT_LIMIT
from app_core.services.computer_data import COMPUTER_FIELD_LIMITS, DEVICE_TYPES

DEFAULT_DB_PATH = ROOT_DIR / "database" / "monitoramento.db"

SEVERITY_INFO = "INFO"
SEVERITY_WARNING = "ATENÇÃO"
SEVERITY_ERROR = "ERRO"
SEVERITY_ORDER = {SEVERITY_ERROR: 0, SEVERITY_WARNING: 1, SEVERITY_INFO: 2}

HOST_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
SPACE_PATTERN = re.compile(r"\s+")
PLACEHOLDER_VALUES = {
    "-",
    "--",
    "n/a",
    "na",
    "n.d.",
    "n/d",
    "nd",
    "não identificado",
    "nao identificado",
    "não informado",
    "nao informado",
    "none",
    "null",
    "unknown",
    "desconhecido",
    "default string",
}

EXPECTED_SCHEMA: dict[str, set[str]] = {
    "computadores": {
        "id", "nome", "host", "setor", "categoria", "celula", "modo_acesso", "ip", "porta_vnc",
        "websockify_port", "vnc_password_slot", "vnc_password_slot_validado_em",
        "vnc_password_slot_falhas", "vnc_password_slot_ultima_falha",
        "vnc_password_slot_ultimo_erro", "sistema_operacional",
        "tipo_dispositivo", "criticidade", "responsavel",
        "observacao", "fabricante", "modelo", "numero_serie", "mac", "velocidade_rede", "placa_rede",
        "usuario_logado", "usuario_nome_completo", "versao_so", "data_instalacao_so", "ultimo_boot",
        "tempo_inicializacao", "tempo_total_ligado", "processador", "placa_video", "qtd_monitores",
        "monitores", "total_gb_ram", "tipo_armazenamento", "disco_c_total_gb", "disco_c_livre_gb",
        "ultima_importacao_inventario", "ativo", "status", "vnc_status", "ultimo_check", "ultimo_online",
        "criado_em", "atualizado_em",
    },
    "usuarios": {
        "id", "username", "password_hash", "nome", "perfil", "ativo", "criado_em", "ultimo_login",
        "atualizado_em", "tipo_usuario", "origem", "computador_host", "force_password_change",
    },
    "usuario_computadores": {
        "id", "usuario_id", "computador_id", "computador_host", "computador_nome", "criado_em", "atualizado_em",
    },
    "grupos": {
        "id", "nome", "descricao", "ativo", "permitir_vnc", "modos_permitidos", "filtro_categoria", "filtro_setor",
        "filtro_status", "filtro_modo", "filtro_ordem", "criado_em", "atualizado_em",
    },
    "grupo_setores": {"id", "grupo_id", "setor", "criado_em"},
    "grupo_categorias": {"id", "grupo_id", "categoria", "criado_em"},
    "usuario_grupos": {"id", "usuario_id", "grupo_id", "criado_em"},
    "wallboard_preferencias": {
        "usuario_id", "categoria", "setor", "setores", "status", "modo", "ordem", "criado_em", "atualizado_em",
    },
    "configuracoes_operacionais": {
        "chave", "valor", "criado_em", "atualizado_em", "atualizado_por",
    },
    "eventos": {
        "id", "computador_id", "computador_nome", "tipo", "status_anterior", "status_novo", "descricao",
        "criado_em", "usuario_id", "usuario_username",
    },
    "ping_amostras": {
        "id", "computador_id", "computador_nome", "endereco", "origem", "pacotes_enviados",
        "pacotes_recebidos", "latencia_ms", "falha_tipo", "falha_detalhe", "criado_em",
    },
}

EXPECTED_INDEXES = {
    "idx_computadores_ativo",
    "idx_computadores_status_vnc",
    "idx_computadores_categoria_setor",
    "idx_computadores_tipo_dispositivo",
    "idx_computadores_host",
    "idx_computadores_ip",
    "idx_computadores_nome",
    "idx_computadores_ultimo_check",
    "idx_usuarios_tipo_perfil",
    "idx_usuarios_ativo",
    "idx_usuario_computadores_usuario",
    "idx_usuario_computadores_computador",
    "idx_usuario_computadores_host",
    "idx_grupos_ativo",
    "idx_grupo_setores_grupo",
    "idx_grupo_setores_setor",
    "idx_grupo_categorias_grupo",
    "idx_grupo_categorias_categoria",
    "idx_usuario_grupos_usuario",
    "idx_usuario_grupos_grupo",
    "idx_eventos_criado_em",
    "idx_eventos_computador",
    "idx_eventos_tipo",
    "idx_config_operacionais_atualizado_por",
    "idx_ping_amostras_computador_data",
    "idx_ping_amostras_data",
    "idx_ping_amostras_resultado",
}

COMPUTER_TEXT_FIELDS = [
    "nome", "host", "setor", "categoria", "celula", "modo_acesso", "ip", "sistema_operacional",
    "tipo_dispositivo", "criticidade", "responsavel", "observacao", "fabricante", "modelo", "numero_serie", "mac",
    "velocidade_rede", "placa_rede", "usuario_logado", "usuario_nome_completo", "versao_so",
    "data_instalacao_so", "ultimo_boot", "tempo_inicializacao", "tempo_total_ligado", "processador",
    "placa_video", "qtd_monitores", "monitores", "total_gb_ram", "tipo_armazenamento",
    "disco_c_total_gb", "disco_c_livre_gb",
]

CORE_DATE_FIELDS = {
    "computadores": [
        "criado_em", "atualizado_em", "ultimo_check", "ultimo_online",
        "ultima_importacao_inventario", "vnc_password_slot_validado_em",
        "vnc_password_slot_ultima_falha",
    ],
    "usuarios": ["criado_em", "atualizado_em", "ultimo_login"],
    "usuario_computadores": ["criado_em", "atualizado_em"],
    "grupos": ["criado_em", "atualizado_em"],
    "grupo_setores": ["criado_em"],
    "grupo_categorias": ["criado_em"],
    "usuario_grupos": ["criado_em"],
    "wallboard_preferencias": ["criado_em", "atualizado_em"],
    "configuracoes_operacionais": ["criado_em", "atualizado_em"],
    "eventos": ["criado_em"],
    "ping_amostras": ["criado_em"],
}


@dataclass
class Finding:
    code: str
    severity: str
    section: str
    title: str
    count: int
    details: list[str] = field(default_factory=list)
    recommendation: str = ""


@dataclass
class AuditReport:
    database: str
    generated_at: str
    database_size_bytes: int
    table_counts: dict[str, int]
    findings: list[Finding]
    database_unchanged: bool
    hash_before: str
    hash_after: str

    def summary(self) -> dict[str, int]:
        result = {SEVERITY_ERROR: 0, SEVERITY_WARNING: 0, SEVERITY_INFO: 0}
        for finding in self.findings:
            result[finding.severity] = result.get(finding.severity, 0) + 1
        return result


class Auditor:
    def __init__(self, conn: sqlite3.Connection, max_details: int = 20) -> None:
        self.conn = conn
        self.max_details = max(1, max_details)
        self.findings: list[Finding] = []
        self.tables: set[str] = set()
        self.columns: dict[str, set[str]] = {}

    def add(
        self,
        code: str,
        severity: str,
        section: str,
        title: str,
        count: int,
        details: Iterable[str] | None = None,
        recommendation: str = "",
    ) -> None:
        detail_list = list(details or [])
        self.findings.append(
            Finding(
                code=code,
                severity=severity,
                section=section,
                title=title,
                count=count,
                details=detail_list[: self.max_details],
                recommendation=recommendation,
            )
        )

    def has_table(self, table: str) -> bool:
        return table in self.tables

    def has_columns(self, table: str, *columns: str) -> bool:
        return self.has_table(table) and set(columns).issubset(self.columns.get(table, set()))

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        return self.conn.execute(sql, params).fetchall()

    def scalar(self, sql: str, params: Sequence[Any] = (), default: Any = 0) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row is not None else default

    def run(self) -> None:
        self.check_schema()
        self.check_sqlite_integrity()
        self.check_computers()
        self.check_users()
        self.check_links()
        self.check_events()
        self.findings.sort(key=lambda item: (SEVERITY_ORDER.get(item.severity, 99), item.section, item.code))

    def check_schema(self) -> None:
        rows = self.fetchall("SELECT name FROM sqlite_master WHERE type = 'table'")
        self.tables = {str(row["name"]) for row in rows}

        missing_tables = sorted(set(EXPECTED_SCHEMA) - self.tables)
        if missing_tables:
            self.add(
                "EST-001",
                SEVERITY_ERROR,
                "Estrutura",
                "Tabelas obrigatórias ausentes",
                len(missing_tables),
                missing_tables,
                "Execute a inicialização/migração da mesma versão da aplicação antes de operar o sistema.",
            )

        for table in sorted(set(EXPECTED_SCHEMA) & self.tables):
            table_columns = {str(row["name"]) for row in self.fetchall(f"PRAGMA table_info({table})")}
            self.columns[table] = table_columns
            missing_columns = sorted(EXPECTED_SCHEMA[table] - table_columns)
            if missing_columns:
                self.add(
                    "EST-002",
                    SEVERITY_ERROR,
                    "Estrutura",
                    f"Colunas obrigatórias ausentes em {table}",
                    len(missing_columns),
                    missing_columns,
                    "Não altere manualmente o banco; use a inicialização/migração da aplicação.",
                )

        indexes = {str(row["name"]) for row in self.fetchall("SELECT name FROM sqlite_master WHERE type = 'index'")}
        missing_indexes = sorted(EXPECTED_INDEXES - indexes)
        if missing_indexes:
            self.add(
                "EST-003",
                SEVERITY_WARNING,
                "Estrutura",
                "Índices esperados ausentes",
                len(missing_indexes),
                missing_indexes,
                "Execute init_db() pela versão atual da aplicação para recriar os índices ausentes.",
            )

    def check_sqlite_integrity(self) -> None:
        integrity_rows = [str(row[0]) for row in self.fetchall("PRAGMA integrity_check")]
        failures = [value for value in integrity_rows if value.lower() != "ok"]
        if failures:
            self.add(
                "INT-001",
                SEVERITY_ERROR,
                "Integridade SQLite",
                "PRAGMA integrity_check encontrou falhas",
                len(failures),
                failures,
                "Interrompa alterações, gere backup e avalie restauração ou recuperação do SQLite.",
            )

        foreign_rows = self.fetchall("PRAGMA foreign_key_check")
        if foreign_rows:
            details = [
                f"tabela={row[0]}, rowid={row[1]}, referência={row[2]}, fk={row[3]}"
                for row in foreign_rows
            ]
            self.add(
                "INT-002",
                SEVERITY_ERROR,
                "Integridade SQLite",
                "Referências de chave estrangeira inválidas",
                len(foreign_rows),
                details,
                "Revise os registros indicados após backup. O diagnóstico não executa correções.",
            )

    def check_computers(self) -> None:
        table = "computadores"
        if not self.has_table(table):
            return

        if self.has_columns(table, "id", "nome", "setor"):
            rows = self.fetchall(
                """
                SELECT id,
                       CASE
                           WHEN TRIM(COALESCE(nome, '')) = '' THEN 'nome'
                           WHEN TRIM(COALESCE(setor, '')) = '' THEN 'setor'
                       END AS campo
                FROM computadores
                WHERE TRIM(COALESCE(nome, '')) = '' OR TRIM(COALESCE(setor, '')) = ''
                """
            )
            if rows:
                self.add(
                    "PC-001",
                    SEVERITY_ERROR,
                    "Computadores",
                    "Campos obrigatórios vazios",
                    len(rows),
                    [f"computador_id={row['id']}, campo={row['campo']}" for row in rows],
                    "Preencha os campos obrigatórios pelo cadastro após revisar cada registro.",
                )

        self._check_domain(
            table,
            "categoria",
            {"Produção", "Administrativo", "Outro"},
            "PC-002",
            "Categorias fora do padrão",
        )
        self._check_domain(
            table,
            "modo_acesso",
            {"auto", "host", "ip"},
            "PC-003",
            "Métodos de acesso fora do padrão",
        )
        self._check_domain(
            table,
            "criticidade",
            {"Baixa", "Normal", "Alta", "Crítica"},
            "PC-004",
            "Criticidades fora do padrão",
        )
        self._check_domain(
            table,
            "tipo_dispositivo",
            set(DEVICE_TYPES),
            "PC-004A",
            "Tipos de dispositivo fora do padrão",
        )
        self._check_domain(
            table,
            "status",
            {"desconhecido", "online", "offline", "desativado"},
            "PC-005",
            "Status de computador fora do padrão",
        )
        self._check_domain(
            table,
            "vnc_status",
            {"desconhecido", "ok", "indisponivel", "desativado"},
            "PC-006",
            "Status VNC fora do padrão",
        )
        self._check_integer_domain(table, "ativo", {0, 1}, "PC-007", "Valores inválidos no campo ativo")
        self._check_integer_domain(
            table,
            "vnc_password_slot",
            set(range(1, ULTRAVNC_PASSWORD_SLOT_LIMIT + 1)),
            "PC-008",
            "Slots de senha UltraVNC fora do padrão",
            allow_null=True,
        )

        if self.has_columns(table, "id", "vnc_password_slot_falhas"):
            rows = self.fetchall(
                """
                SELECT id, vnc_password_slot_falhas
                FROM computadores
                WHERE COALESCE(vnc_password_slot_falhas, 0) < 0
                """
            )
            if rows:
                self.add(
                    "PC-008A",
                    SEVERITY_ERROR,
                    "Computadores",
                    "Contadores de falha da credencial VNC inválidos",
                    len(rows),
                    [f"computador_id={row['id']}, falhas={row['vnc_password_slot_falhas']}" for row in rows],
                    "Execute a migração da versão atual e não altere manualmente o contador.",
                )

        if self.has_columns(table, "id", "host"):
            rows = self.fetchall(
                "SELECT id, host FROM computadores WHERE TRIM(COALESCE(host, '')) <> ''"
            )
            invalid = [
                f"computador_id={row['id']}, host={row['host']!r}"
                for row in rows
                if not HOST_PATTERN.fullmatch(str(row["host"]).strip())
            ]
            if invalid:
                self.add(
                    "PC-009",
                    SEVERITY_ERROR,
                    "Computadores",
                    "Hosts com caracteres inválidos",
                    len(invalid),
                    invalid,
                    "Use apenas letras, números, ponto, hífen e underline.",
                )

        if self.has_columns(table, "id", "host", "ip", "modo_acesso"):
            rows = self.fetchall("SELECT id, host, ip, modo_acesso FROM computadores")
            invalid_ips: list[str] = []
            missing_targets: list[str] = []
            for row in rows:
                pc_id = row["id"]
                host = str(row["host"] or "").strip()
                ip_value = str(row["ip"] or "").strip()
                mode = str(row["modo_acesso"] or "auto").strip().lower()
                ip_valid = _is_ipv4(ip_value) if ip_value else False
                if ip_value and not ip_valid:
                    invalid_ips.append(f"computador_id={pc_id}, ip={ip_value!r}")
                if mode == "ip" and not ip_valid:
                    missing_targets.append(f"computador_id={pc_id}, modo=ip, ip={ip_value!r}")
                elif mode == "host" and not host:
                    missing_targets.append(f"computador_id={pc_id}, modo=host, host vazio")
                elif mode == "auto" and not host and not ip_valid:
                    missing_targets.append(f"computador_id={pc_id}, modo=auto, host e IPv4 ausentes")

            if invalid_ips:
                self.add(
                    "PC-010",
                    SEVERITY_WARNING,
                    "Computadores",
                    "Endereços IPv4 preenchidos em formato inválido",
                    len(invalid_ips),
                    invalid_ips,
                    "Corrija ou deixe o IP vazio quando o acesso válido ocorrer exclusivamente por Host.",
                )
            if missing_targets:
                self.add(
                    "PC-011",
                    SEVERITY_ERROR,
                    "Computadores",
                    "Computadores sem destino válido para monitoramento",
                    len(missing_targets),
                    missing_targets,
                    "Informe Host ou IPv4 de acordo com o método de acesso selecionado.",
                )

        if self.has_columns(table, "id", "porta_vnc"):
            rows = self.fetchall(
                "SELECT id, porta_vnc FROM computadores WHERE porta_vnc IS NULL OR porta_vnc < 1 OR porta_vnc > 65535"
            )
            if rows:
                self.add(
                    "PC-012",
                    SEVERITY_ERROR,
                    "Computadores",
                    "Portas UltraVNC fora do intervalo 1-65535",
                    len(rows),
                    [f"computador_id={row['id']}, porta_vnc={row['porta_vnc']}" for row in rows],
                    "Defina uma porta TCP válida; normalmente utiliza-se 5900.",
                )

        if self.has_columns(table, "id", "websockify_port"):
            rows = self.fetchall(
                """
                SELECT id, websockify_port
                FROM computadores
                WHERE websockify_port IS NOT NULL
                  AND (websockify_port < 1 OR websockify_port > 65535)
                """
            )
            if rows:
                self.add(
                    "PC-013",
                    SEVERITY_ERROR,
                    "Computadores",
                    "Portas Websockify gravadas fora do intervalo válido",
                    len(rows),
                    [f"computador_id={row['id']}, websockify_port={row['websockify_port']}" for row in rows],
                    "Não edite manualmente. Revise o fluxo Websockify antes de limpar o valor.",
                )

        self._check_duplicate_column(table, "host", "PC-014", SEVERITY_ERROR, "Hosts duplicados")
        self._check_duplicate_column(table, "ip", "PC-015", SEVERITY_WARNING, "Endereços IP duplicados")
        self._check_duplicate_column(table, "nome", "PC-016", SEVERITY_WARNING, "Nomes de exibição duplicados")
        self._check_duplicate_column(
            table,
            "mac",
            "PC-017",
            SEVERITY_WARNING,
            "Endereços MAC duplicados",
            ignore_placeholders=True,
        )
        self._check_duplicate_column(
            table,
            "numero_serie",
            "PC-018",
            SEVERITY_WARNING,
            "Números de série duplicados",
            ignore_placeholders=True,
        )
        self._check_sector_variants()
        self._check_field_lengths(table, COMPUTER_FIELD_LIMITS, "PC-020")
        self._check_whitespace(table, COMPUTER_TEXT_FIELDS, "PC-021")
        self._check_dates(table, CORE_DATE_FIELDS[table], "PC-022", required={"criado_em", "atualizado_em"})

    def check_users(self) -> None:
        table = "usuarios"
        if not self.has_table(table):
            return

        if self.has_columns(table, "id", "username", "password_hash"):
            rows = self.fetchall(
                """
                SELECT id,
                       CASE
                           WHEN TRIM(COALESCE(username, '')) = '' THEN 'username'
                           WHEN TRIM(COALESCE(password_hash, '')) = '' THEN 'password_hash'
                       END AS campo
                FROM usuarios
                WHERE TRIM(COALESCE(username, '')) = ''
                   OR TRIM(COALESCE(password_hash, '')) = ''
                """
            )
            if rows:
                self.add(
                    "USR-001",
                    SEVERITY_ERROR,
                    "Usuários",
                    "Campos obrigatórios vazios em usuários",
                    len(rows),
                    [f"usuario_id={row['id']}, campo={row['campo']}" for row in rows],
                    "Revise o cadastro sem expor ou substituir hashes de senha manualmente.",
                )

        self._check_integer_domain(table, "ativo", {0, 1}, "USR-002", "Valores inválidos no campo ativo")
        self._check_integer_domain(
            table,
            "force_password_change",
            {0, 1},
            "USR-003",
            "Valores inválidos em force_password_change",
        )
        self._check_domain(
            table,
            "tipo_usuario",
            {"sistema", "computador"},
            "USR-004",
            "Tipos de usuário fora do padrão",
        )

        if self.has_columns(table, "id", "tipo_usuario", "perfil"):
            rows = self.fetchall("SELECT id, tipo_usuario, perfil FROM usuarios")
            invalid: list[str] = []
            for row in rows:
                user_type = str(row["tipo_usuario"] or "sistema").strip()
                profile = str(row["perfil"] or "").strip()
                expected = {"admin", "visualizador"} if user_type == "sistema" else {"usuario_computador"}
                if profile not in expected:
                    invalid.append(
                        f"usuario_id={row['id']}, tipo_usuario={user_type!r}, perfil={profile!r}"
                    )
            if invalid:
                self.add(
                    "USR-005",
                    SEVERITY_ERROR,
                    "Usuários",
                    "Perfis incompatíveis com o tipo de usuário",
                    len(invalid),
                    invalid,
                    "Usuários do sistema devem ser admin/visualizador; utilizadores devem usar usuario_computador.",
                )

        self._check_duplicate_column(table, "username", "USR-006", SEVERITY_ERROR, "Logins duplicados")
        self._check_whitespace(table, ["username", "nome", "perfil", "tipo_usuario", "origem", "computador_host"], "USR-007")
        self._check_dates(table, CORE_DATE_FIELDS[table], "USR-008", required={"criado_em"})

    def check_links(self) -> None:
        table = "usuario_computadores"
        if not self.has_table(table):
            return

        if self.has_columns(table, "id", "usuario_id", "computador_host"):
            rows = self.fetchall(
                """
                SELECT id,
                       CASE
                           WHEN usuario_id IS NULL THEN 'usuario_id'
                           WHEN TRIM(COALESCE(computador_host, '')) = '' THEN 'computador_host'
                       END AS campo
                FROM usuario_computadores
                WHERE usuario_id IS NULL OR TRIM(COALESCE(computador_host, '')) = ''
                """
            )
            if rows:
                self.add(
                    "VINC-001",
                    SEVERITY_ERROR,
                    "Vínculos usuário-computador",
                    "Campos obrigatórios vazios nos vínculos",
                    len(rows),
                    [f"vinculo_id={row['id']}, campo={row['campo']}" for row in rows],
                    "Revise os vínculos indicados após gerar backup.",
                )

        if self.has_columns(table, "id", "usuario_id") and self.has_columns("usuarios", "id"):
            rows = self.fetchall(
                """
                SELECT uc.id, uc.usuario_id
                FROM usuario_computadores uc
                LEFT JOIN usuarios u ON u.id = uc.usuario_id
                WHERE u.id IS NULL
                """
            )
            if rows:
                self.add(
                    "VINC-002",
                    SEVERITY_ERROR,
                    "Vínculos usuário-computador",
                    "Vínculos apontando para usuários inexistentes",
                    len(rows),
                    [f"vinculo_id={row['id']}, usuario_id={row['usuario_id']}" for row in rows],
                    "Remova ou reconstrua os vínculos somente após confirmar o cadastro correto.",
                )

        if self.has_columns(table, "id", "computador_id") and self.has_columns("computadores", "id"):
            rows = self.fetchall(
                """
                SELECT uc.id, uc.computador_id
                FROM usuario_computadores uc
                LEFT JOIN computadores c ON c.id = uc.computador_id
                WHERE uc.computador_id IS NOT NULL AND c.id IS NULL
                """
            )
            if rows:
                self.add(
                    "VINC-003",
                    SEVERITY_ERROR,
                    "Vínculos usuário-computador",
                    "Vínculos apontando para computadores inexistentes",
                    len(rows),
                    [f"vinculo_id={row['id']}, computador_id={row['computador_id']}" for row in rows],
                    "Revise os vínculos após backup; não altere IDs manualmente sem confirmação.",
                )

        if self.has_columns(table, "id", "usuario_id", "computador_host"):
            rows = self.fetchall(
                """
                SELECT usuario_id, UPPER(TRIM(computador_host)) AS host_normalizado,
                       COUNT(*) AS quantidade, GROUP_CONCAT(id) AS ids
                FROM usuario_computadores
                WHERE TRIM(COALESCE(computador_host, '')) <> ''
                GROUP BY usuario_id, UPPER(TRIM(computador_host))
                HAVING COUNT(*) > 1
                """
            )
            if rows:
                self.add(
                    "VINC-004",
                    SEVERITY_ERROR,
                    "Vínculos usuário-computador",
                    "Vínculos duplicados por usuário e host",
                    len(rows),
                    [
                        f"usuario_id={row['usuario_id']}, host={row['host_normalizado']!r}, "
                        f"quantidade={row['quantidade']}, ids={row['ids']}"
                        for row in rows
                    ],
                    "Consolide os vínculos duplicados após confirmar qual registro deve permanecer.",
                )

        if self.has_columns(table, "id", "computador_id", "computador_host") and self.has_columns("computadores", "id", "host"):
            rows = self.fetchall(
                """
                SELECT uc.id, uc.computador_id, uc.computador_host, c.host
                FROM usuario_computadores uc
                JOIN computadores c ON c.id = uc.computador_id
                WHERE UPPER(TRIM(COALESCE(uc.computador_host, ''))) <> UPPER(TRIM(COALESCE(c.host, '')))
                """
            )
            if rows:
                self.add(
                    "VINC-005",
                    SEVERITY_WARNING,
                    "Vínculos usuário-computador",
                    "Host gravado no vínculo diverge do computador associado",
                    len(rows),
                    [
                        f"vinculo_id={row['id']}, computador_id={row['computador_id']}, "
                        f"host_vinculo={row['computador_host']!r}, host_atual={row['host']!r}"
                        for row in rows
                    ],
                    "Atualize o vínculo para refletir o Host atual sem remover o computador_id correto.",
                )

        if self.has_columns(table, "id", "computador_id", "computador_nome") and self.has_columns("computadores", "id", "nome"):
            rows = self.fetchall(
                """
                SELECT uc.id, uc.computador_id, uc.computador_nome, c.nome
                FROM usuario_computadores uc
                JOIN computadores c ON c.id = uc.computador_id
                WHERE TRIM(COALESCE(uc.computador_nome, '')) <> TRIM(COALESCE(c.nome, ''))
                """
            )
            if rows:
                self.add(
                    "VINC-006",
                    SEVERITY_WARNING,
                    "Vínculos usuário-computador",
                    "Nome gravado no vínculo diverge do computador associado",
                    len(rows),
                    [
                        f"vinculo_id={row['id']}, computador_id={row['computador_id']}, "
                        f"nome_vinculo={row['computador_nome']!r}, nome_atual={row['nome']!r}"
                        for row in rows
                    ],
                    "Sincronize o nome descritivo do vínculo na futura rotina de normalização.",
                )

        if self.has_columns(table, "id", "computador_id", "computador_host") and self.has_columns("computadores", "id", "host", "nome"):
            rows = self.fetchall(
                """
                SELECT uc.id, uc.computador_host
                FROM usuario_computadores uc
                WHERE uc.computador_id IS NULL
                  AND EXISTS (
                      SELECT 1
                      FROM computadores c
                      WHERE UPPER(TRIM(COALESCE(c.host, ''))) = UPPER(TRIM(uc.computador_host))
                         OR UPPER(TRIM(COALESCE(c.nome, ''))) = UPPER(TRIM(uc.computador_host))
                  )
                """
            )
            if rows:
                self.add(
                    "VINC-007",
                    SEVERITY_WARNING,
                    "Vínculos usuário-computador",
                    "Vínculos legados sem ID apesar de o computador já existir",
                    len(rows),
                    [f"vinculo_id={row['id']}, computador_host={row['computador_host']!r}" for row in rows],
                    "Associe o computador_id correto preservando o vínculo existente.",
                )

            unresolved = self.fetchall(
                """
                SELECT uc.id, uc.computador_host
                FROM usuario_computadores uc
                WHERE uc.computador_id IS NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM computadores c
                      WHERE UPPER(TRIM(COALESCE(c.host, ''))) = UPPER(TRIM(uc.computador_host))
                         OR UPPER(TRIM(COALESCE(c.nome, ''))) = UPPER(TRIM(uc.computador_host))
                  )
                """
            )
            if unresolved:
                self.add(
                    "VINC-008",
                    SEVERITY_INFO,
                    "Vínculos usuário-computador",
                    "Vínculos legados para computadores ainda não cadastrados",
                    len(unresolved),
                    [f"vinculo_id={row['id']}, computador_host={row['computador_host']!r}" for row in unresolved],
                    "Mantenha apenas se o cadastro futuro desse computador ainda for necessário.",
                )

        if self.has_columns("usuarios", "id", "tipo_usuario") and self.has_columns(table, "usuario_id"):
            # Desde a Sprint 49, usuários do sistema também podem possuir
            # computadores vinculados. Esses vínculos representam os PCs usados
            # pela equipe de TI/administradores e não constituem inconsistência.
            rows = self.fetchall(
                """
                SELECT u.id, u.username
                FROM usuarios u
                WHERE COALESCE(u.tipo_usuario, 'sistema') = 'computador'
                  AND NOT EXISTS (
                      SELECT 1 FROM usuario_computadores uc WHERE uc.usuario_id = u.id
                  )
                """
            )
            if rows:
                self.add(
                    "VINC-010",
                    SEVERITY_WARNING,
                    "Vínculos usuário-computador",
                    "Utilizadores de computador sem nenhum vínculo",
                    len(rows),
                    [f"usuario_id={row['id']}, username={row['username']!r}" for row in rows],
                    "Vincule ao computador correto ou desative/remova o cadastro se não for mais utilizado.",
                )

        if self.has_columns("computadores", "id", "usuario_logado", "usuario_nome_completo") \
                and self.has_columns("usuarios", "id", "username", "nome") \
                and self.has_columns(table, "usuario_id", "computador_id"):
            rows = self.fetchall(
                """
                SELECT c.id, c.usuario_logado, c.usuario_nome_completo
                FROM computadores c
                WHERE (TRIM(COALESCE(c.usuario_logado, '')) <> ''
                       OR TRIM(COALESCE(c.usuario_nome_completo, '')) <> '')
                  AND NOT EXISTS (
                      SELECT 1
                      FROM usuario_computadores uc
                      JOIN usuarios u ON u.id = uc.usuario_id
                      WHERE uc.computador_id = c.id
                        AND (
                            (TRIM(COALESCE(c.usuario_logado, '')) <> ''
                             AND UPPER(TRIM(u.username)) = UPPER(TRIM(c.usuario_logado)))
                            OR
                            (TRIM(COALESCE(c.usuario_nome_completo, '')) <> ''
                             AND UPPER(TRIM(COALESCE(u.nome, ''))) = UPPER(TRIM(c.usuario_nome_completo)))
                        )
                  )
                """
            )
            if rows:
                self.add(
                    "VINC-011",
                    SEVERITY_INFO,
                    "Vínculos usuário-computador",
                    "Usuários do Inventário TI sem vínculo correspondente no computador",
                    len(rows),
                    [
                        f"computador_id={row['id']}, usuario_logado={row['usuario_logado']!r}, "
                        f"nome_usuario={row['usuario_nome_completo']!r}"
                        for row in rows
                    ],
                    "Revise na próxima melhoria da importação; mais de um turno pode exigir múltiplos vínculos.",
                )

        if self.has_columns("computadores", "id", "responsavel") \
                and self.has_columns("usuarios", "id", "username", "nome") \
                and self.has_columns(table, "usuario_id", "computador_id"):
            rows = self.fetchall(
                """
                SELECT c.id, c.responsavel
                FROM computadores c
                WHERE TRIM(COALESCE(c.responsavel, '')) <> ''
                  AND EXISTS (SELECT 1 FROM usuario_computadores uc WHERE uc.computador_id = c.id)
                  AND NOT EXISTS (
                      SELECT 1
                      FROM usuario_computadores uc
                      JOIN usuarios u ON u.id = uc.usuario_id
                      WHERE uc.computador_id = c.id
                        AND (UPPER(TRIM(u.username)) = UPPER(TRIM(c.responsavel))
                             OR UPPER(TRIM(COALESCE(u.nome, ''))) = UPPER(TRIM(c.responsavel)))
                  )
                """
            )
            if rows:
                self.add(
                    "VINC-012",
                    SEVERITY_INFO,
                    "Vínculos usuário-computador",
                    "Responsável textual diferente dos usuários vinculados",
                    len(rows),
                    [f"computador_id={row['id']}, responsavel={row['responsavel']!r}" for row in rows],
                    "O campo responsável pode representar setor/equipe; valide antes de tratá-lo como inconsistência.",
                )

        self._check_whitespace(table, ["computador_host", "computador_nome"], "VINC-013")
        self._check_dates(table, CORE_DATE_FIELDS[table], "VINC-014", required={"criado_em", "atualizado_em"})

    def check_events(self) -> None:
        table = "eventos"
        if not self.has_table(table):
            return

        if self.has_columns(table, "id", "tipo", "descricao", "criado_em"):
            rows = self.fetchall(
                """
                SELECT id,
                       CASE
                           WHEN TRIM(COALESCE(tipo, '')) = '' THEN 'tipo'
                           WHEN TRIM(COALESCE(descricao, '')) = '' THEN 'descricao'
                           WHEN TRIM(COALESCE(criado_em, '')) = '' THEN 'criado_em'
                       END AS campo
                FROM eventos
                WHERE TRIM(COALESCE(tipo, '')) = ''
                   OR TRIM(COALESCE(descricao, '')) = ''
                   OR TRIM(COALESCE(criado_em, '')) = ''
                """
            )
            if rows:
                self.add(
                    "EVT-001",
                    SEVERITY_ERROR,
                    "Eventos",
                    "Campos obrigatórios vazios em eventos",
                    len(rows),
                    [f"evento_id={row['id']}, campo={row['campo']}" for row in rows],
                    "Preserve a trilha de auditoria e corrija somente após confirmar a origem dos registros.",
                )

        if self.has_columns(table, "id", "computador_id") and self.has_columns("computadores", "id"):
            rows = self.fetchall(
                """
                SELECT e.id, e.computador_id
                FROM eventos e
                LEFT JOIN computadores c ON c.id = e.computador_id
                WHERE e.computador_id IS NOT NULL AND c.id IS NULL
                """
            )
            if rows:
                self.add(
                    "EVT-002",
                    SEVERITY_ERROR,
                    "Eventos",
                    "Eventos apontando para computadores inexistentes",
                    len(rows),
                    [f"evento_id={row['id']}, computador_id={row['computador_id']}" for row in rows],
                    "Avalie definir computador_id como NULL preservando computador_nome, após backup e validação.",
                )

        if self.has_columns(table, "id", "usuario_id") and self.has_columns("usuarios", "id"):
            rows = self.fetchall(
                """
                SELECT e.id, e.usuario_id
                FROM eventos e
                LEFT JOIN usuarios u ON u.id = e.usuario_id
                WHERE e.usuario_id IS NOT NULL AND u.id IS NULL
                """
            )
            if rows:
                self.add(
                    "EVT-003",
                    SEVERITY_ERROR,
                    "Eventos",
                    "Eventos apontando para usuários inexistentes",
                    len(rows),
                    [f"evento_id={row['id']}, usuario_id={row['usuario_id']}" for row in rows],
                    "Preserve usuario_username e revise a referência somente após backup.",
                )

        self._check_dates(table, CORE_DATE_FIELDS[table], "EVT-004", required={"criado_em"})

    def _check_domain(
        self,
        table: str,
        column: str,
        allowed: set[str],
        code: str,
        title: str,
    ) -> None:
        if not self.has_columns(table, "id", column):
            return
        placeholders = ", ".join("?" for _ in allowed)
        rows = self.fetchall(
            f"""
            SELECT id, {column} AS value
            FROM {table}
            WHERE {column} IS NULL OR TRIM({column}) = '' OR {column} NOT IN ({placeholders})
            """,
            tuple(sorted(allowed)),
        )
        if rows:
            self.add(
                code,
                SEVERITY_ERROR,
                _section_for_table(table),
                title,
                len(rows),
                [f"id={row['id']}, valor={row['value']!r}" for row in rows],
                f"Valores permitidos: {', '.join(sorted(allowed))}.",
            )

    def _check_integer_domain(
        self,
        table: str,
        column: str,
        allowed: set[int],
        code: str,
        title: str,
        allow_null: bool = False,
    ) -> None:
        if not self.has_columns(table, "id", column):
            return
        placeholders = ", ".join("?" for _ in allowed)
        null_clause = "0" if allow_null else f"{column} IS NULL"
        rows = self.fetchall(
            f"""
            SELECT id, {column} AS value
            FROM {table}
            WHERE ({null_clause}) OR ({column} IS NOT NULL AND {column} NOT IN ({placeholders}))
            """,
            tuple(sorted(allowed)),
        )
        if rows:
            self.add(
                code,
                SEVERITY_ERROR,
                _section_for_table(table),
                title,
                len(rows),
                [f"id={row['id']}, valor={row['value']!r}" for row in rows],
                f"Valores permitidos: {', '.join(str(value) for value in sorted(allowed))}"
                + (" ou vazio." if allow_null else "."),
            )

    def _check_duplicate_column(
        self,
        table: str,
        column: str,
        code: str,
        severity: str,
        title: str,
        ignore_placeholders: bool = False,
    ) -> None:
        if not self.has_columns(table, "id", column):
            return
        rows = self.fetchall(
            f"SELECT id, {column} AS value FROM {table} WHERE TRIM(COALESCE({column}, '')) <> ''"
        )
        groups: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for row in rows:
            normalized = _normalize_key(row["value"])
            if not normalized:
                continue
            if ignore_placeholders and normalized in PLACEHOLDER_VALUES:
                continue
            groups[normalized].append(row)
        duplicates = [items for items in groups.values() if len(items) > 1]
        if not duplicates:
            return
        details = []
        for items in sorted(duplicates, key=len, reverse=True):
            ids = ",".join(str(item["id"]) for item in items)
            details.append(f"valor={items[0]['value']!r}, quantidade={len(items)}, ids={ids}")
        self.add(
            code,
            severity,
            _section_for_table(table),
            title,
            len(duplicates),
            details,
            "Revise os registros antes de consolidar; valores iguais podem representar equipamentos distintos em alguns casos.",
        )

    def _check_sector_variants(self) -> None:
        if not self.has_columns("computadores", "id", "setor"):
            return
        rows = self.fetchall(
            "SELECT id, setor FROM computadores WHERE TRIM(COALESCE(setor, '')) <> ''"
        )
        variants: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
        for row in rows:
            display = _normalize_spaces(str(row["setor"] or ""))
            variants[display.casefold()][display].append(int(row["id"]))
        conflicts = [(key, values) for key, values in variants.items() if len(values) > 1]
        if conflicts:
            details = []
            for _key, values in conflicts:
                parts = [f"{variant!r} (ids={','.join(map(str, ids))})" for variant, ids in values.items()]
                details.append(" | ".join(parts))
            self.add(
                "PC-019",
                SEVERITY_WARNING,
                "Computadores",
                "Setores duplicados apenas por capitalização ou espaços",
                len(conflicts),
                details,
                "Escolha uma grafia oficial para cada setor na futura normalização.",
            )

    def _check_field_lengths(self, table: str, limits: dict[str, int], code: str) -> None:
        if not self.has_table(table):
            return
        problems: list[str] = []
        total = 0
        for column, limit in limits.items():
            if not self.has_columns(table, "id", column):
                continue
            rows = self.fetchall(
                f"SELECT id, LENGTH({column}) AS size FROM {table} WHERE LENGTH(COALESCE({column}, '')) > ?",
                (limit,),
            )
            total += len(rows)
            problems.extend(f"id={row['id']}, campo={column}, tamanho={row['size']}, limite={limit}" for row in rows)
        if problems:
            self.add(
                code,
                SEVERITY_WARNING,
                _section_for_table(table),
                "Campos acima dos limites atuais da interface",
                total,
                problems,
                "Revise os valores antes de aplicar a padronização centralizada do PC-052.",
            )

    def _check_whitespace(self, table: str, columns: Iterable[str], code: str) -> None:
        if not self.has_table(table):
            return
        details: list[str] = []
        total = 0
        for column in columns:
            if not self.has_columns(table, "id", column):
                continue
            rows = self.fetchall(
                f"""
                SELECT id, {column} AS value
                FROM {table}
                WHERE {column} IS NOT NULL
                  AND ({column} <> TRIM({column}) OR INSTR({column}, '  ') > 0)
                """
            )
            total += len(rows)
            details.extend(
                f"id={row['id']}, campo={column}, valor={_preview(row['value'])!r}" for row in rows
            )
        if details:
            self.add(
                code,
                SEVERITY_WARNING,
                _section_for_table(table),
                "Valores com espaços excedentes",
                total,
                details,
                "Remova espaços nas extremidades e repetições internas durante a futura normalização.",
            )

    def _check_dates(
        self,
        table: str,
        columns: Iterable[str],
        code: str,
        required: set[str] | None = None,
    ) -> None:
        required = required or set()
        invalid: list[str] = []
        for column in columns:
            if not self.has_columns(table, "id", column):
                continue
            rows = self.fetchall(f"SELECT id, {column} AS value FROM {table}")
            for row in rows:
                value = str(row["value"] or "").strip()
                if not value:
                    if column in required:
                        invalid.append(f"id={row['id']}, campo={column}, valor vazio")
                    continue
                if not _is_datetime(value):
                    invalid.append(f"id={row['id']}, campo={column}, valor={value!r}")
        if invalid:
            self.add(
                code,
                SEVERITY_WARNING,
                _section_for_table(table),
                "Datas internas vazias ou fora do formato ISO esperado",
                len(invalid),
                invalid,
                "Padronize datas internas como YYYY-MM-DD HH:MM:SS sem alterar datas técnicas do Inventário TI.",
            )


def _section_for_table(table: str) -> str:
    return {
        "computadores": "Computadores",
        "usuarios": "Usuários",
        "usuario_computadores": "Vínculos usuário-computador",
        "grupos": "Grupos de acesso",
        "grupo_setores": "Setores dos grupos",
        "grupo_categorias": "Categorias dos grupos",
        "usuario_grupos": "Vínculos usuário-grupo",
        "configuracoes_operacionais": "Configurações operacionais",
        "eventos": "Eventos",
    }.get(table, table)


def _normalize_spaces(value: str) -> str:
    return SPACE_PATTERN.sub(" ", value.strip())


def _normalize_key(value: Any) -> str:
    return _normalize_spaces(str(value or "")).casefold()


def _preview(value: Any, limit: int = 100) -> str:
    text = str(value or "").replace("\r", "\\r").replace("\n", "\\n")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _is_ipv4(value: str) -> bool:
    try:
        return isinstance(ipaddress.ip_address(value), ipaddress.IPv4Address)
    except ValueError:
        return False


def _is_datetime(value: str) -> bool:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        datetime.fromisoformat(normalized)
        return True
    except ValueError:
        return False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _open_read_only(path: Path) -> sqlite3.Connection:
    # Sem WAL pendente, immutable evita até a criação de arquivos auxiliares -wal/-shm.
    # Se houver WAL, o modo ro normal é necessário para considerar os dados mais recentes.
    wal_path = Path(str(path) + "-wal")
    query = "mode=ro" if wal_path.exists() else "mode=ro&immutable=1"
    uri = f"{path.resolve().as_uri()}?{query}"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def _table_counts(conn: sqlite3.Connection, tables: Iterable[str]) -> dict[str, int]:
    result: dict[str, int] = {}
    existing = {str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in tables:
        if table in existing:
            result[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    return result


def _render_text(report: AuditReport, max_details: int) -> str:
    lines = [
        "AUDITORIA SOMENTE LEITURA DO BANCO SQLITE",
        "=" * 56,
        f"Gerado em: {report.generated_at}",
        f"Banco: {report.database}",
        f"Tamanho: {report.database_size_bytes} bytes",
        "",
        "Registros por tabela:",
    ]
    for table, count in report.table_counts.items():
        lines.append(f"- {table}: {count}")

    summary = report.summary()
    lines.extend(
        [
            "",
            "Resumo dos achados:",
            f"- Erros: {summary.get(SEVERITY_ERROR, 0)}",
            f"- Atenções: {summary.get(SEVERITY_WARNING, 0)}",
            f"- Informações: {summary.get(SEVERITY_INFO, 0)}",
            "",
        ]
    )

    if not report.findings:
        lines.append("[OK] Nenhuma inconsistência foi encontrada nas verificações executadas.")
    else:
        current_section = ""
        for finding in report.findings:
            if finding.section != current_section:
                current_section = finding.section
                lines.extend([current_section, "-" * len(current_section)])
            lines.append(f"[{finding.severity}] {finding.code} — {finding.title} (quantidade: {finding.count})")
            for detail in finding.details[:max_details]:
                lines.append(f"  - {detail}")
            omitted = finding.count - min(finding.count, len(finding.details[:max_details]))
            if omitted > 0:
                lines.append(f"  - ... {omitted} ocorrência(s) adicional(is) não exibida(s)")
            if finding.recommendation:
                lines.append(f"  Recomendação: {finding.recommendation}")
            lines.append("")

    lines.extend(
        [
            "Garantia de somente leitura:",
            f"- Hash antes: {report.hash_before}",
            f"- Hash depois: {report.hash_after}",
            f"- Banco inalterado: {'SIM' if report.database_unchanged else 'NÃO'}",
            "",
            "Nenhuma correção foi executada automaticamente.",
        ]
    )
    return "\n".join(lines)


def _render_json(report: AuditReport) -> str:
    payload = asdict(report)
    payload["summary"] = report.summary()
    return json.dumps(payload, ensure_ascii=False, indent=2)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audita o banco SQLite em modo somente leitura, sem corrigir registros.",
    )
    parser.add_argument(
        "--banco",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"Caminho do SQLite. Padrão: {DEFAULT_DB_PATH}",
    )
    parser.add_argument(
        "--saida",
        type=Path,
        help="Arquivo opcional para salvar o relatório. O banco continua somente leitura.",
    )
    parser.add_argument(
        "--formato",
        choices=("texto", "json"),
        default="texto",
        help="Formato do relatório exibido e salvo.",
    )
    parser.add_argument(
        "--max-detalhes",
        type=int,
        default=20,
        help="Máximo de exemplos exibidos por achado. Padrão: 20.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    db_path = args.banco.expanduser().resolve()
    max_details = max(1, args.max_detalhes)

    if not db_path.exists() or not db_path.is_file():
        print(f"ERRO: banco não encontrado: {db_path}", file=sys.stderr)
        return 2

    try:
        hash_before = _sha256(db_path)
        size_before = db_path.stat().st_size
        conn = _open_read_only(db_path)
        try:
            counts = _table_counts(conn, EXPECTED_SCHEMA)
            auditor = Auditor(conn, max_details=max_details)
            auditor.run()
        finally:
            conn.close()
        hash_after = _sha256(db_path)
    except (OSError, sqlite3.Error) as exc:
        print(f"ERRO: não foi possível concluir a auditoria somente leitura: {exc}", file=sys.stderr)
        return 2

    report = AuditReport(
        database=str(db_path),
        generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        database_size_bytes=size_before,
        table_counts=counts,
        findings=auditor.findings,
        database_unchanged=hash_before == hash_after,
        hash_before=hash_before,
        hash_after=hash_after,
    )

    if not report.database_unchanged:
        report.findings.insert(
            0,
            Finding(
                code="SEG-001",
                severity=SEVERITY_ERROR,
                section="Somente leitura",
                title="O arquivo do banco mudou durante a auditoria",
                count=1,
                details=[],
                recommendation="Interrompa o uso e verifique se outro processo alterou o banco durante a execução.",
            ),
        )

    output = _render_json(report) if args.formato == "json" else _render_text(report, max_details)
    print(output)

    if args.saida:
        output_path = args.saida.expanduser().resolve()
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(output + "\n", encoding="utf-8")
            print(f"\nRelatório salvo em: {output_path}", file=sys.stderr)
        except OSError as exc:
            print(f"ERRO: não foi possível salvar o relatório: {exc}", file=sys.stderr)
            return 2

    summary = report.summary()
    if summary.get(SEVERITY_ERROR, 0) > 0:
        return 2
    if summary.get(SEVERITY_WARNING, 0) > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())