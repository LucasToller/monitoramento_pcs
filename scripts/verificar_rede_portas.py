"""Diagnóstico seguro de rede, firewall e portas do Monitoramento de Computadores.

Este script não altera o Firewall do Windows, o banco SQLite nem o arquivo .env.
Ele apenas verifica:
- configuração de APP_HOST, APP_PORT e PUBLIC_SERVER_HOST;
- disponibilidade/uso da porta HTTP da aplicação;
- disponibilidade da faixa local do Websockify;
- regras de entrada TCP do Firewall do Windows;
- acesso do servidor às portas UltraVNC dos computadores ativos.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import socket
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app_core.config import (  # noqa: E402
    APP_HOST,
    APP_PORT,
    DB_PATH,
    PUBLIC_SERVER_HOST,
    TCP_TIMEOUT_SECONDS,
    WEBSOCKIFY_BASE_PORT,
    WEBSOCKIFY_PORT_RANGE_SIZE,
)


STATUS_OK = "OK"
STATUS_INFO = "INFO"
STATUS_WARNING = "ATENÇÃO"
STATUS_ERROR = "ERRO"


@dataclass(frozen=True)
class CheckResult:
    status: str
    message: str


@dataclass(frozen=True)
class ComputerTarget:
    pc_id: int
    name: str
    target: str
    port: int


@dataclass(frozen=True)
class FirewallPortRule:
    name: str
    protocol: str
    local_port: str


def print_result(result: CheckResult) -> None:
    print(f"[{result.status}] {result.message}")


def valid_port(port: int) -> bool:
    return 1 <= port <= 65535


def is_loopback_host(host: str) -> bool:
    normalized = (host or "").strip().lower()
    if normalized in {"localhost", "::1"}:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def resolve_host(host: str) -> list[str]:
    if not host:
        return []
    addresses: set[str] = set()
    try:
        for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
            addresses.add(item[4][0])
    except OSError:
        return []
    return sorted(addresses)


def tcp_connect(host: str, port: int, timeout: float) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, "conexão TCP estabelecida"
    except socket.gaierror as exc:
        return False, f"nome não resolvido: {exc}"
    except TimeoutError:
        return False, "tempo limite excedido"
    except OSError as exc:
        return False, str(exc)


def can_bind_ipv4(host: str, port: int) -> tuple[bool, str]:
    bind_host = host.strip() if host else "0.0.0.0"
    if bind_host in {"::", "[::]"}:
        return True, "verificação IPv4 não aplicável ao bind IPv6"

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            sock.bind((bind_host, port))
        return True, "porta disponível para bind"
    except OSError as exc:
        return False, str(exc)


def local_probe_host(app_host: str) -> str:
    normalized = (app_host or "").strip()
    if normalized in {"", "0.0.0.0", "::", "[::]"}:
        return "127.0.0.1"
    return normalized


def validate_configuration() -> list[CheckResult]:
    results: list[CheckResult] = []

    if valid_port(APP_PORT):
        results.append(CheckResult(STATUS_OK, f"APP_PORT={APP_PORT} é uma porta válida."))
    else:
        results.append(CheckResult(STATUS_ERROR, f"APP_PORT={APP_PORT} está fora do intervalo 1-65535."))

    if WEBSOCKIFY_PORT_RANGE_SIZE <= 0:
        results.append(
            CheckResult(
                STATUS_ERROR,
                f"WEBSOCKIFY_PORT_RANGE_SIZE={WEBSOCKIFY_PORT_RANGE_SIZE} deve ser maior que zero.",
            )
        )
    else:
        end_port = WEBSOCKIFY_BASE_PORT + WEBSOCKIFY_PORT_RANGE_SIZE - 1
        if valid_port(WEBSOCKIFY_BASE_PORT) and valid_port(end_port):
            results.append(
                CheckResult(
                    STATUS_OK,
                    f"Faixa Websockify válida: {WEBSOCKIFY_BASE_PORT}-{end_port} "
                    f"({WEBSOCKIFY_PORT_RANGE_SIZE} portas).",
                )
            )
            if WEBSOCKIFY_BASE_PORT <= APP_PORT <= end_port:
                results.append(
                    CheckResult(
                        STATUS_ERROR,
                        f"APP_PORT={APP_PORT} está dentro da faixa Websockify e pode gerar conflito.",
                    )
                )
        else:
            results.append(
                CheckResult(
                    STATUS_ERROR,
                    f"Faixa Websockify inválida: {WEBSOCKIFY_BASE_PORT}-{end_port}. "
                    "O limite máximo é 65535.",
                )
            )

    normalized_host = (APP_HOST or "").strip()
    if normalized_host in {"0.0.0.0", "::", "[::]"}:
        results.append(
            CheckResult(
                STATUS_OK,
                f"APP_HOST={APP_HOST} permite escuta nas interfaces de rede do servidor.",
            )
        )
    elif is_loopback_host(normalized_host):
        results.append(
            CheckResult(
                STATUS_WARNING,
                f"APP_HOST={APP_HOST} limita o acesso ao próprio servidor. "
                "Para acesso pela rede, use 0.0.0.0 ou o IP fixo correto.",
            )
        )
    elif resolve_host(normalized_host):
        results.append(CheckResult(STATUS_OK, f"APP_HOST={APP_HOST} pode ser resolvido no servidor."))
    else:
        results.append(
            CheckResult(
                STATUS_ERROR,
                f"APP_HOST={APP_HOST} não pôde ser resolvido ou não pertence ao servidor.",
            )
        )

    public_host = (PUBLIC_SERVER_HOST or "").strip()
    if not public_host:
        results.append(CheckResult(STATUS_ERROR, "PUBLIC_SERVER_HOST está vazio."))
    elif is_loopback_host(public_host):
        results.append(
            CheckResult(
                STATUS_WARNING,
                f"PUBLIC_SERVER_HOST={public_host} aponta para loopback e não atende outros computadores da rede.",
            )
        )
    else:
        addresses = resolve_host(public_host)
        if addresses:
            results.append(
                CheckResult(
                    STATUS_OK,
                    f"PUBLIC_SERVER_HOST={public_host} resolve para: {', '.join(addresses)}.",
                )
            )
        else:
            results.append(
                CheckResult(
                    STATUS_ERROR,
                    f"PUBLIC_SERVER_HOST={public_host} não pôde ser resolvido pelo servidor.",
                )
            )

    return results


def check_application_port(timeout: float) -> list[CheckResult]:
    results: list[CheckResult] = []
    probe_host = local_probe_host(APP_HOST)
    connected, detail = tcp_connect(probe_host, APP_PORT, timeout)

    if connected:
        results.append(
            CheckResult(
                STATUS_OK,
                f"A aplicação está aceitando TCP em {probe_host}:{APP_PORT}.",
            )
        )
    else:
        bind_ok, bind_detail = can_bind_ipv4(APP_HOST, APP_PORT)
        if bind_ok:
            results.append(
                CheckResult(
                    STATUS_INFO,
                    f"Nenhum serviço respondeu em {probe_host}:{APP_PORT}; a porta está disponível. "
                    "Inicie o Waitress para concluir o teste de acesso.",
                )
            )
        else:
            results.append(
                CheckResult(
                    STATUS_WARNING,
                    f"A porta {APP_PORT} não respondeu ({detail}) e também não pôde ser reservada "
                    f"em APP_HOST={APP_HOST} ({bind_detail}). Verifique conflito ou bind em outra interface.",
                )
            )

    public_host = (PUBLIC_SERVER_HOST or "").strip()
    if public_host and resolve_host(public_host):
        public_connected, public_detail = tcp_connect(public_host, APP_PORT, timeout)
        if public_connected:
            results.append(
                CheckResult(
                    STATUS_OK,
                    f"O endereço publicado responde no próprio servidor: {public_host}:{APP_PORT}.",
                )
            )
        elif connected:
            results.append(
                CheckResult(
                    STATUS_WARNING,
                    f"A porta responde localmente, mas {public_host}:{APP_PORT} falhou ({public_detail}). "
                    "Revise DNS, interface configurada e firewall.",
                )
            )
        else:
            results.append(
                CheckResult(
                    STATUS_INFO,
                    f"O endereço publicado ainda não respondeu em {public_host}:{APP_PORT} ({public_detail}); "
                    "isso é esperado se o servidor estiver parado.",
                )
            )

    return results


def scan_websockify_ports(timeout: float) -> tuple[list[CheckResult], list[int]]:
    results: list[CheckResult] = []
    active_ports: list[int] = []
    unavailable_ports: list[int] = []

    if WEBSOCKIFY_PORT_RANGE_SIZE <= 0:
        return [CheckResult(STATUS_ERROR, "A faixa Websockify não pode ser analisada porque o tamanho é inválido.")], []

    end_port = WEBSOCKIFY_BASE_PORT + WEBSOCKIFY_PORT_RANGE_SIZE - 1
    if not valid_port(WEBSOCKIFY_BASE_PORT) or not valid_port(end_port):
        return [CheckResult(STATUS_ERROR, "A faixa Websockify está fora do intervalo válido de portas.")], []

    connect_timeout = min(timeout, 0.25)
    for port in range(WEBSOCKIFY_BASE_PORT, end_port + 1):
        connected, _detail = tcp_connect("127.0.0.1", port, connect_timeout)
        if connected:
            active_ports.append(port)
            continue

        bind_ok, _bind_detail = can_bind_ipv4("0.0.0.0", port)
        if not bind_ok:
            unavailable_ports.append(port)

    free_count = WEBSOCKIFY_PORT_RANGE_SIZE - len(active_ports) - len(unavailable_ports)
    results.append(
        CheckResult(
            STATUS_OK if not unavailable_ports else STATUS_WARNING,
            f"Faixa Websockify {WEBSOCKIFY_BASE_PORT}-{end_port}: "
            f"{free_count} livres, {len(active_ports)} ouvindo e {len(unavailable_ports)} indisponíveis sem resposta local.",
        )
    )

    if active_ports:
        preview = ", ".join(str(port) for port in active_ports[:20])
        suffix = "..." if len(active_ports) > 20 else ""
        results.append(
            CheckResult(
                STATUS_INFO,
                f"Portas atualmente ouvindo dentro da faixa Websockify: {preview}{suffix}. "
                "Confirme se pertencem a proxies deste projeto.",
            )
        )

    if unavailable_ports:
        preview = ", ".join(str(port) for port in unavailable_ports[:20])
        suffix = "..." if len(unavailable_ports) > 20 else ""
        results.append(
            CheckResult(
                STATUS_WARNING,
                f"Portas ocupadas ou bloqueadas por outro bind: {preview}{suffix}. "
                "Confirme se pertencem ao Websockify deste projeto.",
            )
        )

    return results, active_ports


def _normalize_json_list(payload: str) -> list[dict]:
    data = json.loads(payload)
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    return []


def read_windows_firewall_rules() -> tuple[list[FirewallPortRule], str | None]:
    if os.name != "nt":
        return [], "verificação disponível somente no Windows"

    command = r"""
$items = Get-NetFirewallRule -Enabled True -Direction Inbound -Action Allow -ErrorAction Stop | ForEach-Object {
    $rule = $_
    Get-NetFirewallPortFilter -AssociatedNetFirewallRule $rule -ErrorAction SilentlyContinue | ForEach-Object {
        [PSCustomObject]@{
            Name = $rule.DisplayName
            Protocol = [string]$_.Protocol
            LocalPort = [string]$_.LocalPort
        }
    }
}
$items | ConvertTo-Json -Compress
""".strip()

    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"não foi possível executar o PowerShell: {exc}"

    if completed.returncode != 0:
        detail = completed.stderr.strip() or "falha desconhecida ao consultar o Firewall do Windows"
        return [], detail

    payload = completed.stdout.strip()
    if not payload:
        return [], None

    try:
        rows = _normalize_json_list(payload)
    except (json.JSONDecodeError, TypeError) as exc:
        return [], f"resposta inválida do PowerShell: {exc}"

    rules: list[FirewallPortRule] = []
    for row in rows:
        rules.append(
            FirewallPortRule(
                name=str(row.get("Name") or "Regra sem nome"),
                protocol=str(row.get("Protocol") or ""),
                local_port=str(row.get("LocalPort") or ""),
            )
        )
    return rules, None


def _protocol_is_tcp(protocol: str) -> bool:
    return protocol.strip().lower() in {"tcp", "6", "any", "256"}


def _port_token_covers(token: str, port: int) -> bool:
    normalized = token.strip().lower()
    if normalized in {"any", "*"}:
        return True

    if "-" in normalized:
        start_text, end_text = normalized.split("-", 1)
        try:
            return int(start_text) <= port <= int(end_text)
        except ValueError:
            return False

    try:
        return int(normalized) == port
    except ValueError:
        return False


def firewall_rule_covers_port(rule: FirewallPortRule, port: int) -> bool:
    if not _protocol_is_tcp(rule.protocol):
        return False
    tokens = rule.local_port.replace(";", ",").split(",")
    return any(_port_token_covers(token, port) for token in tokens)


def firewall_rules_cover_range(
    rules: Iterable[FirewallPortRule], start_port: int, end_port: int
) -> tuple[bool, list[str], list[int]]:
    rule_list = list(rules)
    matching_names: set[str] = set()
    missing_ports: list[int] = []

    for port in range(start_port, end_port + 1):
        covered_by = [rule for rule in rule_list if firewall_rule_covers_port(rule, port)]
        if not covered_by:
            missing_ports.append(port)
        else:
            matching_names.update(rule.name for rule in covered_by)

    return not missing_ports, sorted(matching_names), missing_ports


def check_windows_firewall() -> list[CheckResult]:
    rules, error = read_windows_firewall_rules()
    if error:
        return [CheckResult(STATUS_INFO, f"Firewall do Windows não analisado: {error}.")]

    results: list[CheckResult] = []
    app_covered, app_names, _missing = firewall_rules_cover_range(rules, APP_PORT, APP_PORT)
    if app_covered:
        results.append(
            CheckResult(
                STATUS_OK,
                f"Existe regra de entrada TCP cobrindo APP_PORT={APP_PORT}: {', '.join(app_names)}.",
            )
        )
    else:
        results.append(
            CheckResult(
                STATUS_WARNING,
                f"Nenhuma regra de entrada TCP habilitada foi encontrada para APP_PORT={APP_PORT}.",
            )
        )

    end_port = WEBSOCKIFY_BASE_PORT + WEBSOCKIFY_PORT_RANGE_SIZE - 1
    if valid_port(WEBSOCKIFY_BASE_PORT) and valid_port(end_port) and WEBSOCKIFY_PORT_RANGE_SIZE > 0:
        range_covered, range_names, missing_ports = firewall_rules_cover_range(
            rules, WEBSOCKIFY_BASE_PORT, end_port
        )
        if range_covered:
            results.append(
                CheckResult(
                    STATUS_OK,
                    f"A faixa Websockify {WEBSOCKIFY_BASE_PORT}-{end_port} está coberta por regra(s) TCP: "
                    f"{', '.join(range_names)}.",
                )
            )
        else:
            preview = ", ".join(str(port) for port in missing_ports[:12])
            suffix = "..." if len(missing_ports) > 12 else ""
            results.append(
                CheckResult(
                    STATUS_WARNING,
                    f"A faixa Websockify não está totalmente coberta pelo firewall. "
                    f"Portas sem regra: {preview}{suffix}",
                )
            )

    if not app_covered:
        results.append(
            CheckResult(
                STATUS_INFO,
                "Com PowerShell aberto como administrador, a regra da aplicação pode ser criada com:\n"
                f'  New-NetFirewallRule -DisplayName "Monitoramento PCs - Aplicação" '
                f"-Direction Inbound -Action Allow -Protocol TCP -LocalPort {APP_PORT} -Profile Domain,Private",
            )
        )

    if valid_port(WEBSOCKIFY_BASE_PORT) and valid_port(end_port) and WEBSOCKIFY_PORT_RANGE_SIZE > 0:
        range_covered, _names, _missing_ports = firewall_rules_cover_range(
            rules, WEBSOCKIFY_BASE_PORT, end_port
        )
        if not range_covered:
            results.append(
                CheckResult(
                    STATUS_INFO,
                    "Com PowerShell aberto como administrador, a regra do Websockify pode ser criada com:\n"
                    f'  New-NetFirewallRule -DisplayName "Monitoramento PCs - Websockify" '
                    f"-Direction Inbound -Action Allow -Protocol TCP -LocalPort "
                    f"{WEBSOCKIFY_BASE_PORT}-{end_port} -Profile Domain,Private",
                )
            )

    return results


def choose_target(row: sqlite3.Row) -> str:
    host = (row["host"] or "").strip()
    ip = (row["ip"] or "").strip()
    mode = (row["modo_acesso"] or "auto").strip().lower()
    if mode == "ip":
        return ip
    if mode == "host":
        return host
    return host or ip


def load_computer_targets(database_path: Path) -> tuple[list[ComputerTarget], str | None]:
    if not database_path.exists():
        return [], f"banco não encontrado em {database_path}"

    uri = database_path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, nome, host, ip, modo_acesso, porta_vnc
            FROM computadores
            WHERE ativo = 1
            ORDER BY nome COLLATE NOCASE, id
            """
        ).fetchall()
        conn.close()
    except (sqlite3.Error, OSError) as exc:
        return [], f"não foi possível ler o banco em modo somente leitura: {exc}"

    targets: list[ComputerTarget] = []
    for row in rows:
        target = choose_target(row)
        try:
            port = int(row["porta_vnc"] or 5900)
        except (TypeError, ValueError):
            port = 0
        targets.append(
            ComputerTarget(
                pc_id=int(row["id"]),
                name=(row["nome"] or f"PC {row['id']}").strip(),
                target=target,
                port=port,
            )
        )
    return targets, None


def _check_computer_target(item: ComputerTarget, timeout: float) -> CheckResult:
    label = f"{item.name} (ID {item.pc_id})"
    if not item.target:
        return CheckResult(STATUS_ERROR, f"{label}: destino vazio conforme o método de acesso cadastrado.")
    if not valid_port(item.port):
        return CheckResult(STATUS_ERROR, f"{label}: porta UltraVNC inválida ({item.port}).")

    addresses = resolve_host(item.target)
    if not addresses:
        return CheckResult(
            STATUS_ERROR,
            f"{label}: destino {item.target} não pôde ser resolvido.",
        )

    connected, detail = tcp_connect(item.target, item.port, timeout)
    if connected:
        return CheckResult(
            STATUS_OK,
            f"{label}: UltraVNC acessível em {item.target}:{item.port}.",
        )
    return CheckResult(
        STATUS_WARNING,
        f"{label}: sem acesso TCP a {item.target}:{item.port} ({detail}).",
    )


def check_computer_vnc_ports(
    database_path: Path, timeout: float, workers: int
) -> tuple[list[CheckResult], dict[str, int]]:
    targets, error = load_computer_targets(database_path)
    if error:
        return [CheckResult(STATUS_WARNING, f"Computadores não verificados: {error}.")], {
            STATUS_OK: 0,
            STATUS_WARNING: 0,
            STATUS_ERROR: 0,
        }

    if not targets:
        return [CheckResult(STATUS_INFO, "Nenhum computador ativo encontrado para testar UltraVNC.")], {
            STATUS_OK: 0,
            STATUS_WARNING: 0,
            STATUS_ERROR: 0,
        }

    results: list[CheckResult] = []
    with ThreadPoolExecutor(max_workers=min(max(1, workers), len(targets))) as executor:
        futures = {
            executor.submit(_check_computer_target, target, timeout): target
            for target in targets
        }
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as exc:  # proteção do diagnóstico; não afeta a aplicação
                target = futures[future]
                results.append(
                    CheckResult(
                        STATUS_ERROR,
                        f"{target.name} (ID {target.pc_id}): erro inesperado no teste: {exc}.",
                    )
                )

    order = {STATUS_ERROR: 0, STATUS_WARNING: 1, STATUS_OK: 2, STATUS_INFO: 3}
    results.sort(key=lambda item: (order.get(item.status, 9), item.message.lower()))
    summary = {
        STATUS_OK: sum(result.status == STATUS_OK for result in results),
        STATUS_WARNING: sum(result.status == STATUS_WARNING for result in results),
        STATUS_ERROR: sum(result.status == STATUS_ERROR for result in results),
    }
    return results, summary


def status_counts(results: Iterable[CheckResult]) -> dict[str, int]:
    counts = {STATUS_OK: 0, STATUS_INFO: 0, STATUS_WARNING: 0, STATUS_ERROR: 0}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    return counts


def print_section(title: str, results: Iterable[CheckResult]) -> list[CheckResult]:
    collected = list(results)
    print(f"\n=== {title} ===")
    for result in collected:
        print_result(result)
    return collected


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verifica rede, firewall, APP_PORT, faixa Websockify e portas UltraVNC."
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=DB_PATH,
        help="Caminho do banco SQLite. O acesso é somente leitura.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=max(0.2, TCP_TIMEOUT_SECONDS),
        help="Timeout em segundos para cada teste TCP.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=10,
        help="Quantidade máxima de testes UltraVNC simultâneos.",
    )
    parser.add_argument(
        "--sem-computadores",
        action="store_true",
        help="Não testa as portas UltraVNC cadastradas no banco.",
    )
    parser.add_argument(
        "--sem-firewall",
        action="store_true",
        help="Não consulta as regras do Firewall do Windows.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    timeout = max(0.2, args.timeout)
    workers = max(1, args.workers)

    print("DIAGNÓSTICO DE REDE E PORTAS - MONITORAMENTO DE COMPUTADORES")
    print("Modo seguro: nenhuma configuração, regra de firewall ou dado do banco será alterado.")
    print(f"Projeto: {ROOT_DIR}")

    all_results: list[CheckResult] = []
    all_results.extend(print_section("1. Configuração", validate_configuration()))
    all_results.extend(print_section("2. Porta HTTP da aplicação", check_application_port(timeout)))

    websockify_results, active_websockify_ports = scan_websockify_ports(timeout)
    all_results.extend(print_section("3. Faixa local do Websockify", websockify_results))

    if args.sem_firewall:
        firewall_results = [CheckResult(STATUS_INFO, "Consulta ao Firewall do Windows ignorada por parâmetro.")]
    else:
        firewall_results = check_windows_firewall()
    all_results.extend(print_section("4. Firewall do Windows", firewall_results))

    if args.sem_computadores:
        computer_results = [CheckResult(STATUS_INFO, "Testes UltraVNC ignorados por parâmetro.")]
        computer_summary = {STATUS_OK: 0, STATUS_WARNING: 0, STATUS_ERROR: 0}
    else:
        computer_results, computer_summary = check_computer_vnc_ports(
            args.database, timeout, workers
        )
    all_results.extend(print_section("5. Acesso do servidor aos computadores/UltraVNC", computer_results))

    print("\n=== 6. Validação externa obrigatória ===")
    print(
        "Execute em outro computador da mesma rede, com o servidor iniciado:\n"
        f"  Test-NetConnection {PUBLIC_SERVER_HOST} -Port {APP_PORT}"
    )
    if active_websockify_ports:
        print(
            "Com uma tela noVNC aberta, teste também uma porta Websockify ativa:\n"
            f"  Test-NetConnection {PUBLIC_SERVER_HOST} -Port {active_websockify_ports[0]}"
        )
    else:
        print(
            "Abra uma tela noVNC para criar um proxy e repita o diagnóstico. "
            "A porta ativa aparecerá na seção 3 para teste externo."
        )

    counts = status_counts(all_results)
    print("\n=== RESUMO ===")
    print(
        f"OK: {counts[STATUS_OK]} | INFO: {counts[STATUS_INFO]} | "
        f"ATENÇÃO: {counts[STATUS_WARNING]} | ERRO: {counts[STATUS_ERROR]}"
    )
    if not args.sem_computadores:
        print(
            "UltraVNC: "
            f"{computer_summary[STATUS_OK]} acessíveis, "
            f"{computer_summary[STATUS_WARNING]} sem conexão e "
            f"{computer_summary[STATUS_ERROR]} com cadastro/resolução inválida."
        )

    if counts[STATUS_ERROR] > 0:
        print("Resultado final: existem erros de configuração ou resolução que precisam ser corrigidos.")
        return 2
    if counts[STATUS_WARNING] > 0:
        print("Resultado final: existem pontos que precisam de validação ou liberação de rede/firewall.")
        return 1

    print("Resultado final: os testes executados não encontraram impedimentos.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())