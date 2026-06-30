import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "database" / "monitoramento.db"
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
IMPORT_DIR = BASE_DIR / "imports"
IMPORT_DIR.mkdir(exist_ok=True)


def read_env_file(env_path: Path = BASE_DIR / ".env") -> dict[str, str]:
    """Lê variáveis simples de um arquivo .env sem depender de python-dotenv."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        values[key] = value.strip().strip('"').strip("'")
    return values


def load_env_file(env_path: Path = BASE_DIR / ".env", *, override: bool = False) -> None:
    """Carrega o .env; por padrão preserva variáveis já definidas pelo sistema."""
    for key, value in read_env_file(env_path).items():
        if override:
            os.environ[key] = value
        else:
            os.environ.setdefault(key, value)


def runtime_env_value(name: str, default: str = "", *, prefer_file: bool = False) -> str:
    """Obtém uma variável atual, podendo priorizar o .env do projeto.

    O modo ``prefer_file`` é usado por segredos SMTP para que alterações no
    arquivo sejam percebidas nas próximas tentativas de envio, sem depender de
    valores antigos herdados pelo processo do Windows.
    """
    if prefer_file:
        file_values = read_env_file()
        if name in file_values:
            return file_values[name]
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "sim", "on"}


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


load_env_file()

APP_HOST = os.environ.get("APP_HOST", "0.0.0.0")
APP_PORT = env_int("APP_PORT", 5000)
APP_TITLE = os.environ.get("APP_TITLE", "Monitoramento de Computadores")
ORG_LABEL = os.environ.get("ORG_LABEL", "TI / Produção")
CHECK_INTERVAL_SECONDS = env_int("CHECK_INTERVAL_SECONDS", 30)
PUBLIC_SERVER_HOST = os.environ.get("PUBLIC_SERVER_HOST", "127.0.0.1")
WEBSOCKIFY_BASE_PORT = env_int("WEBSOCKIFY_BASE_PORT", 6100)
WEBSOCKIFY_PORT_RANGE_SIZE = env_int("WEBSOCKIFY_PORT_RANGE_SIZE", 200)
WEBSOCKIFY_DISABLE_NUMPY = env_bool("WEBSOCKIFY_DISABLE_NUMPY", True)
WEBSOCKIFY_START_TIMEOUT_SECONDS = env_float("WEBSOCKIFY_START_TIMEOUT_SECONDS", 8.0)
WEBSOCKIFY_MAX_CONCURRENT_STARTS = max(1, min(8, env_int("WEBSOCKIFY_MAX_CONCURRENT_STARTS", 2)))
WEBSOCKIFY_MAX_ACTIVE_PROXIES = max(1, env_int("WEBSOCKIFY_MAX_ACTIVE_PROXIES", 25))
WEBSOCKIFY_START_QUEUE_SIZE = max(0, env_int("WEBSOCKIFY_START_QUEUE_SIZE", 6))
WEBSOCKIFY_START_QUEUE_TIMEOUT_SECONDS = max(1.0, env_float("WEBSOCKIFY_START_QUEUE_TIMEOUT_SECONDS", 10.0))
WEBSOCKIFY_TERMINATE_TIMEOUT_SECONDS = env_float("WEBSOCKIFY_TERMINATE_TIMEOUT_SECONDS", 3.0)
WEBSOCKIFY_HEARTBEAT_SECONDS = env_int("WEBSOCKIFY_HEARTBEAT_SECONDS", 30)
WEBSOCKIFY_IDLE_TIMEOUT_SECONDS = env_int("WEBSOCKIFY_IDLE_TIMEOUT_SECONDS", 180)
WEBSOCKIFY_RELEASE_GRACE_SECONDS = env_int("WEBSOCKIFY_RELEASE_GRACE_SECONDS", 15)
WEBSOCKIFY_CLEANUP_INTERVAL_SECONDS = env_int("WEBSOCKIFY_CLEANUP_INTERVAL_SECONDS", 30)
PING_TIMEOUT_MS = env_int("PING_TIMEOUT_MS", 1000)
PING_HISTORY_ENABLED = env_bool("PING_HISTORY_ENABLED", True)
PING_HISTORY_INTERVAL_SECONDS = max(2, env_int("PING_HISTORY_INTERVAL_SECONDS", 10))
# Usa um limite próprio para que a coleta histórica não dispute todos os
# workers com o monitoramento de status e com as requisições do Wallboard.
PING_HISTORY_MAX_WORKERS = max(1, min(8, env_int("PING_HISTORY_MAX_WORKERS", 3)))
PING_HISTORY_RETENTION_DAYS = max(0, env_int("PING_HISTORY_RETENTION_DAYS", 3))
_ping_history_max_rows_raw = max(0, env_int("PING_HISTORY_MAX_ROWS", 3500000))
# Compatibilidade com o limite antigo da coleta de um minuto. Com a coleta
# contínua a cada 10 segundos, 750 mil linhas não preservariam três dias.
PING_HISTORY_MAX_ROWS = (
    3500000
    if _ping_history_max_rows_raw == 750000 and PING_HISTORY_INTERVAL_SECONDS <= 10
    else _ping_history_max_rows_raw
)
PING_HISTORY_PURGE_INTERVAL_SECONDS = max(300, env_int("PING_HISTORY_PURGE_INTERVAL_SECONDS", 3600))
ALERT_ENGINE_ENABLED = env_bool("ALERT_ENGINE_ENABLED", True)
ALERT_ENGINE_INTERVAL_SECONDS = max(5, env_int("ALERT_ENGINE_INTERVAL_SECONDS", 15))
ALERT_SAMPLE_STALE_SECONDS = max(30, env_int("ALERT_SAMPLE_STALE_SECONDS", 120))
ALERT_HISTORY_RETENTION_DAYS = max(1, env_int("ALERT_HISTORY_RETENTION_DAYS", 365))
SMTP_ENABLED = env_bool("SMTP_ENABLED", False)
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = max(1, min(65535, env_int("SMTP_PORT", 587)))
SMTP_SECURITY = os.environ.get("SMTP_SECURITY", "starttls").strip().lower()
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL", "").strip()
SMTP_FROM_NAME = os.environ.get("SMTP_FROM_NAME", APP_TITLE).strip()
SMTP_REPLY_TO = os.environ.get("SMTP_REPLY_TO", "").strip()
SMTP_SUBJECT_PREFIX = os.environ.get("SMTP_SUBJECT_PREFIX", "[Monitoramento]").strip()
SMTP_TIMEOUT_SECONDS = max(1.0, env_float("SMTP_TIMEOUT_SECONDS", 15.0))
SMTP_TLS_VERIFY = env_bool("SMTP_TLS_VERIFY", True)
TEAMS_ENABLED = env_bool("TEAMS_ENABLED", False)
TEAMS_WEBHOOK_URL = os.environ.get("TEAMS_WEBHOOK_URL", "").strip()
TEAMS_DESTINATION_NAME = os.environ.get("TEAMS_DESTINATION_NAME", "Microsoft Teams").strip()
TEAMS_TITLE_PREFIX = os.environ.get("TEAMS_TITLE_PREFIX", "[Monitoramento]").strip()
TEAMS_TIMEOUT_SECONDS = max(30.0, env_float("TEAMS_TIMEOUT_SECONDS", 45.0))
TEAMS_TLS_VERIFY = env_bool("TEAMS_TLS_VERIFY", True)
TEAMS_TRANSPORT = os.environ.get("TEAMS_TRANSPORT", "auto").strip().lower()
TEAMS_USE_SYSTEM_PROXY = env_bool("TEAMS_USE_SYSTEM_PROXY", True)
TEAMS_PROXY_URL = os.environ.get("TEAMS_PROXY_URL", "").strip()
TEAMS_PROXY_USE_DEFAULT_CREDENTIALS = env_bool(
    "TEAMS_PROXY_USE_DEFAULT_CREDENTIALS",
    True,
)
TCP_TIMEOUT_SECONDS = env_float("TCP_TIMEOUT_SECONDS", 1.5)
WALLBOARD_DEFAULT_MODE = os.environ.get("WALLBOARD_DEFAULT_MODE", "compacto").strip().lower()
WALLBOARD_ROTATION_SECONDS = env_int("WALLBOARD_ROTATION_SECONDS", 0)
WALLBOARD_ROTATION_ENABLED = env_bool("WALLBOARD_ROTATION_ENABLED", False)
WALLBOARD_REFRESH_SECONDS = env_int("WALLBOARD_REFRESH_SECONDS", CHECK_INTERVAL_SECONDS)
WALLBOARD_VNC_MAX_ACTIVE = env_int("WALLBOARD_VNC_MAX_ACTIVE", 4)
WALLBOARD_VNC_LOAD_BATCH_SIZE = env_int("WALLBOARD_VNC_LOAD_BATCH_SIZE", 2)
WALLBOARD_VNC_LOAD_DELAY_MS = env_int("WALLBOARD_VNC_LOAD_DELAY_MS", 500)
WALLBOARD_SESSION_HEARTBEAT_SECONDS = max(10, env_int("WALLBOARD_SESSION_HEARTBEAT_SECONDS", 20))
WALLBOARD_SESSION_TIMEOUT_SECONDS = max(
    WALLBOARD_SESSION_HEARTBEAT_SECONDS * 2 + 5,
    env_int("WALLBOARD_SESSION_TIMEOUT_SECONDS", 75),
)
WALLBOARD_SESSION_CLEANUP_INTERVAL_SECONDS = max(5, env_int("WALLBOARD_SESSION_CLEANUP_INTERVAL_SECONDS", 15))
WALLBOARD_HIDDEN_PAUSE_SECONDS = max(0, env_int("WALLBOARD_HIDDEN_PAUSE_SECONDS", 60))
WALLBOARD_HIDDEN_REFRESH_SECONDS = max(30, env_int("WALLBOARD_HIDDEN_REFRESH_SECONDS", 180))
WALLBOARD_REFRESH_JITTER_MS = max(0, env_int("WALLBOARD_REFRESH_JITTER_MS", 3000))
WALLBOARD_STATUS_CACHE_SECONDS = max(0.0, env_float("WALLBOARD_STATUS_CACHE_SECONDS", 3.0))
WALLBOARD_API_SLOW_MS = max(100, env_int("WALLBOARD_API_SLOW_MS", 1000))
WALLBOARD_DUPLICATE_DETECTION_ENABLED = env_bool("WALLBOARD_DUPLICATE_DETECTION_ENABLED", True)
WALLBOARD_MAX_LIVE_TABS_PER_USER = max(1, env_int("WALLBOARD_MAX_LIVE_TABS_PER_USER", 2))
VNC_MAX_CLIENTS_PER_USER = max(1, env_int("VNC_MAX_CLIENTS_PER_USER", 25))
VNC_MAX_CLIENTS_PER_PC = max(1, env_int("VNC_MAX_CLIENTS_PER_PC", 3))
VNC_GLOBAL_MAX_CLIENTS = max(1, env_int("VNC_GLOBAL_MAX_CLIENTS", 40))
WAITRESS_THREADS = max(4, env_int("WAITRESS_THREADS", 12))
SERVER_SINGLE_INSTANCE_ENABLED = env_bool("SERVER_SINGLE_INSTANCE_ENABLED", True)
HEALTH_MONITOR_STALE_SECONDS = max(60, env_int("HEALTH_MONITOR_STALE_SECONDS", 180))
SECRET_KEY = os.environ.get("SECRET_KEY", "")
REQUIRE_STRONG_SECRET_KEY = env_bool("REQUIRE_STRONG_SECRET_KEY", True)
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", False)
SESSION_COOKIE_HTTPONLY = env_bool("SESSION_COOKIE_HTTPONLY", True)
SESSION_COOKIE_SAMESITE = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")

# Headers HTTP de segurança
SECURITY_HEADERS_ENABLED = env_bool("SECURITY_HEADERS_ENABLED", True)
SECURITY_FRAME_OPTIONS = os.environ.get("SECURITY_FRAME_OPTIONS", "SAMEORIGIN")
SECURITY_REFERRER_POLICY = os.environ.get("SECURITY_REFERRER_POLICY", "same-origin")
SECURITY_PERMISSIONS_POLICY = os.environ.get("SECURITY_PERMISSIONS_POLICY", "camera=(), microphone=(), geolocation=()")
SECURITY_CSP_ENABLED = env_bool("SECURITY_CSP_ENABLED", False)
SECURITY_CSP_REPORT_ONLY = env_bool("SECURITY_CSP_REPORT_ONLY", True)
SECURITY_CSP_VALUE = os.environ.get(
    "SECURITY_CSP_VALUE",
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline'; connect-src 'self' ws: wss:; frame-ancestors 'self'"
)
SECURITY_HSTS_ENABLED = env_bool("SECURITY_HSTS_ENABLED", False)
SECURITY_HSTS_MAX_AGE = env_int("SECURITY_HSTS_MAX_AGE", 31536000)
SECURITY_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURITY_HSTS_INCLUDE_SUBDOMAINS", False)
SECURITY_HSTS_PRELOAD = env_bool("SECURITY_HSTS_PRELOAD", False)

# Reverse proxy / HTTPS
USE_PROXY_FIX = env_bool("USE_PROXY_FIX", False)
PROXY_FIX_X_FOR = env_int("PROXY_FIX_X_FOR", 1)
PROXY_FIX_X_PROTO = env_int("PROXY_FIX_X_PROTO", 1)
PROXY_FIX_X_HOST = env_int("PROXY_FIX_X_HOST", 1)
PROXY_FIX_X_PORT = env_int("PROXY_FIX_X_PORT", 1)
PREFERRED_URL_SCHEME = os.environ.get("PREFERRED_URL_SCHEME", "http")

CSRF_ENABLED = env_bool("CSRF_ENABLED", True)
LOGIN_RATE_LIMIT_ENABLED = env_bool("LOGIN_RATE_LIMIT_ENABLED", True)
LOGIN_MAX_ATTEMPTS = env_int("LOGIN_MAX_ATTEMPTS", 5)
LOGIN_WINDOW_SECONDS = env_int("LOGIN_WINDOW_SECONDS", 300)
LOGIN_BLOCK_SECONDS = env_int("LOGIN_BLOCK_SECONDS", 600)

# Logs de produção
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
LOG_FILE_NAME = os.environ.get("LOG_FILE_NAME", "server.log")
LOG_MAX_BYTES = env_int("LOG_MAX_BYTES", 2_000_000)
LOG_BACKUP_COUNT = env_int("LOG_BACKUP_COUNT", 5)

# Banco SQLite e manutenção
SQLITE_TIMEOUT_SECONDS = env_float("SQLITE_TIMEOUT_SECONDS", 10.0)
SQLITE_BUSY_TIMEOUT_MS = env_int("SQLITE_BUSY_TIMEOUT_MS", 10000)
EVENT_RETENTION_DAYS = env_int("EVENT_RETENTION_DAYS", 90)
EVENT_RETENTION_MAX_ROWS = env_int("EVENT_RETENTION_MAX_ROWS", 20000)

# Monitoramento em paralelo
MONITOR_MAX_WORKERS = env_int("MONITOR_MAX_WORKERS", 6)

# Backup do banco SQLite
BACKUP_DIR = Path(os.environ.get("BACKUP_DIR", str(BASE_DIR / "backups")))
BACKUP_KEEP_LAST = env_int("BACKUP_KEEP_LAST", 14)
INITIAL_ADMIN_USER = os.environ.get("INITIAL_ADMIN_USER", "admin")
INITIAL_ADMIN_PASSWORD = os.environ.get("INITIAL_ADMIN_PASSWORD", "admin123")
INITIAL_VIEWER_USER = os.environ.get("INITIAL_VIEWER_USER", "visualizador")
INITIAL_VIEWER_PASSWORD = os.environ.get("INITIAL_VIEWER_PASSWORD", "visualizador123")

ULTRAVNC_AUTO_PASSWORDS_ENABLED = env_bool("ULTRAVNC_AUTO_PASSWORDS_ENABLED", False)
# Mantida somente para compatibilidade com arquivos .env anteriores. A descoberta
# segura usa o cooldown em segundos definido abaixo.
ULTRAVNC_PASSWORD_RETRY_DELAY_MS = env_int("ULTRAVNC_PASSWORD_RETRY_DELAY_MS", 3000)
ULTRAVNC_SAFE_AUTO_DISCOVERY_ENABLED = env_bool("ULTRAVNC_SAFE_AUTO_DISCOVERY_ENABLED", True)
ULTRAVNC_AUTH_FAILURE_COOLDOWN_SECONDS = max(
    15,
    env_int("ULTRAVNC_AUTH_FAILURE_COOLDOWN_SECONDS", 125),
)
ULTRAVNC_PASSWORD_SLOT_LIMIT = min(
    20,
    max(3, env_int("ULTRAVNC_PASSWORD_SLOT_LIMIT", 9)),
)
ULTRAVNC_KNOWN_SLOT_MAX_AUTH_FAILURES = min(
    10,
    max(2, env_int("ULTRAVNC_KNOWN_SLOT_MAX_AUTH_FAILURES", 3)),
)


def ultravnc_passwords() -> list[dict]:
    """Retorna somente slots configurados, sem persistir senhas no banco.

    Os três slots originais continuam compatíveis. Slots adicionais podem ser
    definidos no .env como ULTRAVNC_PASSWORD_4, ULTRAVNC_PASSWORD_5 etc.
    """
    passwords = []
    for slot in range(1, ULTRAVNC_PASSWORD_SLOT_LIMIT + 1):
        password = (os.environ.get(f"ULTRAVNC_PASSWORD_{slot}", "") or "").strip()
        if password:
            passwords.append({"slot": slot, "password": password})
    return passwords
# Integração com o coletor Inventário TI incorporado ao mesmo projeto.
# A variável permanece opcional apenas para cenários especiais de implantação.
INVENTORY_TI_PROJECT_DIR = (
    os.environ.get("INVENTORY_TI_PROJECT_DIR", "").strip()
    or str(BASE_DIR / "InventarioTI")
)
INVENTORY_TI_PYTHON_EXECUTABLE = os.environ.get("INVENTORY_TI_PYTHON_EXECUTABLE", "").strip()
INVENTORY_TI_AUTOMATION_TIMEOUT_SECONDS = max(
    300,
    env_int("INVENTORY_TI_AUTOMATION_TIMEOUT_SECONDS", 7200),
)
INVENTORY_TI_SCHEDULER_INTERVAL_SECONDS = max(
    15,
    env_int("INVENTORY_TI_SCHEDULER_INTERVAL_SECONDS", 30),
)