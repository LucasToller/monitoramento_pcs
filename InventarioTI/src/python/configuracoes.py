import os
import json
from typing import Dict, Any


# Padroes da secao "execucao" quando nao informados no JSON
PADROES_EXECUCAO: Dict[str, Any] = {
    "max_workers": 1,
    "nome_maquina_local": "",
    "identificadores_locais": ["localhost", "127.0.0.1", "::1"],
    "auto_detectar_local": True,
    "timeout_local_seg": 60,
    "timeout_remoto_seg": 120,
    "timeout_listar_seg": 60,
    "timeout_getnome_seg": 30,
}

# Funcao que interpreta o booleano vindo do JSON, aceitando strings como 'true/false'
def _parse_bool(valor: Any, padrao: bool = True) -> bool:
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, str):
        v = valor.strip().lower()
        if v in ("1", "true", "sim", "yes", "y", "on"):
            return True
        if v in ("0", "false", "nao", "não", "no", "n", "off"):
            return False
        return padrao
    if valor is None:
        return padrao
    return bool(valor)


def _normalizar_caminho(valor: Any) -> str:
    if not isinstance(valor, str):
        valor = str(valor)
    return os.path.normpath(os.path.expandvars(os.path.expanduser(valor.strip())))

# Garante que subpastas nao sejam caminhos absolutos (evitando escapar da pasta base)
def _validar_subpasta_relativa(nome_chave: str, valor: str) -> str:
    v = _normalizar_caminho(valor)
    if os.path.isabs(v):
        raise ValueError(f"{nome_chave} nao pode ser caminho absoluto: '{v}'")
    # evita coisas como '..\\..'
    partes = [p for p in v.replace("/", os.sep).split(os.sep) if p]
    if any(p == ".." for p in partes):
        raise ValueError(f"{nome_chave} nao pode conter '..': '{v}'")
    return v


# Funcao para carregar e validar as configuracoes definidas em: config\\configuracoes.json
def carregar_configuracoes(base_diretorio: str) -> Dict[str, Any]:
    caminho_arquivo_configuracoes = os.path.join(base_diretorio, "config", "configuracoes.json")

    # Le o arquivo JSON
    try:
        with open(caminho_arquivo_configuracoes, "r", encoding="utf-8") as arquivo:
            configuracoes_lidas: Dict[str, Any] = json.load(arquivo)
    except FileNotFoundError:
        caminho_exemplo = os.path.join(base_diretorio, "config", "configuracoes.example.json")
        raise FileNotFoundError(
            "Arquivo de configuracoes local nao encontrado: "
            f"{caminho_arquivo_configuracoes}. Copie '{caminho_exemplo}' para "
            "'configuracoes.json' e preencha somente no ambiente de execucao. "
            "O arquivo real e ignorado pelo Git."
        )
    except json.JSONDecodeError as erro_json:
        raise ValueError(f"JSON de configuracoes invalido em '{caminho_arquivo_configuracoes}': {erro_json}")

    if not isinstance(configuracoes_lidas, dict):
        raise ValueError("JSON de configuracoes invalido: raiz deve ser um objeto (dict).")

    # Valida estrutura minima
    erros_estrutura_configuracao = []

    caminhos = configuracoes_lidas.get("caminhos")
    if not isinstance(caminhos, dict):
        erros_estrutura_configuracao.append("caminhos (deve ser objeto/dict)")
    else:
        chaves_caminhos_obrigatorios = (
            "pasta_saida_principal",
            "subpasta_planilhas",
            "subpasta_txts",
            "subpasta_falhas",
        )
        for chave in chaves_caminhos_obrigatorios:
            if not caminhos.get(chave):
                erros_estrutura_configuracao.append(f"caminhos.{chave}")

    unidades_organizacionais = configuracoes_lidas.get("unidades_organizacionais")
    if not isinstance(unidades_organizacionais, dict) or not unidades_organizacionais:
        erros_estrutura_configuracao.append("unidades_organizacionais (minimo 1 OU)")

    if erros_estrutura_configuracao:
        raise ValueError("Configuracoes ausentes/invalidas no JSON: " + ", ".join(erros_estrutura_configuracao))

    # Normalizacao e validacao de caminhos
    caminhos_normalizados = dict(caminhos)

    pasta_saida_principal = _normalizar_caminho(
        caminhos_normalizados.get("pasta_saida_principal", "")
    )
    if not os.path.isabs(pasta_saida_principal):
        partes_saida = [
            parte
            for parte in pasta_saida_principal.replace("/", os.sep).split(os.sep)
            if parte
        ]
        if any(parte == ".." for parte in partes_saida):
            raise ValueError(
                "caminhos.pasta_saida_principal nao pode conter '..' quando for relativa."
            )
        pasta_saida_principal = os.path.abspath(
            os.path.join(base_diretorio, pasta_saida_principal)
        )
    caminhos_normalizados["pasta_saida_principal"] = pasta_saida_principal

    caminhos_normalizados["subpasta_planilhas"] = _validar_subpasta_relativa("caminhos.subpasta_planilhas", caminhos_normalizados.get("subpasta_planilhas", "planilhas"))
    caminhos_normalizados["subpasta_txts"] = _validar_subpasta_relativa("caminhos.subpasta_txts", caminhos_normalizados.get("subpasta_txts", "txts"))
    caminhos_normalizados["subpasta_falhas"] = _validar_subpasta_relativa("caminhos.subpasta_falhas", caminhos_normalizados.get("subpasta_falhas", "falhas_captura_de_dados"))

    configuracoes_lidas["caminhos"] = caminhos_normalizados

    # Valida valores das OUs (strings nao vazias)
    for nome_ou, dn_ou in unidades_organizacionais.items():
        if not isinstance(nome_ou, str) or not nome_ou.strip():
            raise ValueError("unidades_organizacionais: chave (nome da OU) invalida.")
        if not isinstance(dn_ou, str) or not dn_ou.strip():
            raise ValueError(f"unidades_organizacionais['{nome_ou}'] deve ser string nao vazia.")

    # Mescla/saneia a secao 'execucao'
    execucao_json = configuracoes_lidas.get("execucao", {})
    if execucao_json is None:
        execucao_json = {}
    if not isinstance(execucao_json, dict):
        raise ValueError("execucao deve ser um objeto/dict no JSON.")

    execucao_mesclada = dict(PADROES_EXECUCAO)
    execucao_mesclada.update(execucao_json)

    # Campos booleanos/strings/listas
    execucao_mesclada["auto_detectar_local"] = _parse_bool(execucao_mesclada.get("auto_detectar_local", True), True)
    execucao_mesclada["nome_maquina_local"] = str(execucao_mesclada.get("nome_maquina_local", "") or "").strip()

    lista_identificadores_locais = execucao_mesclada.get("identificadores_locais", PADROES_EXECUCAO["identificadores_locais"])
    if not isinstance(lista_identificadores_locais, list):
        lista_identificadores_locais = [lista_identificadores_locais]
    ids_locais_normalizados = [str(x).strip() for x in lista_identificadores_locais if str(x).strip()]
    execucao_mesclada["identificadores_locais"] = ids_locais_normalizados or PADROES_EXECUCAO["identificadores_locais"]

    # Campos inteiros com limites minimos
    for chave_parametro, minimo in (
        ("max_workers", 1),
        ("timeout_local_seg", 1),
        ("timeout_remoto_seg", 1),
        ("timeout_listar_seg", 1),
        ("timeout_getnome_seg", 1),
    ):
        try:
            valor_inteiro = int(execucao_mesclada.get(chave_parametro, PADROES_EXECUCAO[chave_parametro]))
        except Exception:
            valor_inteiro = PADROES_EXECUCAO[chave_parametro]
        if valor_inteiro < minimo:
            valor_inteiro = minimo
        execucao_mesclada[chave_parametro] = valor_inteiro

    configuracoes_lidas["execucao"] = execucao_mesclada
    return configuracoes_lidas