from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_TRACKED_PATTERNS = (
    re.compile(r"(^|/)\.env($|\.)", re.IGNORECASE),
    re.compile(r"(^|/)database/.*\.(db|sqlite|sqlite3)(-wal|-shm|-journal)?$", re.IGNORECASE),
    re.compile(r"(^|/)logs/|\.log$", re.IGNORECASE),
    re.compile(r"(^|/)backups/|(^|/)git_backups/|\.bundle$", re.IGNORECASE),
    re.compile(r"(^|/)imports/|\.xlsx$", re.IGNORECASE),
    re.compile(r"(^|/)InventarioTI/saidas/", re.IGNORECASE),
    re.compile(r"(^|/)InventarioTI/config/configuracoes\.json$", re.IGNORECASE),
    re.compile(r"(^|/)docs/.*\.docx$", re.IGNORECASE),
    re.compile(r"joyson|joysonsafety|logo_joyson", re.IGNORECASE),
)

CONTENT_RULES = (
    ("URL de webhook", re.compile(r"https://[^\s\"']+(?:webhook|hooks|logic\.azure|powerautomate)[^\s\"']*", re.IGNORECASE)),
    ("credencial atribuída", re.compile(r"(?im)^[ \t]*(?:SECRET_KEY|SMTP_PASSWORD|TEAMS_WEBHOOK_URL|ULTRAVNC_PASSWORD_\d+)[ \t]*=[ \t]*(?!$|#|troque-|gere-|senha-vnc-exemplo-|senha_\d+|os\.environ|getenv\()[^ \t\r\n#]+")),
    ("distinguished name interno", re.compile(r"(?i)\b(?:OU|DC)=[^\s,\"']+(?:,(?:OU|DC)=[^\s,\"']+){2,}")),
    ("conta de domínio", re.compile(r"\b[A-Z][A-Z0-9._-]{1,20}\\[A-Za-z0-9._-]{2,}\b")),
    ("caminho UNC", re.compile(r"\\\\[A-Za-z0-9._-]+\\[^\r\n\"']+")),
    ("identificação corporativa específica", re.compile(r"(?i)\bjoyson(?:safety)?\b|Balne[aá]rio\s+Pi[cç]arras|OU=251|D251[A-Z0-9_-]+")),
)

ALLOW_CONTENT_FILES = {
    ".env.example",
    "InventarioTI/config/configuracoes.example.json",
    "docs/PUBLICACAO_SEGURA.md",
    "scripts/verificar_arquivos_sensiveis.py",
}

TEXT_EXTENSIONS = {
    ".py", ".ps1", ".bat", ".md", ".txt", ".html", ".js", ".css", ".json", ".example", ".yml", ".yaml"
}


def tracked_files() -> list[str]:
    try:
        output = subprocess.check_output(
            ["git", "ls-files"], cwd=PROJECT_ROOT, text=True, stderr=subprocess.STDOUT
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f"ERRO: não foi possível consultar os arquivos do Git: {exc}")
        raise SystemExit(2)
    return [line.strip().replace("\\", "/") for line in output.splitlines() if line.strip()]


def is_text_candidate(relative: str) -> bool:
    path = Path(relative)
    return path.suffix.lower() in TEXT_EXTENSIONS or path.name in {".gitignore", ".gitattributes"}


def main() -> int:
    files = tracked_files()
    problems: list[str] = []

    for relative in files:
        for pattern in FORBIDDEN_TRACKED_PATTERNS:
            if pattern.search(relative):
                if relative == ".env.example":
                    continue
                problems.append(f"arquivo não publicável versionado: {relative}")
                break

    for relative in files:
        if relative in ALLOW_CONTENT_FILES or not is_text_candidate(relative):
            continue
        path = PROJECT_ROOT / relative
        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for label, pattern in CONTENT_RULES:
            match = pattern.search(content)
            if match:
                line = content.count("\n", 0, match.start()) + 1
                excerpt = " ".join(match.group(0).split())[:120]
                problems.append(f"{label}: {relative}:{line} -> {excerpt}")

    if problems:
        print("Foram encontrados itens que exigem revisão antes da publicação:\n")
        for problem in sorted(set(problems)):
            print(f"- {problem}")
        print("\nRemova os arquivos do índice com 'git rm --cached <arquivo>' ou substitua os dados por exemplos genéricos.")
        return 1

    print(f"OK: {len(files)} arquivos versionados verificados; nenhum dado sensível conhecido foi encontrado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
