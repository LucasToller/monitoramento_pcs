"""
Limpeza segura do repositório local.

Remove apenas arquivos gerados que não devem ir para o Git:
- __pycache__
- arquivos .pyc/.pyo
- logs
- backups locais
- imports temporários

Por segurança, este script NÃO apaga:
- .env
- database/*.db
- static/novnc

Use primeiro sem --apply para simular.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DIRS_TO_CLEAN = [
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "logs",
    "backups",
    "imports",
]

FILE_PATTERNS_TO_CLEAN = [
    "*.pyc",
    "*.pyo",
    "*.log",
]


def should_skip(path: Path) -> bool:
    relative = path.relative_to(PROJECT_ROOT).as_posix()

    protected_prefixes = (
        ".env",
        "database/",
        "static/novnc/",
        ".git/",
        ".venv/",
        "venv/",
    )

    return relative == "." or relative.startswith(protected_prefixes)


def find_targets() -> list[Path]:
    targets: list[Path] = []

    for directory_name in DIRS_TO_CLEAN:
        for path in PROJECT_ROOT.rglob(directory_name):
            if path.exists() and path.is_dir() and not should_skip(path):
                targets.append(path)

    for pattern in FILE_PATTERNS_TO_CLEAN:
        for path in PROJECT_ROOT.rglob(pattern):
            if path.exists() and path.is_file() and not should_skip(path):
                targets.append(path)

    # Remove duplicados preservando ordem.
    unique: list[Path] = []
    seen: set[Path] = set()
    for item in targets:
        if item not in seen:
            unique.append(item)
            seen.add(item)

    return unique


def main() -> int:
    parser = argparse.ArgumentParser(description="Limpa arquivos gerados do projeto.")
    parser.add_argument("--apply", action="store_true", help="Executa a limpeza. Sem isso, apenas simula.")
    args = parser.parse_args()

    targets = find_targets()

    if not targets:
        print("Nenhum arquivo/pasta gerado encontrado para limpar.")
        return 0

    mode = "EXECUTANDO" if args.apply else "SIMULAÇÃO"
    print(f"{mode}: itens que serão removidos:")
    for target in targets:
        print(f"- {target.relative_to(PROJECT_ROOT)}")

    if not args.apply:
        print("\nNada foi apagado. Para aplicar, rode:")
        print(r"  .\.venv\Scripts\python.exe scripts\limpar_repositorio.py --apply")
        return 0

    for target in targets:
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.is_file():
            target.unlink(missing_ok=True)

    print("\nLimpeza concluída.")
    print("Arquivos protegidos não foram removidos: .env, database/*.db e static/novnc.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())