"""
Coletor de Inventario de Computadores.

Objetivo:
    - Listar computadores em Unidades Organizacionais do Active Directory.
    - Coletar informacoes de hardware, sistema operacional e rede.
    - Gerar arquivos TXT individuais e uma planilha XLSX consolidada.
    - Integrar a coleta automatica ao Monitoramento de Computadores.

Requisitos:
    - Python 3.x e dependencias do projeto principal.
    - WinRM habilitado e permissoes administrativas nas maquinas-alvo.
    - RSAT e modulo Active Directory disponiveis no Windows Server.

Autor:
    Lucas Toller Gutmann
"""

import argparse
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import locale
import threading
from datetime import datetime
from functools import partial

import execucao_powershell
from menu import selecionar_computadores_por_menu, selecionar_planilha_base_para_comparacao
from configuracoes import carregar_configuracoes
from tratamento_dados import coletar_dados_computador
from saida_relatorios import gerar_txt_por_computador, gerar_planilha, montar_resultado_comparacao_execucoes

# Cores no terminal. Se nao houver colorama instalado, segue sem cores.
try:
    from colorama import Fore, Style, init as colorama_init

    colorama_init(autoreset=True)

    TAG_OK = f"{Fore.GREEN}[OK]{Style.RESET_ALL}"
    TAG_WARN = f"{Fore.YELLOW}[WARN]{Style.RESET_ALL}"
    TAG_ERRO = f"{Fore.RED}[ERRO]{Style.RESET_ALL}"
except Exception:
    TAG_OK = "[OK]"
    TAG_WARN = "[WARN]"
    TAG_ERRO = "[ERRO]"

try:
    locale.setlocale(locale.LC_TIME, "pt_BR.utf8")
except locale.Error:
    pass


# Caminhos resolvidos a partir da pasta do coletor integrado.
BASE_DIRETORIO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CAMINHO_SCRIPT_POWERSHELL_COLETA = os.path.join(BASE_DIRETORIO, "src", "powershell", "coleta_inventario.ps1")
CAMINHO_SCRIPT_POWERSHELL_LISTAR_COMPUTADORES = os.path.join(BASE_DIRETORIO, "src", "powershell", "listar_computadores.ps1")
PROGRESS_MARKER = "INVENTARIO_PROGRESSO="
_PROGRESS_LOCK = threading.Lock()


def _emitir_progresso(automatico: bool, evento: str, **dados):
    if not automatico:
        return
    payload = {"evento": evento, **dados}
    with _PROGRESS_LOCK:
        print(PROGRESS_MARKER + json.dumps(payload, ensure_ascii=False), flush=True)


# Funcao principal
def main(*, automatico: bool = False):
    # Carrega as configuracoes
    configuracoes = carregar_configuracoes(BASE_DIRETORIO)
    CONFIGURACAO_EXECUCAO = dict(configuracoes.get("execucao", {}))
    execucoes_simultaneas_maximas = max(1, int(CONFIGURACAO_EXECUCAO.get("max_workers", 1)))

    # Caminhos saidas
    agora = datetime.now()
    data_execucao = agora.strftime("%d-%m-%Y_%H-%M")
    ano_execucao = agora.strftime("%Y")
    data_pasta = agora.strftime("%d-%m-%Y")

    pasta_saidas = configuracoes["caminhos"]["pasta_saida_principal"]
    pasta_raiz_planilhas = os.path.join(pasta_saidas, configuracoes["caminhos"]["subpasta_planilhas"])
    pasta_planilhas = os.path.join(pasta_saidas, configuracoes["caminhos"]["subpasta_planilhas"], ano_execucao, data_pasta)
    pasta_txts = os.path.join(pasta_saidas, configuracoes["caminhos"]["subpasta_txts"], ano_execucao, data_pasta)
    pasta_falhas = os.path.join(pasta_saidas, configuracoes["caminhos"]["subpasta_falhas"], ano_execucao, data_pasta)

    os.makedirs(pasta_planilhas, exist_ok=True)
    os.makedirs(pasta_txts, exist_ok=True)
    os.makedirs(pasta_falhas, exist_ok=True)

    # Unidades Organizacionais (OUs) definidas no arquivo JSON
    ous = dict(configuracoes["unidades_organizacionais"])

    # Lista os computadores da OU
    listar_computadores_da_ou = partial(
        execucao_powershell.listar_computadores,
        caminho_script_listar_computadores=CAMINHO_SCRIPT_POWERSHELL_LISTAR_COMPUTADORES,
        configuracao_execucao=CONFIGURACAO_EXECUCAO,
    )

    # Selecao dos alvos: menu no uso manual e todas as OUs no modo automatico.
    if automatico:
        computadores = []
        for nome_ou, dn_ou in ous.items():
            try:
                mensagem_etapa = f"Listando computadores da Unidade Organizacional: {nome_ou}..."
                print(f"[INFO] {mensagem_etapa}", flush=True)
                _emitir_progresso(automatico, "etapa", mensagem=mensagem_etapa)
                computadores.extend(listar_computadores_da_ou(dn_ou))
            except Exception as exc:
                mensagem_aviso = f"Falha ao listar '{nome_ou}': {exc}"
                print(f"[AVISO] {mensagem_aviso}", flush=True)
                _emitir_progresso(automatico, "etapa", mensagem=mensagem_aviso)
    else:
        computadores = selecionar_computadores_por_menu(ous, listar_computadores_da_ou)

    if not computadores:
        print("[INFO] Nenhum computador selecionado. Encerrando.", flush=True)
        _emitir_progresso(automatico, "etapa", mensagem="Nenhum computador foi localizado nas OUs configuradas.")
        return None

    # Inicia o calculo do tempo de execucao(Calculo comeca apos selecao do tipo de coleta via menu)
    inicio_execucao = time.perf_counter()

    # Normaliza os nomes dos computadores e remove nomes vazios
    computadores = [computador.strip() for computador in computadores if computador and computador.strip()]

    # Remove computadores duplicados
    computadores = list(dict.fromkeys(computadores))
    if not computadores:
        print("[INFO] Nenhum computador valido informado. Encerrando.")
        return

    total_computadores = len(computadores)
    print(f"\n[INFO] {total_computadores} computadores encontrados ou selecionados para inventariar.\n", flush=True)
    _emitir_progresso(
        automatico,
        "alvos",
        total=total_computadores,
        computadores=computadores,
    )

    caminho_xlsx = os.path.join(pasta_planilhas, f"Computadores_{data_execucao}.xlsx")
    caminho_xlsx_base_comparacao = (
        None if automatico else selecionar_planilha_base_para_comparacao(pasta_raiz_planilhas)
    )

    caminho_log_falhas = os.path.join(pasta_falhas, f"falhas_captura_de_dados_{data_execucao}.txt")
    with open(caminho_log_falhas, "w", encoding="utf-8") as log:
        log.write(f"[{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}] Inicio da execucao\n")
        log.write("-" * 60 + "\n")

    # Verificacao dos scripts PowerShell (evitando loop)
    for caminho_obrigatorio in (CAMINHO_SCRIPT_POWERSHELL_COLETA, CAMINHO_SCRIPT_POWERSHELL_LISTAR_COMPUTADORES):
        if not os.path.exists(caminho_obrigatorio):
            raise FileNotFoundError(f"Script PowerShell nao encontrado: {caminho_obrigatorio}")

    todos_dados: list[dict] = []
    falhas_captura: list[dict] = []
    cache_usuarios: dict[str, str] = {}

    try:
        computadores.sort(key=lambda n: (n or "").lower())
    except Exception:
        pass

    # Execucao paralela da coleta de dados
    tamanho_pool_threads = min(execucoes_simultaneas_maximas, total_computadores)

    def coletar_com_status(computador: str):
        _emitir_progresso(
            automatico,
            "computador",
            computador=computador,
            status="em_execucao",
            total=total_computadores,
            sucessos=len(todos_dados),
            falhas=len(falhas_captura),
        )
        return coletar_dados_computador(
            computador,
            CAMINHO_SCRIPT_POWERSHELL_COLETA,
            BASE_DIRETORIO,
            CONFIGURACAO_EXECUCAO,
            cache_usuarios,
        )

    with ThreadPoolExecutor(max_workers=tamanho_pool_threads) as executor:
        mapa_futuros_por_computador = {
            executor.submit(coletar_com_status, computador): computador
            for computador in computadores
        }

        for indice_progresso, futuro_coleta in enumerate(as_completed(mapa_futuros_por_computador), start=1):
            computador_atual = mapa_futuros_por_computador[futuro_coleta]

            erro_bruto = None
            dados = None

            try:
                dados = futuro_coleta.result()
            except Exception as e:
                erro_bruto = str(e).strip()

            if erro_bruto is None and isinstance(dados, dict) and dados.get("Erro"):
                erro_bruto = str(dados.get("Erro")).strip()

            # Diagnosticos de motivos de erros da coleta de dados
            if erro_bruto:
                texto_erro_bruto = str(erro_bruto).replace("\r\n", "\n").strip()
                texto_erro_minusculo = texto_erro_bruto.lower()
                categoria_erro = "Execucao Remota"
                motivo_erro = "Falha na conexao/execucao remota"

                # Extrai um codigo curto do erro
                codigo_erro_hex = ""
                resultado_busca_hex = re.search(r"0x[0-9A-Fa-f]{8}", texto_erro_bruto)
                if resultado_busca_hex:
                    codigo_erro_hex = resultado_busca_hex.group(0)

                fully_qualified_error_id = ""
                resultado_busca_fqid = re.search(r"FullyQualifiedErrorId\s*:\s*([^\n\r]+)", texto_erro_bruto)
                if resultado_busca_fqid:
                    fully_qualified_error_id = resultado_busca_fqid.group(1).strip()

                fully_qualified_error_id_principal = (
                    fully_qualified_error_id.split(",")[0].strip() if fully_qualified_error_id else ""
                )

                # Resume o erro tecnico para 1 linha
                erro_tecnico_resumido = ""
                texto_base_para_resumo = texto_erro_bruto

                marcador_mensagem_erro = "mensagem de erro:"
                indice_marcador = texto_base_para_resumo.lower().find(marcador_mensagem_erro)
                if indice_marcador >= 0:
                    texto_base_para_resumo = texto_base_para_resumo[indice_marcador + len(marcador_mensagem_erro) :].strip()

                for linha in texto_base_para_resumo.split("\n"):
                    linha_limpa = linha.strip()
                    if not linha_limpa:
                        continue

                    if linha_limpa.startswith("No linha:") or linha_limpa.startswith("+") or linha_limpa.startswith("~"):
                        continue
                    if linha_limpa.startswith("CategoryInfo") or linha_limpa.startswith("FullyQualifiedErrorId"):
                        continue
                    if "Invoke-Command" in linha_limpa:
                        continue

                    erro_tecnico_resumido = linha_limpa
                    break

                if not erro_tecnico_resumido:
                    erro_tecnico_resumido = (
                        texto_base_para_resumo.split("\n")[0].strip() if texto_base_para_resumo else "N/D"
                    )

                # Normaliza espacos e limita tamanho
                erro_tecnico_resumido = re.sub(r"\s+", " ", erro_tecnico_resumido).strip()
                if not erro_tecnico_resumido:
                    erro_tecnico_resumido = "N/D"
                if len(erro_tecnico_resumido) > 180:
                    erro_tecnico_resumido = erro_tecnico_resumido[:180].rstrip() + "..."

                # Filtros/Classificacoes do motivo do erro
                if "json_invalido" in texto_erro_minusculo:
                    categoria_erro = "JSON"
                    motivo_erro = "JSON invalido retornado pelo PowerShell"
                elif "erro_sessao" in texto_erro_minusculo:
                    categoria_erro = "Sessao Remota"
                    motivo_erro = "Sessao WMI falhou (offline/permissao)"
                elif "access is denied" in texto_erro_minusculo or "0x80070005" in texto_erro_minusculo:
                    categoria_erro = "Permissao"
                    motivo_erro = "Acesso negado (sem permissao de administrador)"
                elif (
                    "computer not found" in texto_erro_minusculo
                    or "computernotfound" in texto_erro_minusculo
                    or "nao foi possivel resolver" in texto_erro_minusculo
                ):
                    categoria_erro = "DNS"
                    motivo_erro = "DNS/Nome nao resolvido"
                elif (
                    "winrmoperationtimeout" in texto_erro_minusculo
                    or "timed out" in texto_erro_minusculo
                    or "tempo esgotado" in texto_erro_minusculo
                ):
                    categoria_erro = "Timeout"
                    motivo_erro = "Timeout WinRM (host lento/offline/firewall)"
                elif (
                    "cannotconnect" in texto_erro_minusculo
                    or "winrm cannot complete the operation" in texto_erro_minusculo
                ):
                    categoria_erro = "WinRM"
                    motivo_erro = "WinRM indisponivel (servico/firewall/config)"
                elif "0x80090322" in texto_erro_minusculo or "-2144108387" in texto_erro_minusculo:
                    categoria_erro = "Autenticacao"
                    motivo_erro = "Kerberos/autenticacao (credencial/SPN/trust)"
                elif "has no attribute" in texto_erro_minusculo or "traceback" in texto_erro_minusculo:
                    categoria_erro = "Script Python"
                    motivo_erro = "Erro interno do script (tratamento Python)"

                # Define um codigo curto para ajudar diagnostico
                codigo_erro_curto = codigo_erro_hex or fully_qualified_error_id_principal or "N/D"

                # Grava no log em formato limpo
                with open(caminho_log_falhas, "a", encoding="utf-8") as log:
                    log.write(
                        f"[{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}] Falha ao conectar com: {computador_atual}\n"
                    )
                    log.write(f"Categoria: {categoria_erro}\n")
                    log.write(f"Motivo: {motivo_erro}\n")
                    if codigo_erro_curto != "N/D":
                        log.write(f"Codigo: {codigo_erro_curto}\n")
                    log.write(f"Erro tecnico: {erro_tecnico_resumido}\n")
                    log.write("-" * 60 + "\n")

                falhas_captura.append(
                    {
                        "Computador": computador_atual,
                        "Categoria": categoria_erro,
                        "Motivo": motivo_erro,
                        "Codigo": codigo_erro_curto,
                        "Erro_Tecnico": erro_tecnico_resumido,
                    }
                )
                print(
                    f"[INFO] Progresso: {indice_progresso}/{total_computadores} - "
                    f"{TAG_ERRO} {computador_atual}: {categoria_erro} - {motivo_erro}",
                    flush=True,
                )
                _emitir_progresso(
                    automatico,
                    "computador",
                    computador=computador_atual,
                    status="falha",
                    categoria=categoria_erro,
                    mensagem=motivo_erro,
                    concluidos=indice_progresso,
                    total=total_computadores,
                    sucessos=len(todos_dados),
                    falhas=len(falhas_captura),
                )
                continue
            # Sucesso
            dados.setdefault("Computador", computador_atual)
            todos_dados.append(dados)

            # TXT por maquina
            try:
                gerar_txt_por_computador(dados, pasta_txts, computador_atual, data_execucao)
            except Exception as e_txt:
                with open(caminho_log_falhas, "a", encoding="utf-8") as log:
                    log.write(
                        f"[{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}] Erro ao gerar TXT de {computador_atual}\n"
                    )
                    log.write(f"Erro: {str(e_txt).strip()}\n" + "-" * 60 + "\n")

            print(
                f"[INFO] Progresso: {indice_progresso}/{total_computadores} - {TAG_OK} {computador_atual}",
                flush=True,
            )
            _emitir_progresso(
                automatico,
                "computador",
                computador=computador_atual,
                status="concluido",
                categoria="Sucesso",
                mensagem="Dados coletados com sucesso.",
                concluidos=indice_progresso,
                total=total_computadores,
                sucessos=len(todos_dados),
                falhas=len(falhas_captura),
            )

    # Finaliza o calculo do tempo de execucao
    tempo_execucao_segundos = time.perf_counter() - inicio_execucao

    # Nao gerar planilha quando vir os dados vazios. Em casos de um computador selecionado, ou se todos vierem com dados vazios.
    if not todos_dados:
        print("[AVISO] Nenhuma coleta bem-sucedida. A planilha nao sera gerada.", flush=True)
        _emitir_progresso(automatico, "etapa", mensagem="Nenhuma coleta foi concluída com sucesso.")
        return None  # Encerra sem salvar o arquivo

    resultado_comparacao_execucoes = None
    if caminho_xlsx_base_comparacao:
        resultado_comparacao_execucoes = montar_resultado_comparacao_execucoes(
            todos_dados,
            caminho_xlsx_base_comparacao,
        )

    # Planilha - Apos finalizar a coleta dos dados de todos os computadores
    _emitir_progresso(automatico, "etapa", mensagem="Gerando a planilha consolidada do inventário...")
    gerar_planilha(
        todos_dados,
        caminho_xlsx,
        falhas_captura=falhas_captura,
        total_alvos_planejados=total_computadores,
        tempo_execucao_segundos=tempo_execucao_segundos,
        subpasta_txts=configuracoes["caminhos"]["subpasta_txts"],
        data_execucao=data_execucao,
        resultado_comparacao_execucoes=resultado_comparacao_execucoes,
    )
    print(f"\n[OK] Planilha gerada salva em: {caminho_xlsx}\n", flush=True)
    print(f"[OK] Sucessos: {len(todos_dados)} | Falhas: {len(falhas_captura)}", flush=True)
    _emitir_progresso(automatico, "etapa", mensagem="Planilha gerada. Preparando atualização do sistema...")
    if caminho_xlsx_base_comparacao:
        print(f"[INFO] Comparacao realizada com a execucao base: {caminho_xlsx_base_comparacao}")
    if falhas_captura:
        print(f"[INFO] Log de falhas: {caminho_log_falhas}\n")

    return {
        "planilha": caminho_xlsx,
        "log_falhas": caminho_log_falhas if falhas_captura else "",
        "total_alvos": total_computadores,
        "sucessos": len(todos_dados),
        "falhas": len(falhas_captura),
        "duracao_segundos": round(tempo_execucao_segundos, 2),
    }


def _argumentos_linha_comando():
    parser = argparse.ArgumentParser(description="Coleta do Inventario TI")
    parser.add_argument(
        "--automatico",
        action="store_true",
        help="Executa todas as OUs sem exibir menus interativos.",
    )
    return parser.parse_args()


# Execucao
if __name__ == "__main__":
    argumentos = _argumentos_linha_comando()
    resultado = main(automatico=argumentos.automatico)
    if argumentos.automatico:
        if not resultado:
            print("INVENTARIO_AUTOMATICO_RESULTADO=" + json.dumps({"ok": False}, ensure_ascii=False), flush=True)
            raise SystemExit(1)
        print(
            "INVENTARIO_AUTOMATICO_RESULTADO="
            + json.dumps({"ok": True, **resultado}, ensure_ascii=False),
            flush=True,
        )