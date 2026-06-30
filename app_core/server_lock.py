from __future__ import annotations

import os
from pathlib import Path
from typing import BinaryIO

from app_core.config import LOG_DIR, SERVER_SINGLE_INSTANCE_ENABLED


class ServerAlreadyRunningError(RuntimeError):
    pass


class ServerInstanceLock:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (LOG_DIR / "server.instance.lock")
        self._handle: BinaryIO | None = None

    def acquire(self) -> bool:
        if not SERVER_SINGLE_INSTANCE_ENABLED:
            return False

        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        handle.seek(0)
        if handle.read(1) == b"":
            handle.seek(0)
            handle.write(b"0")
            handle.flush()
        handle.seek(0)

        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise ServerAlreadyRunningError(
                "Já existe uma instância do servidor utilizando esta pasta do projeto."
            ) from exc

        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()).encode("ascii", errors="ignore") or b"0")
        handle.flush()
        handle.seek(0)
        self._handle = handle
        return True

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            handle.close()