from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app_core.database import backup_database


def main() -> int:
    try:
        path = backup_database()
    except Exception as exc:
        print(f"ERRO ao gerar backup do banco: {exc}")
        return 1

    print(f"Backup criado: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())