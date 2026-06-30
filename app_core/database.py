import json
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from flask import g, has_app_context
from werkzeug.security import generate_password_hash

from app_core.config import (
    BACKUP_DIR,
    BACKUP_KEEP_LAST,
    DB_PATH,
    INITIAL_ADMIN_PASSWORD,
    INITIAL_ADMIN_USER,
    INITIAL_VIEWER_PASSWORD,
    INITIAL_VIEWER_USER,
    SQLITE_BUSY_TIMEOUT_MS,
    SQLITE_TIMEOUT_SECONDS,
)
from app_core.security import validate_initial_credentials
from app_core.utils import normalize_search_text, now_str


def _open_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=SQLITE_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    try:
        conn.create_function("NORMALIZE_SEARCH", 1, normalize_search_text, deterministic=True)
    except (TypeError, sqlite3.NotSupportedError):
        # Compatibilidade com versões antigas do SQLite/Python.
        conn.create_function("NORMALIZE_SEARCH", 1, normalize_search_text)
    conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


class ManagedConnection:
    """Context manager compatível com o padrão atual `with get_db() as conn`.

    Dentro de uma request Flask, reutiliza uma conexão guardada em `g` e fecha
    apenas no teardown. Fora de request, abre e fecha a conexão no próprio `with`.
    """

    def __init__(self) -> None:
        self._request_scoped = has_app_context()
        self._conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> sqlite3.Connection:
        if self._request_scoped:
            conn = getattr(g, "_sqlite_db", None)
            if conn is None:
                conn = _open_connection()
                g._sqlite_db = conn
            self._conn = conn
            return conn

        self._conn = _open_connection()
        return self._conn

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self._conn:
            return
        if exc_type:
            self._conn.rollback()
        if not self._request_scoped:
            self._conn.close()


def get_db() -> ManagedConnection:
    return ManagedConnection()


def close_db(_exception=None) -> None:
    conn = getattr(g, "_sqlite_db", None)
    if conn is not None:
        g._sqlite_db = None
        conn.close()


def register_database_hooks(app) -> None:
    app.teardown_appcontext(close_db)


def ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def create_indexes(conn: sqlite3.Connection) -> None:
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_computadores_ativo ON computadores(ativo)",
        "CREATE INDEX IF NOT EXISTS idx_computadores_ping_ativo ON computadores(ativo, ping_ativo)",
        "CREATE INDEX IF NOT EXISTS idx_computadores_status_vnc ON computadores(status, vnc_status)",
        "CREATE INDEX IF NOT EXISTS idx_computadores_categoria_setor ON computadores(categoria, setor)",
        "CREATE INDEX IF NOT EXISTS idx_computadores_tipo_dispositivo ON computadores(tipo_dispositivo)",
        "CREATE INDEX IF NOT EXISTS idx_computadores_host ON computadores(host)",
        "CREATE INDEX IF NOT EXISTS idx_computadores_ip ON computadores(ip)",
        "CREATE INDEX IF NOT EXISTS idx_computadores_nome ON computadores(nome)",
        "CREATE INDEX IF NOT EXISTS idx_computadores_ultimo_check ON computadores(ultimo_check)",
        "CREATE INDEX IF NOT EXISTS idx_usuarios_tipo_perfil ON usuarios(tipo_usuario, perfil)",
        "CREATE INDEX IF NOT EXISTS idx_usuarios_ativo ON usuarios(ativo)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_computadores_usuario ON usuario_computadores(usuario_id)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_computadores_computador ON usuario_computadores(computador_id)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_computadores_host ON usuario_computadores(computador_host)",
        "CREATE INDEX IF NOT EXISTS idx_grupos_ativo ON grupos(ativo)",
        "CREATE INDEX IF NOT EXISTS idx_grupo_setores_grupo ON grupo_setores(grupo_id)",
        "CREATE INDEX IF NOT EXISTS idx_grupo_setores_setor ON grupo_setores(setor)",
        "CREATE INDEX IF NOT EXISTS idx_grupo_categorias_grupo ON grupo_categorias(grupo_id)",
        "CREATE INDEX IF NOT EXISTS idx_grupo_categorias_categoria ON grupo_categorias(categoria)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_grupos_usuario ON usuario_grupos(usuario_id)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_grupos_grupo ON usuario_grupos(grupo_id)",
        "CREATE INDEX IF NOT EXISTS idx_eventos_criado_em ON eventos(criado_em)",
        "CREATE INDEX IF NOT EXISTS idx_eventos_computador ON eventos(computador_id)",
        "CREATE INDEX IF NOT EXISTS idx_eventos_tipo ON eventos(tipo)",
        "CREATE INDEX IF NOT EXISTS idx_config_operacionais_atualizado_por ON configuracoes_operacionais(atualizado_por)",
        "CREATE INDEX IF NOT EXISTS idx_inventario_execucoes_status ON inventario_execucoes(status, id)",
        "CREATE INDEX IF NOT EXISTS idx_inventario_execucoes_data ON inventario_execucoes(solicitado_em)",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_inventario_execucoes_agendamento ON inventario_execucoes(chave_agendamento) WHERE chave_agendamento IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_inventario_itens_execucao_status ON inventario_execucao_itens(execucao_id, status, id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_inventario_itens_execucao_computador ON inventario_execucao_itens(execucao_id, computador)",
        "CREATE INDEX IF NOT EXISTS idx_inventario_alteracoes_status_data ON inventario_alteracoes_pendentes(status, coletado_em)",
        "CREATE INDEX IF NOT EXISTS idx_inventario_alteracoes_computador ON inventario_alteracoes_pendentes(computador_id, status)",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_inventario_alteracoes_pendente_unica ON inventario_alteracoes_pendentes(computador_id, campo) WHERE status = 'pendente'",
        "CREATE INDEX IF NOT EXISTS idx_inventario_saude_estado_severidade ON inventario_saude_ocorrencias(estado, severidade, ultima_deteccao_em)",
        "CREATE INDEX IF NOT EXISTS idx_inventario_saude_computador ON inventario_saude_ocorrencias(computador_id, estado)",
        "CREATE INDEX IF NOT EXISTS idx_inventario_saude_regra ON inventario_saude_ocorrencias(regra_chave, estado)",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_inventario_saude_aberta_unica ON inventario_saude_ocorrencias(computador_id, regra_chave) WHERE estado = 'aberta'",
        "CREATE INDEX IF NOT EXISTS idx_ping_amostras_computador_data ON ping_amostras(computador_id, criado_em)",
        "CREATE INDEX IF NOT EXISTS idx_ping_amostras_data ON ping_amostras(criado_em)",
        "CREATE INDEX IF NOT EXISTS idx_ping_amostras_resultado ON ping_amostras(pacotes_recebidos, criado_em)",
        "CREATE INDEX IF NOT EXISTS idx_ping_estados_computador_data ON ping_monitoramento_estados(computador_id, criado_em)",
        "CREATE INDEX IF NOT EXISTS idx_ping_estados_data ON ping_monitoramento_estados(criado_em)",
        "CREATE INDEX IF NOT EXISTS idx_alerta_regras_ativo_tipo ON alerta_regras(ativo, tipo_problema)",
        "CREATE INDEX IF NOT EXISTS idx_alerta_incidentes_estado ON alerta_incidentes(estado, atualizado_em)",
        "CREATE INDEX IF NOT EXISTS idx_alerta_incidentes_regra_pc ON alerta_incidentes(regra_id, computador_id, criado_em)",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_alerta_incidentes_chave_ativa ON alerta_incidentes(chave_ativa) WHERE chave_ativa IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_alerta_notificacoes_data ON alerta_notificacoes(criado_em)",
        "CREATE INDEX IF NOT EXISTS idx_alerta_notificacoes_incidente ON alerta_notificacoes(incidente_id, criado_em)",
        "CREATE INDEX IF NOT EXISTS idx_alerta_notificacoes_canal_status ON alerta_notificacoes(canal, status, id)",
        "CREATE INDEX IF NOT EXISTS idx_alerta_notificacoes_fila_teams ON alerta_notificacoes(canal, status, proxima_tentativa_em, id)",
        "CREATE INDEX IF NOT EXISTS idx_alerta_silenciamentos_periodo ON alerta_silenciamentos(ativo, inicio_em, fim_em)",
    ]
    for sql in indexes:
        conn.execute(sql)


def purge_old_events(conn: sqlite3.Connection) -> int:
    from app_core.operational_settings import get_operational_values

    settings = get_operational_values(
        conn,
        ["EVENT_RETENTION_DAYS", "EVENT_RETENTION_MAX_ROWS"],
    )
    retention_days = int(settings["EVENT_RETENTION_DAYS"])
    retention_max_rows = int(settings["EVENT_RETENTION_MAX_ROWS"])

    removed = 0
    if retention_days > 0:
        cutoff = datetime.now() - timedelta(days=retention_days)
        result = conn.execute(
            "DELETE FROM eventos WHERE criado_em < ?",
            (cutoff.strftime("%Y-%m-%d %H:%M:%S"),),
        )
        removed += result.rowcount or 0

    if retention_max_rows > 0:
        result = conn.execute(
            """
            DELETE FROM eventos
            WHERE id NOT IN (
                SELECT id FROM eventos ORDER BY id DESC LIMIT ?
            )
            """,
            (retention_max_rows,),
        )
        removed += result.rowcount or 0

    return removed


def backup_database(backup_dir: Path = BACKUP_DIR, keep_last: int = BACKUP_KEEP_LAST) -> Path:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Banco não encontrado: {DB_PATH}")

    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"monitoramento_{stamp}.db"

    source = sqlite3.connect(DB_PATH, timeout=SQLITE_TIMEOUT_SECONDS)
    try:
        destination = sqlite3.connect(backup_path)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()

    # Também copia os arquivos WAL/SHM se existirem apenas como segurança adicional operacional.
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(DB_PATH) + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, backup_dir / f"monitoramento_{stamp}.db{suffix}")

    if keep_last > 0:
        backups = sorted(backup_dir.glob("monitoramento_*.db"), reverse=True)
        for old_backup in backups[keep_last:]:
            old_backup.unlink(missing_ok=True)
            for suffix in ("-wal", "-shm"):
                Path(str(old_backup) + suffix).unlink(missing_ok=True)

    return backup_path


def init_db() -> None:
    DB_PATH.parent.mkdir(exist_ok=True)
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS computadores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                host TEXT,
                setor TEXT NOT NULL,
                categoria TEXT DEFAULT 'Produção',
                celula TEXT,
                modo_acesso TEXT DEFAULT 'auto',
                ip TEXT NOT NULL,
                porta_vnc INTEGER NOT NULL DEFAULT 5900,
                websockify_port INTEGER,
                vnc_password_slot INTEGER,
                vnc_password_slot_validado_em TEXT,
                vnc_password_slot_falhas INTEGER NOT NULL DEFAULT 0,
                vnc_password_slot_ultima_falha TEXT,
                vnc_password_slot_ultimo_erro TEXT,
                sistema_operacional TEXT,
                tipo_dispositivo TEXT DEFAULT 'Não informado',
                criticidade TEXT DEFAULT 'Normal',
                responsavel TEXT,
                observacao TEXT,
                fabricante TEXT,
                modelo TEXT,
                numero_serie TEXT,
                mac TEXT,
                velocidade_rede TEXT,
                placa_rede TEXT,
                usuario_logado TEXT,
                usuario_nome_completo TEXT,
                versao_so TEXT,
                data_instalacao_so TEXT,
                ultimo_boot TEXT,
                tempo_inicializacao TEXT,
                tempo_total_ligado TEXT,
                processador TEXT,
                placa_video TEXT,
                qtd_monitores TEXT,
                monitores TEXT,
                total_gb_ram TEXT,
                tipo_armazenamento TEXT,
                disco_c_total_gb TEXT,
                disco_c_livre_gb TEXT,
                ultima_importacao_inventario TEXT,
                ativo INTEGER NOT NULL DEFAULT 1,
                ping_ativo INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'desconhecido',
                vnc_status TEXT NOT NULL DEFAULT 'desconhecido',
                ultimo_check TEXT,
                ultimo_online TEXT,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            )
            """
        )
        for col, definition in [
            ("host", "TEXT"),
            ("categoria", "TEXT DEFAULT 'Produção'"),
            ("modo_acesso", "TEXT DEFAULT 'auto'"),
            ("websockify_port", "INTEGER"),
            ("vnc_password_slot", "INTEGER"),
            ("vnc_password_slot_validado_em", "TEXT"),
            ("vnc_password_slot_falhas", "INTEGER NOT NULL DEFAULT 0"),
            ("vnc_password_slot_ultima_falha", "TEXT"),
            ("vnc_password_slot_ultimo_erro", "TEXT"),
            ("sistema_operacional", "TEXT"),
            ("tipo_dispositivo", "TEXT DEFAULT 'Não informado'"),
            ("criticidade", "TEXT DEFAULT 'Normal'"),
            ("responsavel", "TEXT"),
            ("observacao", "TEXT"),
            ("fabricante", "TEXT"),
            ("modelo", "TEXT"),
            ("numero_serie", "TEXT"),
            ("mac", "TEXT"),
            ("velocidade_rede", "TEXT"),
            ("placa_rede", "TEXT"),
            ("usuario_logado", "TEXT"),
            ("usuario_nome_completo", "TEXT"),
            ("versao_so", "TEXT"),
            ("data_instalacao_so", "TEXT"),
            ("ultimo_boot", "TEXT"),
            ("tempo_inicializacao", "TEXT"),
            ("tempo_total_ligado", "TEXT"),
            ("processador", "TEXT"),
            ("placa_video", "TEXT"),
            ("qtd_monitores", "TEXT"),
            ("monitores", "TEXT"),
            ("total_gb_ram", "TEXT"),
            ("tipo_armazenamento", "TEXT"),
            ("disco_c_total_gb", "TEXT"),
            ("disco_c_livre_gb", "TEXT"),
            ("ultima_importacao_inventario", "TEXT"),
            ("ativo", "INTEGER NOT NULL DEFAULT 1"),
            ("ping_ativo", "INTEGER NOT NULL DEFAULT 1"),
            ("status", "TEXT NOT NULL DEFAULT 'desconhecido'"),
            ("vnc_status", "TEXT NOT NULL DEFAULT 'desconhecido'"),
            ("ultimo_check", "TEXT"),
            ("ultimo_online", "TEXT"),
            ("criado_em", "TEXT NOT NULL DEFAULT ''"),
            ("atualizado_em", "TEXT NOT NULL DEFAULT ''"),
        ]:
            ensure_column(conn, "computadores", col, definition)

        conn.execute("UPDATE computadores SET host = ip WHERE host IS NULL OR TRIM(host) = ''")
        conn.execute("UPDATE computadores SET categoria = 'Produção' WHERE categoria IS NULL OR TRIM(categoria) = ''")
        conn.execute("UPDATE computadores SET tipo_dispositivo = 'Não informado' WHERE tipo_dispositivo IS NULL OR TRIM(tipo_dispositivo) = ''")
        conn.execute("UPDATE computadores SET modo_acesso = 'auto' WHERE modo_acesso IS NULL OR TRIM(modo_acesso) = ''")
        conn.execute("UPDATE computadores SET criticidade = 'Normal' WHERE criticidade IS NULL OR TRIM(criticidade) = ''")
        conn.execute("UPDATE computadores SET ping_ativo = 1 WHERE ping_ativo IS NULL")
        conn.execute("UPDATE computadores SET websockify_port = NULL")
        conn.execute(
            "UPDATE computadores SET vnc_password_slot_falhas = 0 "
            "WHERE vnc_password_slot_falhas IS NULL OR vnc_password_slot_falhas < 0"
        )
        conn.execute(
            """
            UPDATE computadores
               SET vnc_password_slot_validado_em = NULL,
                   vnc_password_slot_falhas = 0,
                   vnc_password_slot_ultima_falha = NULL,
                   vnc_password_slot_ultimo_erro = NULL
             WHERE vnc_password_slot IS NULL
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                nome TEXT,
                perfil TEXT NOT NULL DEFAULT 'visualizador',
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT,
                ultimo_login TEXT,
                force_password_change INTEGER NOT NULL DEFAULT 0,
                tipo_usuario TEXT DEFAULT 'sistema',
                origem TEXT,
                computador_host TEXT
            )
            """
        )
        ensure_column(conn, "usuarios", "atualizado_em", "TEXT")
        ensure_column(conn, "usuarios", "force_password_change", "INTEGER NOT NULL DEFAULT 0")
        ensure_column(conn, "usuarios", "tipo_usuario", "TEXT DEFAULT 'sistema'")
        ensure_column(conn, "usuarios", "origem", "TEXT")
        ensure_column(conn, "usuarios", "computador_host", "TEXT")
        conn.execute("UPDATE usuarios SET tipo_usuario = 'sistema' WHERE tipo_usuario IS NULL OR TRIM(tipo_usuario) = ''")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usuario_computadores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario_id INTEGER NOT NULL,
                computador_id INTEGER,
                computador_host TEXT NOT NULL,
                computador_nome TEXT,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                UNIQUE(usuario_id, computador_host),
                FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE,
                FOREIGN KEY (computador_id) REFERENCES computadores(id) ON DELETE SET NULL
            )
            """
        )
        ensure_column(conn, "usuario_computadores", "computador_id", "INTEGER")
        ensure_column(conn, "usuario_computadores", "computador_nome", "TEXT")
        ensure_column(conn, "usuario_computadores", "atualizado_em", "TEXT NOT NULL DEFAULT ''")

        usuarios_legados = conn.execute(
            """
            SELECT id, computador_host
            FROM usuarios
            WHERE COALESCE(tipo_usuario, 'sistema') = 'computador'
              AND computador_host IS NOT NULL
              AND TRIM(computador_host) <> ''
            """
        ).fetchall()
        for usuario_legado in usuarios_legados:
            host_legado = (usuario_legado["computador_host"] or "").strip()
            pc_legado = conn.execute(
                "SELECT id, nome FROM computadores WHERE UPPER(host) = UPPER(?) LIMIT 1",
                (host_legado,),
            ).fetchone()
            conn.execute(
                """
                INSERT OR IGNORE INTO usuario_computadores
                (usuario_id, computador_id, computador_host, computador_nome, criado_em, atualizado_em)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    usuario_legado["id"],
                    pc_legado["id"] if pc_legado else None,
                    host_legado,
                    pc_legado["nome"] if pc_legado else host_legado,
                    now_str(),
                    now_str(),
                ),
            )


        conn.execute(
            """
            UPDATE usuario_computadores
            SET computador_id = (
                    SELECT c.id
                    FROM computadores c
                    WHERE UPPER(COALESCE(c.host, '')) = UPPER(usuario_computadores.computador_host)
                       OR UPPER(COALESCE(c.nome, '')) = UPPER(usuario_computadores.computador_host)
                    LIMIT 1
                ),
                computador_nome = COALESCE(
                    (
                        SELECT c.nome
                        FROM computadores c
                        WHERE UPPER(COALESCE(c.host, '')) = UPPER(usuario_computadores.computador_host)
                           OR UPPER(COALESCE(c.nome, '')) = UPPER(usuario_computadores.computador_host)
                        LIMIT 1
                    ),
                    computador_nome
                )
            WHERE computador_id IS NULL
            """
        )

        group_columns_before = {row[1] for row in conn.execute("PRAGMA table_info(grupos)").fetchall()}
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS grupos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
                descricao TEXT,
                ativo INTEGER NOT NULL DEFAULT 1,
                permitir_vnc INTEGER NOT NULL DEFAULT 0,
                modos_permitidos TEXT NOT NULL DEFAULT 'compacto',
                filtro_categoria TEXT,
                filtro_setor TEXT,
                filtro_setores TEXT NOT NULL DEFAULT '[]',
                filtro_status TEXT,
                filtro_modo TEXT NOT NULL DEFAULT 'compacto',
                filtro_ordem TEXT NOT NULL DEFAULT 'problemas',
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            )
            """
        )
        ensure_column(conn, "grupos", "descricao", "TEXT")
        ensure_column(conn, "grupos", "ativo", "INTEGER NOT NULL DEFAULT 1")
        ensure_column(conn, "grupos", "permitir_vnc", "INTEGER NOT NULL DEFAULT 0")
        ensure_column(conn, "grupos", "modos_permitidos", "TEXT NOT NULL DEFAULT 'compacto'")
        ensure_column(conn, "grupos", "filtro_categoria", "TEXT")
        ensure_column(conn, "grupos", "filtro_setor", "TEXT")
        ensure_column(conn, "grupos", "filtro_setores", "TEXT NOT NULL DEFAULT '[]'")
        ensure_column(conn, "grupos", "filtro_status", "TEXT")
        ensure_column(conn, "grupos", "filtro_modo", "TEXT NOT NULL DEFAULT 'compacto'")
        ensure_column(conn, "grupos", "filtro_ordem", "TEXT NOT NULL DEFAULT 'problemas'")
        ensure_column(conn, "grupos", "criado_em", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "grupos", "atualizado_em", "TEXT NOT NULL DEFAULT ''")
        if "modos_permitidos" not in group_columns_before:
            conn.execute(
                """
                UPDATE grupos
                SET modos_permitidos = CASE WHEN permitir_vnc = 1 THEN 'ambos' ELSE 'compacto' END
                """
            )
        conn.execute(
            """
            UPDATE grupos
            SET modos_permitidos = CASE WHEN permitir_vnc = 1 THEN 'ambos' ELSE 'compacto' END
            WHERE modos_permitidos IS NULL
               OR TRIM(modos_permitidos) = ''
               OR modos_permitidos NOT IN ('compacto', 'vnc', 'ambos')
            """
        )

        group_filter_rows = conn.execute(
            "SELECT id, filtro_setor, filtro_setores FROM grupos"
        ).fetchall()
        for group_filter_row in group_filter_rows:
            raw_sectors = str(group_filter_row["filtro_setores"] or "").strip()
            parsed_sectors = []
            if raw_sectors:
                try:
                    parsed = json.loads(raw_sectors)
                    if isinstance(parsed, list):
                        parsed_sectors = [str(item or "").strip() for item in parsed if str(item or "").strip()]
                except (TypeError, ValueError):
                    parsed_sectors = []

            legacy_sector = str(group_filter_row["filtro_setor"] or "").strip()
            if not parsed_sectors and legacy_sector:
                parsed_sectors = [legacy_sector]

            normalized_sectors = []
            seen_sector_keys = set()
            for sector in parsed_sectors:
                key = sector.casefold()
                if key in seen_sector_keys:
                    continue
                seen_sector_keys.add(key)
                normalized_sectors.append(sector)

            encoded_sectors = json.dumps(normalized_sectors, ensure_ascii=False)
            legacy_value = normalized_sectors[0] if len(normalized_sectors) == 1 else ""
            if raw_sectors != encoded_sectors or legacy_sector != legacy_value:
                conn.execute(
                    "UPDATE grupos SET filtro_setor = ?, filtro_setores = ? WHERE id = ?",
                    (legacy_value, encoded_sectors, group_filter_row["id"]),
                )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS grupo_setores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                grupo_id INTEGER NOT NULL,
                setor TEXT NOT NULL COLLATE NOCASE,
                criado_em TEXT NOT NULL,
                UNIQUE(grupo_id, setor),
                FOREIGN KEY (grupo_id) REFERENCES grupos(id) ON DELETE CASCADE
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS grupo_categorias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                grupo_id INTEGER NOT NULL,
                categoria TEXT NOT NULL COLLATE NOCASE,
                criado_em TEXT NOT NULL,
                UNIQUE(grupo_id, categoria),
                FOREIGN KEY (grupo_id) REFERENCES grupos(id) ON DELETE CASCADE
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usuario_grupos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario_id INTEGER NOT NULL,
                grupo_id INTEGER NOT NULL,
                criado_em TEXT NOT NULL,
                UNIQUE(usuario_id, grupo_id),
                FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE,
                FOREIGN KEY (grupo_id) REFERENCES grupos(id) ON DELETE CASCADE
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS wallboard_preferencias (
                usuario_id INTEGER PRIMARY KEY,
                categoria TEXT,
                setor TEXT,
                setores TEXT NOT NULL DEFAULT '[]',
                status TEXT,
                modo TEXT NOT NULL DEFAULT 'compacto',
                ordem TEXT NOT NULL DEFAULT 'problemas',
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE
            )
            """
        )

        ensure_column(conn, "wallboard_preferencias", "setores", "TEXT NOT NULL DEFAULT '[]'")
        preference_rows = conn.execute(
            "SELECT usuario_id, setor, setores FROM wallboard_preferencias"
        ).fetchall()
        for preference_row in preference_rows:
            raw_sectors = str(preference_row["setores"] or "").strip()
            has_saved_list = False
            if raw_sectors:
                try:
                    parsed_sectors = json.loads(raw_sectors)
                    has_saved_list = isinstance(parsed_sectors, list) and any(
                        str(item or "").strip() for item in parsed_sectors
                    )
                except (TypeError, ValueError):
                    has_saved_list = False
            legacy_sector = str(preference_row["setor"] or "").strip()
            if not has_saved_list and legacy_sector:
                conn.execute(
                    "UPDATE wallboard_preferencias SET setores = ? WHERE usuario_id = ?",
                    (json.dumps([legacy_sector], ensure_ascii=False), preference_row["usuario_id"]),
                )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS configuracoes_operacionais (
                chave TEXT PRIMARY KEY,
                valor TEXT NOT NULL,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                atualizado_por INTEGER,
                FOREIGN KEY (atualizado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventario_configuracao (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                ativo INTEGER NOT NULL DEFAULT 0,
                horario_1 TEXT NOT NULL DEFAULT '07:00',
                horario_2 TEXT NOT NULL DEFAULT '13:00',
                dias_semana TEXT NOT NULL DEFAULT '0,1,2,3,4',
                create_new INTEGER NOT NULL DEFAULT 1,
                update_nome INTEGER NOT NULL DEFAULT 0,
                update_ip INTEGER NOT NULL DEFAULT 1,
                update_responsavel INTEGER NOT NULL DEFAULT 0,
                update_sistema INTEGER NOT NULL DEFAULT 1,
                update_tecnicos INTEGER NOT NULL DEFAULT 1,
                import_users INTEGER NOT NULL DEFAULT 0,
                somente_ip_valido INTEGER NOT NULL DEFAULT 1,
                default_setor TEXT NOT NULL DEFAULT 'Inventário',
                default_celula TEXT NOT NULL DEFAULT '',
                default_criticidade TEXT NOT NULL DEFAULT 'Normal',
                default_porta INTEGER NOT NULL DEFAULT 5900,
                default_ativo INTEGER NOT NULL DEFAULT 1,
                atualizado_em TEXT NOT NULL,
                atualizado_por INTEGER,
                FOREIGN KEY (atualizado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO inventario_configuracao
            (id, ativo, horario_1, horario_2, dias_semana, atualizado_em)
            VALUES (1, 0, '07:00', '13:00', '0,1,2,3,4', ?)
            """,
            (now_str(),),
        )
        ensure_column(conn, "inventario_configuracao", "horarios_json", "TEXT NOT NULL DEFAULT ''")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventario_execucoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                origem TEXT NOT NULL DEFAULT 'manual',
                status TEXT NOT NULL DEFAULT 'aguardando',
                solicitado_em TEXT NOT NULL,
                iniciado_em TEXT,
                finalizado_em TEXT,
                duracao_segundos REAL,
                solicitado_por INTEGER,
                solicitado_por_username TEXT,
                chave_agendamento TEXT,
                planilha_path TEXT,
                log_falhas_path TEXT,
                total_alvos INTEGER NOT NULL DEFAULT 0,
                coleta_sucessos INTEGER NOT NULL DEFAULT 0,
                coleta_falhas INTEGER NOT NULL DEFAULT 0,
                total_linhas INTEGER NOT NULL DEFAULT 0,
                novos INTEGER NOT NULL DEFAULT 0,
                atualizados INTEGER NOT NULL DEFAULT 0,
                sem_alteracao INTEGER NOT NULL DEFAULT 0,
                ignorados INTEGER NOT NULL DEFAULT 0,
                duplicados INTEGER NOT NULL DEFAULT 0,
                conflitos INTEGER NOT NULL DEFAULT 0,
                falhas_importacao INTEGER NOT NULL DEFAULT 0,
                mensagem TEXT,
                erro TEXT,
                saida_coletor TEXT,
                cancelamento_solicitado INTEGER NOT NULL DEFAULT 0,
                cancelado_por INTEGER,
                FOREIGN KEY (solicitado_por) REFERENCES usuarios(id) ON DELETE SET NULL,
                FOREIGN KEY (cancelado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventario_execucao_itens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                execucao_id INTEGER NOT NULL,
                computador TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente',
                categoria TEXT,
                mensagem TEXT,
                iniciado_em TEXT,
                finalizado_em TEXT,
                ordem_conclusao INTEGER,
                FOREIGN KEY (execucao_id) REFERENCES inventario_execucoes(id) ON DELETE CASCADE,
                UNIQUE (execucao_id, computador)
            )
            """
        )

        ensure_column(conn, "inventario_execucoes", "propostas_criadas", "INTEGER NOT NULL DEFAULT 0")
        ensure_column(conn, "inventario_execucoes", "ocorrencias_saude_abertas", "INTEGER NOT NULL DEFAULT 0")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventario_alteracoes_pendentes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                execucao_id INTEGER,
                computador_id INTEGER NOT NULL,
                computador_nome TEXT NOT NULL,
                campo TEXT NOT NULL,
                campo_label TEXT NOT NULL,
                valor_atual TEXT,
                valor_proposto TEXT NOT NULL,
                origem TEXT NOT NULL DEFAULT 'Inventário TI',
                coletado_em TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente',
                usuario_logado TEXT,
                usuario_nome_completo TEXT,
                aplicar_vinculo_usuario INTEGER NOT NULL DEFAULT 0,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                decidido_em TEXT,
                decidido_por INTEGER,
                decisao_observacao TEXT,
                FOREIGN KEY (execucao_id) REFERENCES inventario_execucoes(id) ON DELETE SET NULL,
                FOREIGN KEY (computador_id) REFERENCES computadores(id) ON DELETE CASCADE,
                FOREIGN KEY (decidido_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventario_saude_configuracao (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                ativo INTEGER NOT NULL DEFAULT 1,
                regra_disco_ativo INTEGER NOT NULL DEFAULT 1,
                disco_livre_min_gb REAL NOT NULL DEFAULT 20,
                disco_livre_min_pct REAL NOT NULL DEFAULT 15,
                severidade_disco TEXT NOT NULL DEFAULT 'Alta',
                regra_memoria_ativo INTEGER NOT NULL DEFAULT 1,
                memoria_min_gb REAL NOT NULL DEFAULT 8,
                severidade_memoria TEXT NOT NULL DEFAULT 'Média',
                regra_inicializacao_ativo INTEGER NOT NULL DEFAULT 1,
                inicializacao_max_segundos INTEGER NOT NULL DEFAULT 120,
                severidade_inicializacao TEXT NOT NULL DEFAULT 'Média',
                regra_tempo_ligado_ativo INTEGER NOT NULL DEFAULT 1,
                tempo_ligado_max_dias INTEGER NOT NULL DEFAULT 30,
                severidade_tempo_ligado TEXT NOT NULL DEFAULT 'Média',
                regra_inventario_ativo INTEGER NOT NULL DEFAULT 1,
                inventario_max_dias INTEGER NOT NULL DEFAULT 7,
                severidade_inventario TEXT NOT NULL DEFAULT 'Alta',
                regra_so_ativo INTEGER NOT NULL DEFAULT 0,
                sistemas_permitidos TEXT NOT NULL DEFAULT '[]',
                severidade_so TEXT NOT NULL DEFAULT 'Alta',
                regra_dados_ausentes_ativo INTEGER NOT NULL DEFAULT 1,
                severidade_dados_ausentes TEXT NOT NULL DEFAULT 'Média',
                atualizado_em TEXT NOT NULL,
                atualizado_por INTEGER,
                FOREIGN KEY (atualizado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO inventario_saude_configuracao (id, atualizado_em)
            VALUES (1, ?)
            """,
            (now_str(),),
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventario_saude_ocorrencias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                computador_id INTEGER NOT NULL,
                computador_nome TEXT NOT NULL,
                regra_chave TEXT NOT NULL,
                regra_nome TEXT NOT NULL,
                severidade TEXT NOT NULL,
                estado TEXT NOT NULL DEFAULT 'aberta',
                valor_encontrado TEXT,
                valor_numerico REAL,
                limite_aplicado TEXT,
                explicacao TEXT NOT NULL,
                primeira_deteccao_em TEXT NOT NULL,
                ultima_deteccao_em TEXT NOT NULL,
                resolvido_em TEXT,
                resolvido_por INTEGER,
                ultima_execucao_id INTEGER,
                detalhes TEXT NOT NULL DEFAULT '{}',
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                FOREIGN KEY (computador_id) REFERENCES computadores(id) ON DELETE CASCADE,
                FOREIGN KEY (resolvido_por) REFERENCES usuarios(id) ON DELETE SET NULL,
                FOREIGN KEY (ultima_execucao_id) REFERENCES inventario_execucoes(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ping_amostras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                computador_id INTEGER,
                computador_nome TEXT NOT NULL,
                endereco TEXT NOT NULL,
                origem TEXT NOT NULL DEFAULT 'automatico',
                pacotes_enviados INTEGER NOT NULL DEFAULT 1,
                pacotes_recebidos INTEGER NOT NULL DEFAULT 0,
                latencia_ms REAL,
                falha_tipo TEXT,
                falha_detalhe TEXT,
                criado_em TEXT NOT NULL,
                FOREIGN KEY (computador_id) REFERENCES computadores(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ping_monitoramento_estados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                computador_id INTEGER,
                computador_nome TEXT NOT NULL,
                ativo INTEGER NOT NULL,
                ping_ativo INTEGER NOT NULL,
                origem TEXT NOT NULL DEFAULT 'sistema',
                criado_em TEXT NOT NULL,
                FOREIGN KEY (computador_id) REFERENCES computadores(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_ping_estado_computador_inserido
            AFTER INSERT ON computadores
            BEGIN
                INSERT INTO ping_monitoramento_estados (
                    computador_id, computador_nome, ativo, ping_ativo, origem, criado_em
                ) VALUES (
                    NEW.id,
                    NEW.nome,
                    COALESCE(NEW.ativo, 1),
                    COALESCE(NEW.ping_ativo, 1),
                    'cadastro',
                    COALESCE(NULLIF(NEW.criado_em, ''), datetime('now', 'localtime'))
                );
            END
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_ping_estado_computador_alterado
            AFTER UPDATE OF ativo, ping_ativo ON computadores
            WHEN COALESCE(OLD.ativo, 1) <> COALESCE(NEW.ativo, 1)
              OR COALESCE(OLD.ping_ativo, 1) <> COALESCE(NEW.ping_ativo, 1)
            BEGIN
                INSERT INTO ping_monitoramento_estados (
                    computador_id, computador_nome, ativo, ping_ativo, origem, criado_em
                ) VALUES (
                    NEW.id,
                    NEW.nome,
                    COALESCE(NEW.ativo, 1),
                    COALESCE(NEW.ping_ativo, 1),
                    'edicao',
                    COALESCE(NULLIF(NEW.atualizado_em, ''), datetime('now', 'localtime'))
                );
            END
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_ping_estado_computador_excluido
            BEFORE DELETE ON computadores
            BEGIN
                INSERT INTO ping_monitoramento_estados (
                    computador_id, computador_nome, ativo, ping_ativo, origem, criado_em
                ) VALUES (
                    OLD.id,
                    OLD.nome,
                    0,
                    0,
                    'exclusao',
                    datetime('now', 'localtime')
                );
            END
            """
        )

        migration_state_time = now_str()
        conn.execute(
            """
            INSERT INTO ping_monitoramento_estados (
                computador_id, computador_nome, ativo, ping_ativo, origem, criado_em
            )
            SELECT
                c.id,
                c.nome,
                COALESCE(c.ativo, 1),
                COALESCE(c.ping_ativo, 1),
                'migracao',
                ?
            FROM computadores c
            WHERE NOT EXISTS (
                SELECT 1
                FROM ping_monitoramento_estados pe
                WHERE pe.computador_id = c.id
            )
            """,
            (migration_state_time,),
        )

        alert_rules_table_existed = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'alerta_regras'"
        ).fetchone() is not None

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerta_grupos_destinatarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
                descricao TEXT,
                emails_para TEXT NOT NULL DEFAULT '[]',
                emails_cc TEXT NOT NULL DEFAULT '[]',
                teams_ativo INTEGER NOT NULL DEFAULT 1,
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                atualizado_por INTEGER,
                FOREIGN KEY (atualizado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )
        ensure_column(conn, "alerta_grupos_destinatarios", "emails_para", "TEXT NOT NULL DEFAULT '[]'")
        ensure_column(conn, "alerta_grupos_destinatarios", "emails_cc", "TEXT NOT NULL DEFAULT '[]'")
        ensure_column(conn, "alerta_grupos_destinatarios", "teams_ativo", "INTEGER NOT NULL DEFAULT 1")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerta_email_configuracao (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                ativo INTEGER NOT NULL DEFAULT 0,
                host TEXT NOT NULL DEFAULT '',
                porta INTEGER NOT NULL DEFAULT 587,
                seguranca TEXT NOT NULL DEFAULT 'starttls',
                usuario TEXT,
                remetente_email TEXT NOT NULL DEFAULT '',
                remetente_nome TEXT NOT NULL DEFAULT '',
                responder_para TEXT,
                prefixo_assunto TEXT NOT NULL DEFAULT '[Monitoramento]',
                timeout_segundos REAL NOT NULL DEFAULT 15,
                verificar_tls INTEGER NOT NULL DEFAULT 1,
                atualizado_em TEXT NOT NULL,
                atualizado_por INTEGER,
                FOREIGN KEY (atualizado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerta_teams_configuracao (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                ativo INTEGER NOT NULL DEFAULT 0,
                nome_destino TEXT NOT NULL DEFAULT 'Microsoft Teams',
                prefixo_titulo TEXT NOT NULL DEFAULT '[Monitoramento]',
                timeout_segundos REAL NOT NULL DEFAULT 15,
                verificar_tls INTEGER NOT NULL DEFAULT 1,
                atualizado_em TEXT NOT NULL,
                atualizado_por INTEGER,
                FOREIGN KEY (atualizado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerta_regras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
                tipo_problema TEXT NOT NULL,
                ativo INTEGER NOT NULL DEFAULT 1,
                grupo_destinatario_id INTEGER NOT NULL,
                criticidades TEXT NOT NULL DEFAULT '[]',
                categorias TEXT NOT NULL DEFAULT '[]',
                setores TEXT NOT NULL DEFAULT '[]',
                minimo_falhas INTEGER NOT NULL DEFAULT 3,
                duracao_minima_segundos INTEGER NOT NULL DEFAULT 30,
                intervalo_reenvio_minutos INTEGER NOT NULL DEFAULT 30,
                janela_observacao_minutos INTEGER NOT NULL DEFAULT 5,
                limite_valor REAL,
                horario_inicio TEXT NOT NULL DEFAULT '00:00',
                horario_fim TEXT NOT NULL DEFAULT '23:59',
                dias_semana TEXT NOT NULL DEFAULT '[0, 1, 2, 3, 4, 5, 6]',
                ultima_execucao_teste TEXT,
                ultimo_teste_status TEXT,
                ultimo_teste_mensagem TEXT,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                atualizado_por INTEGER,
                FOREIGN KEY (grupo_destinatario_id) REFERENCES alerta_grupos_destinatarios(id),
                FOREIGN KEY (atualizado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerta_silenciamentos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                motivo TEXT NOT NULL,
                ativo INTEGER NOT NULL DEFAULT 1,
                regra_id INTEGER,
                computador_id INTEGER,
                categoria TEXT,
                setor TEXT,
                inicio_em TEXT NOT NULL,
                fim_em TEXT NOT NULL,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                criado_por INTEGER,
                encerrado_em TEXT,
                encerrado_por INTEGER,
                FOREIGN KEY (regra_id) REFERENCES alerta_regras(id) ON DELETE CASCADE,
                FOREIGN KEY (computador_id) REFERENCES computadores(id) ON DELETE CASCADE,
                FOREIGN KEY (criado_por) REFERENCES usuarios(id) ON DELETE SET NULL,
                FOREIGN KEY (encerrado_por) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerta_incidentes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                regra_id INTEGER NOT NULL,
                computador_id INTEGER,
                computador_nome TEXT NOT NULL,
                tipo_problema TEXT NOT NULL,
                grupo_destinatario_id INTEGER NOT NULL,
                chave_ativa TEXT,
                estado TEXT NOT NULL DEFAULT 'observando',
                primeira_deteccao_em TEXT NOT NULL,
                confirmado_em TEXT,
                ultima_deteccao_em TEXT NOT NULL,
                recuperado_em TEXT,
                ultima_notificacao_em TEXT,
                proxima_notificacao_em TEXT,
                quantidade_falhas INTEGER NOT NULL DEFAULT 0,
                valor_atual REAL,
                valor_limite REAL,
                resumo TEXT NOT NULL,
                detalhes TEXT NOT NULL DEFAULT '{}',
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                FOREIGN KEY (regra_id) REFERENCES alerta_regras(id) ON DELETE CASCADE,
                FOREIGN KEY (computador_id) REFERENCES computadores(id) ON DELETE SET NULL,
                FOREIGN KEY (grupo_destinatario_id) REFERENCES alerta_grupos_destinatarios(id)
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerta_notificacoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incidente_id INTEGER,
                regra_id INTEGER,
                grupo_destinatario_id INTEGER,
                tipo_evento TEXT NOT NULL,
                canal TEXT NOT NULL DEFAULT 'motor',
                status TEXT NOT NULL,
                tentativa_numero INTEGER NOT NULL DEFAULT 1,
                assunto TEXT NOT NULL,
                mensagem TEXT NOT NULL,
                destinatarios_para TEXT NOT NULL DEFAULT '[]',
                destinatarios_cc TEXT NOT NULL DEFAULT '[]',
                erro TEXT,
                message_id TEXT,
                duracao_ms INTEGER,
                criado_em TEXT NOT NULL,
                enviado_em TEXT,
                FOREIGN KEY (incidente_id) REFERENCES alerta_incidentes(id) ON DELETE SET NULL,
                FOREIGN KEY (regra_id) REFERENCES alerta_regras(id) ON DELETE SET NULL,
                FOREIGN KEY (grupo_destinatario_id) REFERENCES alerta_grupos_destinatarios(id) ON DELETE SET NULL
            )
            """
        )
        ensure_column(conn, "alerta_notificacoes", "destinatarios_para", "TEXT NOT NULL DEFAULT '[]'")
        ensure_column(conn, "alerta_notificacoes", "destinatarios_cc", "TEXT NOT NULL DEFAULT '[]'")
        ensure_column(conn, "alerta_notificacoes", "message_id", "TEXT")
        ensure_column(conn, "alerta_notificacoes", "duracao_ms", "INTEGER")
        ensure_column(conn, "alerta_notificacoes", "ultima_tentativa_em", "TEXT")
        ensure_column(conn, "alerta_notificacoes", "proxima_tentativa_em", "TEXT")

        # Recupera somente falhas transitórias recentes criadas antes da fila com
        # retentativas automáticas. Falhas permanentes e registros antigos não são
        # reabertos para evitar reenvios inesperados.
        teams_retry_cutoff = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            UPDATE alerta_notificacoes
            SET status = 'pendente',
                tentativa_numero = MIN(COALESCE(tentativa_numero, 1) + 1, 4),
                proxima_tentativa_em = ?,
                ultima_tentativa_em = COALESCE(ultima_tentativa_em, criado_em)
            WHERE canal = 'teams'
              AND status = 'falha'
              AND COALESCE(tentativa_numero, 1) < 4
              AND enviado_em IS NULL
              AND criado_em >= ?
              AND (
                    LOWER(COALESCE(erro, '')) LIKE '%tempo limite%'
                 OR LOWER(COALESCE(erro, '')) LIKE '%falha de conexão%'
                 OR LOWER(COALESCE(erro, '')) LIKE '%http 429%'
                 OR LOWER(COALESCE(erro, '')) LIKE '%http 5%'
              )
            """,
            (now_str(), teams_retry_cutoff),
        )

        default_alert_group = conn.execute(
            "SELECT id FROM alerta_grupos_destinatarios ORDER BY id LIMIT 1"
        ).fetchone()
        if default_alert_group is None:
            timestamp = now_str()
            cursor = conn.execute(
                """
                INSERT INTO alerta_grupos_destinatarios
                (nome, descricao, ativo, criado_em, atualizado_em)
                VALUES ('TI', 'Equipe responsável pelo monitoramento e tratamento dos alertas.', 1, ?, ?)
                """,
                (timestamp, timestamp),
            )
            default_alert_group_id = int(cursor.lastrowid)
        else:
            default_alert_group_id = int(default_alert_group["id"])

        existing_alert_rules = conn.execute("SELECT COUNT(*) FROM alerta_regras").fetchone()[0]
        if not alert_rules_table_existed and existing_alert_rules == 0:
            timestamp = now_str()
            default_rules = [
                (
                    'Computador crítico offline', 'computador_critico_offline', 1,
                    json.dumps(['Crítica'], ensure_ascii=False), '[]', '[]',
                    3, 30, 30, 5, None
                ),
                (
                    'Perda de pacotes elevada', 'perda_pacotes_elevada', 0,
                    json.dumps(['Crítica', 'Alta'], ensure_ascii=False), '[]', '[]',
                    3, 60, 30, 5, 30.0
                ),
                (
                    'Latência elevada', 'latencia_elevada', 0,
                    json.dumps(['Crítica', 'Alta'], ensure_ascii=False), '[]', '[]',
                    3, 30, 30, 5, 150.0
                ),
            ]
            conn.executemany(
                """
                INSERT INTO alerta_regras (
                    nome, tipo_problema, ativo, grupo_destinatario_id, criticidades,
                    categorias, setores, minimo_falhas, duracao_minima_segundos,
                    intervalo_reenvio_minutos, janela_observacao_minutos, limite_valor,
                    horario_inicio, horario_fim, dias_semana, criado_em, atualizado_em
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '00:00', '23:59',
                          '[0, 1, 2, 3, 4, 5, 6]', ?, ?)
                """,
                [
                    (*rule[:3], default_alert_group_id, *rule[3:], timestamp, timestamp)
                    for rule in default_rules
                ],
            )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS eventos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                computador_id INTEGER,
                computador_nome TEXT,
                tipo TEXT NOT NULL,
                status_anterior TEXT,
                status_novo TEXT,
                descricao TEXT NOT NULL,
                criado_em TEXT NOT NULL,
                usuario_id INTEGER,
                usuario_username TEXT,
                FOREIGN KEY (computador_id) REFERENCES computadores(id) ON DELETE SET NULL,
                FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE SET NULL
            )
            """
        )
        ensure_column(conn, "eventos", "usuario_id", "INTEGER")
        ensure_column(conn, "eventos", "usuario_username", "TEXT")

        total_users = conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
        if total_users == 0:
            usuarios_iniciais = [
                (INITIAL_ADMIN_USER, INITIAL_ADMIN_PASSWORD, "Administrador TI", "admin"),
                (INITIAL_VIEWER_USER, INITIAL_VIEWER_PASSWORD, "Visualizador", "visualizador"),
            ]
            validate_initial_credentials((username, password, perfil) for username, password, _nome, perfil in usuarios_iniciais)
            for username, password, nome, perfil in usuarios_iniciais:
                if username and password:
                    conn.execute(
                        """
                        INSERT INTO usuarios
                        (username, password_hash, nome, perfil, ativo, criado_em, atualizado_em, tipo_usuario)
                        VALUES (?, ?, ?, ?, 1, ?, ?, 'sistema')
                        """,
                        (username.strip(), generate_password_hash(password), nome, perfil, now_str(), now_str()),
                    )

        create_indexes(conn)
        purge_old_events(conn)

        conn.commit()