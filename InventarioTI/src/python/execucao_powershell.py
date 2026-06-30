import base64
import json
import os
import platform
import subprocess


def normalizar_nome_computador(nome: str) -> str:
    nome_normalizado = (nome or "").strip().lower().rstrip("$")
    partes_nome = nome_normalizado.split(".")
    if len(partes_nome) == 4 and all(parte.isdigit() for parte in partes_nome):
        return nome_normalizado
    return partes_nome[0]


def eh_maquina_local(nome_alvo: str, configuracao_execucao: dict | None = None) -> bool:
    configuracao = configuracao_execucao or {}
    automatico = configuracao.get("auto_detectar_local", True)
    nome_configuracao = normalizar_nome_computador(configuracao.get("nome_maquina_local", ""))
    ids_configuracao = [
        normalizar_nome_computador(item)
        for item in configuracao.get("identificadores_locais", ["localhost", "127.0.0.1", "::1"])
    ]

    nomes_locais = set(ids_configuracao)
    if automatico:
        nomes_locais.update(
            {
                normalizar_nome_computador(os.environ.get("COMPUTERNAME")),
                normalizar_nome_computador(platform.node()),
            }
        )
    if nome_configuracao:
        nomes_locais.add(nome_configuracao)
    return normalizar_nome_computador(nome_alvo) in nomes_locais


def _ps_string(valor: str) -> str:
    return str(valor or "").replace("'", "''")


def _carregar_script_base64(caminho_script: str) -> str:
    if not caminho_script or not os.path.isfile(caminho_script):
        raise FileNotFoundError(f"Script PowerShell nao encontrado: {caminho_script}")
    with open(caminho_script, "rb") as arquivo:
        conteudo = arquivo.read()
    # utf-8-sig remove BOM quando existir e preserva caracteres do script.
    texto = conteudo.decode("utf-8-sig")
    return base64.b64encode(texto.encode("utf-8")).decode("ascii")


def _comando_powershell(codigo: str) -> list[str]:
    codigo_codificado = base64.b64encode(codigo.encode("utf-16-le")).decode("ascii")
    return [
        "powershell.exe",
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-EncodedCommand",
        codigo_codificado,
    ]


def _bloco_script(caminho_script: str) -> str:
    script_base64 = _carregar_script_base64(caminho_script)
    return (
        "$scriptText=[System.Text.Encoding]::UTF8.GetString("
        f"[System.Convert]::FromBase64String('{script_base64}'));"
        "$scriptBlock=[System.Management.Automation.ScriptBlock]::Create($scriptText);"
    )


def _executar(comando: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        comando,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
    )


def executar_script_remoto(
    computador: str,
    caminho_script_powershell: str,
    configuracao_execucao: dict | None = None,
) -> str:
    configuracao = configuracao_execucao or {}
    tempo_limite_local = int(configuracao.get("timeout_local_seg", 60))
    tempo_limite_remoto = int(configuracao.get("timeout_remoto_seg", 60))
    alvo_eh_local = eh_maquina_local(computador, configuracao)
    preparar_bloco = _bloco_script(caminho_script_powershell)

    if alvo_eh_local:
        print(f"[INFO] Executando script localmente em '{computador}' ...", flush=True)
        codigo = (
            "$ErrorActionPreference='Stop';"
            f"{preparar_bloco}"
            "& $scriptBlock | Out-String -Width 4096"
        )
        tempo_limite_execucao = tempo_limite_local
        modo_execucao = "local"
    else:
        print(f"[INFO] Executando script remotamente em '{computador}' ...", flush=True)
        computador_escapado = _ps_string(computador)
        codigo = (
            "$ErrorActionPreference='Stop';"
            f"{preparar_bloco}"
            f"Invoke-Command -ComputerName '{computador_escapado}' "
            "-ScriptBlock $scriptBlock -ErrorAction Stop | Out-String -Width 4096"
        )
        tempo_limite_execucao = tempo_limite_remoto
        modo_execucao = "remoto"

    try:
        resultado = _executar(_comando_powershell(codigo), tempo_limite_execucao)
    except subprocess.TimeoutExpired as exc:
        acao = "coletar localmente" if alvo_eh_local else "executar script remoto"
        raise RuntimeError(f"Tempo esgotado ao {acao} em {computador}.") from exc

    saida = (resultado.stdout or "").strip()
    if resultado.returncode != 0 or not saida:
        erro = (resultado.stderr or "").strip() or "sem detalhes"
        raise RuntimeError(f"Falha ao executar script ({modo_execucao}) em {computador}: {erro}")
    return saida


def listar_computadores(
    dn_unidade_organizacional: str,
    caminho_script_listar_computadores: str,
    configuracao_execucao: dict | None = None,
) -> list[str]:
    tempo_limite = int((configuracao_execucao or {}).get("timeout_listar_seg", 60))
    preparar_bloco = _bloco_script(caminho_script_listar_computadores)
    search_base = _ps_string(dn_unidade_organizacional)
    codigo = (
        "$ErrorActionPreference='Stop';"
        f"{preparar_bloco}"
        f"& $scriptBlock -SearchBase '{search_base}' | Out-String -Width 4096"
    )
    try:
        resultado = _executar(_comando_powershell(codigo), tempo_limite)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Tempo esgotado ao listar computadores da OU.") from exc

    if resultado.returncode != 0:
        erro = (resultado.stderr or "").strip() or "sem detalhes"
        raise RuntimeError(f"Falha ao listar computadores: {erro}")
    return [linha.strip() for linha in (resultado.stdout or "").splitlines() if linha.strip()]


def obter_nome_usuario(
    usuario_ad: str,
    caminho_script_obter_nome: str,
    configuracao_execucao: dict | None = None,
) -> str:
    if not usuario_ad or usuario_ad == "N/D":
        return "N/D"

    tempo_limite = int((configuracao_execucao or {}).get("timeout_getnome_seg", 30))
    preparar_bloco = _bloco_script(caminho_script_obter_nome)
    usuario = _ps_string(usuario_ad)
    codigo = (
        "$ErrorActionPreference='SilentlyContinue';"
        f"{preparar_bloco}"
        f"& $scriptBlock -Sam '{usuario}' | Out-String -Width 4096"
    )
    try:
        resultado = _executar(_comando_powershell(codigo), tempo_limite)
    except subprocess.TimeoutExpired:
        return "N/D"

    saida = (resultado.stdout or "").strip()
    return saida if resultado.returncode == 0 and saida else "N/D"


def converter_json_para_python(texto_json: str):
    if not texto_json:
        return {}
    try:
        json_sanitizado = texto_json.lstrip("\ufeff").strip()
        if not json_sanitizado:
            return {}
        return json.loads(json_sanitizado)
    except json.JSONDecodeError as erro_json:
        raise ValueError(
            f"JSON_INVALIDO: {erro_json.msg} (linha {erro_json.lineno}, coluna {erro_json.colno})"
        )