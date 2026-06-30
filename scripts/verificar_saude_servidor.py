from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app_core.config import APP_PORT


def _read_health(url: str, timeout: float) -> tuple[int, dict]:
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "Monitoramento-PCs-HealthCheck"})
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            return int(response.status), json.loads(body or "{}")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(body or "{}")
        except json.JSONDecodeError:
            payload = {"status": "http_error", "detail": body[:200]}
        return int(exc.code), payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica o endpoint de prontidão do servidor.")
    parser.add_argument(
        "--url",
        default=f"http://127.0.0.1:{APP_PORT}/health/ready",
        help="URL do endpoint /health/ready.",
    )
    parser.add_argument("--timeout", type=float, default=5.0, help="Timeout de cada tentativa em segundos.")
    parser.add_argument("--wait", type=int, default=0, help="Tempo máximo para aguardar o servidor ficar pronto.")
    args = parser.parse_args()

    deadline = time.monotonic() + max(0, args.wait)
    last_error = None

    while True:
        try:
            status_code, payload = _read_health(args.url, max(1.0, args.timeout))
            if status_code == 200 and payload.get("ok"):
                print(f"OK: servidor pronto em {args.url}")
                print(f"Uptime: {payload.get('uptime_seconds', 0)}s")
                return 0

            last_error = f"HTTP {status_code}: {payload.get('status', 'indisponível')}"
            if args.wait <= 0:
                break
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if args.wait <= 0:
                break

        if time.monotonic() >= deadline:
            break
        time.sleep(5)

    print(f"ERRO: servidor não ficou pronto. {last_error or 'Sem resposta.'}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())