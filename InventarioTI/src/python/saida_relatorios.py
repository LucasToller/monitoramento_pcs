import os
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.formatting.rule import CellIsRule, FormulaRule

# Formata o tempo da execucao do script
def formatar_tempo_execucao(tempo_execucao_segundos: float | None) -> str:
    if tempo_execucao_segundos is None:
        return "N/D"
    try:
        segundos_totais = int(round(float(tempo_execucao_segundos)))
    except Exception:
        return "N/D"
    
    horas = segundos_totais // 3600
    minutos = (segundos_totais % 3600) // 60
    segundos = segundos_totais % 60
    return f"{horas:02d}h {minutos:02d}m {segundos:02d}s"


def normalizar_valor_comparacao(valor) -> str:
    if valor in [None, ""]:
        return "N/D"

    if isinstance(valor, int):
        return str(valor)

    if isinstance(valor, float):
        valor = round(valor, 2)
        if float(valor).is_integer():
            return str(int(valor))
        return f"{valor:.2f}".rstrip("0").rstrip(".")

    texto = str(valor).strip()
    return texto if texto else "N/D"


def carregar_dados_inventario_planilha(caminho_xlsx_base: str) -> dict[str, dict]:
    inventario_base: dict[str, dict] = {}

    if not caminho_xlsx_base or not os.path.exists(caminho_xlsx_base):
        return inventario_base

    try:
        planilha_base = load_workbook(caminho_xlsx_base, data_only=True)
    except Exception:
        return inventario_base

    if "Inventario" not in planilha_base.sheetnames:
        try:
            planilha_base.close()
        except Exception:
            pass
        return inventario_base

    aba_inventario_base = planilha_base["Inventario"]

    cabecalhos = []
    for celula in aba_inventario_base[1]:
        cabecalhos.append(str(celula.value).strip() if celula.value is not None else "")

    for linha in aba_inventario_base.iter_rows(min_row=2, values_only=True):
        registro = {}
        for indice_coluna, valor in enumerate(linha):
            if indice_coluna < len(cabecalhos):
                nome_cabecalho = cabecalhos[indice_coluna]
                if nome_cabecalho:
                    registro[nome_cabecalho] = valor

        nome_computador = normalizar_valor_comparacao(registro.get("Computador"))
        if nome_computador != "N/D":
            inventario_base[nome_computador.upper()] = registro

    try:
        planilha_base.close()
    except Exception:
        pass

    return inventario_base


def montar_resultado_comparacao_execucoes(todos_dados: list[dict], caminho_xlsx_base: str) -> dict | None:
    if not caminho_xlsx_base:
        return None

    inventario_base = carregar_dados_inventario_planilha(caminho_xlsx_base)

    campos_monitorados = [
        ("Usuario_Logado", "Usuario Logado"),
        ("Usuario_Nome_Completo", "Nome Completo do Usuario"),
        ("IP_Principal", "IP Principal"),
        ("MAC", "MAC"),
        ("Velocidade_Rede", "Velocidade de Rede"),
        ("Placa_Rede", "Placa de Rede"),
        ("SO", "Sistema Operacional"),
        ("Versao_SO", "Versao do SO"),
        ("Fabricante", "Fabricante"),
        ("Modelo", "Modelo"),
        ("Numero_Serie", "Numero de Serie"),
        ("Processador", "Processador"),
        ("Total_GB_RAM", "Memoria RAM Total (GB)"),
        ("Qtd_Monitores", "Quantidade de Monitores"),
        ("Monitores", "Monitores"),
        ("DiscoC_Fisico_Modelo", "Modelo do Disco C"),
        ("DiscoC_Fisico_Tamanho_Nominal_GB", "Tamanho Nominal do Disco C (GB)"),
        ("Tipo_Armazenamento", "Tipo de Armazenamento"),
    ]

    comparacoes: list[dict] = []
    status_por_computador: dict[str, str] = {}
    campos_alterados_por_computador: dict[str, list[str]] = {}
    campos_tecnicos_alterados_por_computador: dict[str, set[str]] = {}
    alteracoes_por_campo: dict[str, int] = {}

    total_comparados = 0
    total_novos = 0
    total_com_alteracoes = 0
    total_sem_alteracoes = 0

    try:
        todos_dados_ordenados = sorted(todos_dados, key=lambda r: str(r.get("Computador") or "").lower())
    except Exception:
        todos_dados_ordenados = todos_dados

    for registro_atual in todos_dados_ordenados:
        computador = normalizar_valor_comparacao(registro_atual.get("Computador"))
        if computador == "N/D":
            continue

        chave_computador = computador.upper()
        total_comparados += 1
        registro_base = inventario_base.get(chave_computador)

        if not registro_base:
            total_novos += 1
            status_por_computador[chave_computador] = "Novo"
            campos_alterados_por_computador[chave_computador] = ["Registro novo na execucao atual"]
            campos_tecnicos_alterados_por_computador[chave_computador] = set()
            comparacoes.append(
                {
                    "Computador": computador,
                    "Status": "Novo",
                    "Campo": "Registro",
                    "Valor_Anterior": "Nao encontrado na planilha base",
                    "Valor_Atual": "Computador encontrado na execucao atual",
                }
            )
            continue

        houve_alteracao = False
        rotulos_alterados = []
        chaves_tecnicas_alteradas = set()

        for nome_campo, rotulo_campo in campos_monitorados:
            valor_anterior = normalizar_valor_comparacao(registro_base.get(nome_campo))
            valor_atual = normalizar_valor_comparacao(registro_atual.get(nome_campo))

            if valor_anterior != valor_atual:
                houve_alteracao = True
                rotulos_alterados.append(rotulo_campo)
                chaves_tecnicas_alteradas.add(nome_campo)
                alteracoes_por_campo[rotulo_campo] = alteracoes_por_campo.get(rotulo_campo, 0) + 1
                comparacoes.append(
                    {
                        "Computador": computador,
                        "Status": "Alterado",
                        "Campo": rotulo_campo,
                        "Valor_Anterior": valor_anterior,
                        "Valor_Atual": valor_atual,
                    }
                )

        if houve_alteracao:
            total_com_alteracoes += 1
            status_por_computador[chave_computador] = "Alterado"
            campos_alterados_por_computador[chave_computador] = rotulos_alterados
            campos_tecnicos_alterados_por_computador[chave_computador] = chaves_tecnicas_alteradas
        else:
            total_sem_alteracoes += 1
            status_por_computador[chave_computador] = "Sem alteracao"
            campos_alterados_por_computador[chave_computador] = []
            campos_tecnicos_alterados_por_computador[chave_computador] = set()

    alteracoes_por_campo_ordenadas = sorted(
        alteracoes_por_campo.items(),
        key=lambda item: (-item[1], item[0]),
    )

    return {
        "Caminho_Arquivo_Base": caminho_xlsx_base,
        "Nome_Arquivo_Base": os.path.basename(caminho_xlsx_base),
        "Comparacoes": comparacoes,
        "Status_Por_Computador": status_por_computador,
        "Campos_Alterados_Por_Computador": campos_alterados_por_computador,
        "Campos_Tecnicos_Alterados_Por_Computador": campos_tecnicos_alterados_por_computador,
        "Alteracoes_Por_Campo": alteracoes_por_campo_ordenadas,
        "Total_Comparados": total_comparados,
        "Total_Novos": total_novos,
        "Total_Com_Alteracoes": total_com_alteracoes,
        "Total_Sem_Alteracoes": total_sem_alteracoes,
    }


# Gera TXT individual com todos os dados coletados por computador
def gerar_txt_por_computador(dados: dict, pasta_txts: str, computador: str, data_execucao: str) -> str:
        nome_txt = f"{computador}_{data_execucao}.txt"
        caminho_txt = os.path.join(pasta_txts, nome_txt)
        os.makedirs(pasta_txts, exist_ok=True)
        with open(caminho_txt, "w", encoding="utf-8") as txt:
            txt.write(f"{computador}  {data_execucao}\n{'='*60}\n\n")
            
            txt.write("[USUARIO]\n")
            txt.write(f"Usuario Atual Logado: {dados.get('Usuario_Logado')}\n")
            txt.write(f"Nome Completo do Usuario: {dados.get('Usuario_Nome_Completo')}\n\n")
            
            txt.write("[IDENTIFICACAO]\n")
            txt.write(f"Fabricante: {dados.get('Fabricante')}\n")
            txt.write(f"Modelo: {dados.get('Modelo')}\n")
            txt.write(f"Numero de Serie: {dados.get('Numero_Serie')}\n\n")
            
            txt.write("[SISTEMA OPERACIONAL]\n")
            txt.write(f"Sistema Operacional: {dados.get('SO')}\n")
            txt.write(f"Versao do SO: {dados.get('Versao_SO')}\n")
            txt.write(f"Data de Instalacao do SO: {dados.get('Data_Instalacao_SO')}\n\n")
            
            txt.write("[BOOT]\n")
            txt.write(f"Ultimo Boot: {dados.get('Ultimo_Boot')}\n")
            txt.write(f"Tempo de Inicializacao: {dados.get('Tempo_Inicializacao')}\n")
            txt.write(f"Tempo Total Ligado: {dados.get('Tempo_Total_Ligado')}\n\n")
            
            txt.write("[PROCESSADOR]\n")
            txt.write(f"Processador: {dados.get('Processador')}\n\n")
            
            txt.write("[PLACA DE VIDEO]\n")
            txt.write(f"Placa de Video: {dados.get('Placa_Video')}\n\n")
            
            txt.write("[MONITORES]\n")
            txt.write(f"Quantidade de Monitores: {dados.get('Qtd_Monitores')}\n")
            txt.write(f"Monitores: {dados.get('Monitores')}\n\n")
            
            txt.write("[MEMORIA RAM]\n") 
            modulos_RAM = dados.get("Memoria_RAM", [])
            if modulos_RAM:
                for i, m in enumerate(modulos_RAM, start=1):
                    capacidade_RAM = m.get("Capacidade_GB", "N/D")
                    frequencia_RAM = m.get("Frequencia_MHz", "N/D")
                    geracao_RAM = m.get("Geracao_RAM", "N/D")
                    txt.write(f"Modulo {i}: {capacidade_RAM} GB - {frequencia_RAM} MHz - {geracao_RAM}\n")
                txt.write(f"Quantidade de modulos: {dados.get('Qtd_Modulos_RAM')}\n")
                txt.write(f"Geracao da memoria: {dados.get('Geracao_RAM')}\n")
                txt.write(f"Memoria total: {dados.get('Total_GB_RAM')} GB\n\n")
            else:
                txt.write("Nenhum modulo de memoria detectado.\n\n")
            
            txt.write("[ARMAZENAMENTO]\n")
            txt.write(f"Disco Fisico (C) - Nominal: {dados.get('DiscoC_Fisico_Tamanho_Nominal_GB')} GB\n")
            txt.write(f"Disco Fisico (C) - Real: {dados.get('DiscoC_Fisico_Tamanho_Real_GB')} GB\n")
            txt.write(f"Disco Fisico (C) - Modelo: {dados.get('DiscoC_Fisico_Modelo')}\n")
            txt.write(f"Capacidade Fisica Total do(s) Disco(s): {dados.get('Capacidade_Fisica_Total')} GB\n")
            txt.write(f"Armazenamento Total do Disco C (Volume): {dados.get('DiscoC_Total_GB')} GB\n")
            txt.write(f"Utilizado: {dados.get('DiscoC_Usado_GB')} GB ({dados.get('DiscoC_Uso_Pct')}%)\n")
            txt.write(f"Disponivel: {dados.get('DiscoC_Livre_GB')} GB ({dados.get('DiscoC_Livre_Pct')}%)\n")
            txt.write(f"Tipo de Armazenamento: {dados.get('Tipo_Armazenamento')}\n\n")
            
            txt.write("[REDE]\n")
            txt.write(f"IP Principal: {dados.get('IP_Principal')}\n")
            txt.write(f"MAC: {dados.get('MAC')}\n")
            txt.write(f"Velocidade de Rede: {dados.get('Velocidade_Rede')}\n")
            txt.write(f"Placa de Rede: {dados.get('Placa_Rede')}\n\n")
                
        # Fim da funcao gerar_txt_por_computador        
        return caminho_txt


# Gera planilha - Somente apos finalizar a coleta dos dados de todos os computadores
def gerar_planilha(todos_dados: list[dict], caminho_xlsx: str, falhas_captura: list[dict] | None = None, total_alvos_planejados: int | None = None, tempo_execucao_segundos: float | None = None, subpasta_txts: str = "txts", data_execucao: str = "", resultado_comparacao_execucoes: dict | None = None) -> None:
    planilha = Workbook()
    aba_planilha = planilha.active
    aba_planilha.title = "Inventario"

    campos_planilha = [
        "Usuario_Logado", "Usuario_Nome_Completo",
        "Computador", "Fabricante", "Modelo", "Numero_Serie",
        "SO", "Versao_SO", "Data_Instalacao_SO", 
        "Ultimo_Boot", "Tempo_Inicializacao", "Tempo_Total_Ligado",
        "Processador", "Placa_Video","Qtd_Monitores", "Monitores",
        "Total_GB_RAM", "Qtd_Modulos_RAM", "Geracao_RAM",
        "Capacidade_Fisica_Total","DiscoC_Fisico_Tamanho_Nominal_GB", "DiscoC_Fisico_Tamanho_Real_GB", "DiscoC_Fisico_Modelo",
        "DiscoC_Total_GB","DiscoC_Usado_GB","DiscoC_Uso_Pct","DiscoC_Livre_GB","DiscoC_Livre_Pct","Tipo_Armazenamento",
        "IP_Principal","MAC","Velocidade_Rede","Placa_Rede",
        "Status_Comparacao", "Campos_Alterados",
    ]
    aba_planilha.append(campos_planilha)

    # Estilo do cabecalho
    for celula in aba_planilha[1]:
        celula.font = Font(bold=True)
        celula.fill = PatternFill("solid", fgColor="DDDDDD")
        celula.alignment = Alignment(horizontal="center", vertical="center")

    # Mapas de formatacao por coluna
    colunas_duas_casas = {"Total_GB_RAM", "Capacidade_Fisica_Total", "DiscoC_Fisico_Tamanho_Real_GB", "DiscoC_Total_GB", "DiscoC_Usado_GB", "DiscoC_Livre_GB"}
    colunas_inteiro = {"Qtd_Modulos_RAM", "Qtd_Monitores", "DiscoC_Fisico_Tamanho_Nominal_GB"}
    colunas_percentual = {"DiscoC_Uso_Pct", "DiscoC_Livre_Pct"}

    indice_por_campo = {nome: i for i, nome in enumerate(campos_planilha, start=1)}
    largura_maxima_coluna = {i: len(nome) for nome, i in indice_por_campo.items()}  

    resultado_comparacao_execucoes = resultado_comparacao_execucoes or {}
    status_comparacao_por_computador = resultado_comparacao_execucoes.get("Status_Por_Computador", {})
    campos_alterados_por_computador = resultado_comparacao_execucoes.get("Campos_Alterados_Por_Computador", {})
    campos_tecnicos_alterados_por_computador = resultado_comparacao_execucoes.get("Campos_Tecnicos_Alterados_Por_Computador", {})

    preenchimento_comparacao_novo = PatternFill("solid", fgColor="E2F0D9")
    preenchimento_comparacao_alterado = PatternFill("solid", fgColor="D9EAF7")
    preenchimento_comparacao_sem_alteracao = PatternFill("solid", fgColor="EDEDED")

    # Congela o cabecalho da planilha
    aba_planilha.freeze_panes = "A2"

    # Ordenar automaticamente em ordem por nome dos computadores
    try:
        todos_dados.sort(key=lambda r: (r.get("Computador") or "").lower())
    except Exception:
        pass

    # Escrita das linhas: formata texto, numero, percentual e mede largura
    for registro in todos_dados:
        linha_atual = aba_planilha.max_row + 1
        nome_computador_registro = str(registro.get("Computador") or "").strip()
        chave_computador_registro = nome_computador_registro.upper() if nome_computador_registro else ""
        status_comparacao_registro = status_comparacao_por_computador.get(chave_computador_registro, "Nao comparado")
        campos_alterados_registro = campos_alterados_por_computador.get(chave_computador_registro, [])
        campos_tecnicos_alterados_registro = campos_tecnicos_alterados_por_computador.get(chave_computador_registro, set())

        if campos_alterados_registro:
            texto_campos_alterados = "; ".join(campos_alterados_registro)
        elif status_comparacao_registro == "Sem alteracao":
            texto_campos_alterados = "Nenhuma alteracao relevante"
        else:
            texto_campos_alterados = "N/D"

        for nome_campo, indice_coluna in indice_por_campo.items():
            if nome_campo == "Status_Comparacao":
                valor_bruto = status_comparacao_registro
            elif nome_campo == "Campos_Alterados":
                valor_bruto = texto_campos_alterados
            else:
                valor_bruto = registro.get(nome_campo, "")

            valor_final = valor_bruto
            numerico = False

            # Conversao para numero quando necessario
            if valor_final == "N/D":
                pass
            elif isinstance(valor_final, (int, float)):
                numerico = True
            elif isinstance(valor_final, str):
                
                # Sanitiza strings que poderiam virar formula no Excel
                if valor_final and valor_final[0] in ("=", "+", "-", "@"):
                    valor_final = "'" + valor_final
                else:
                    # Converter string numerica (suporta virgula como decimal)
                    texto_para_conversao = valor_final.replace(",", ".").strip()
                    try:
                        valor_final = float(texto_para_conversao)
                        numerico = True
                    except ValueError:
                        pass

            celula = aba_planilha.cell(row = linha_atual, column = indice_coluna, value = valor_final)
            
            # Hyperlink no nome do computador
            if nome_campo == "Computador" and valor_final not in ["", "N/D", None] and data_execucao:
                nome_arquivo_txt = f"{valor_final}_{data_execucao}.txt"
            
                # Pasta da DATA (sem hora): "dd-mm-YYYY"
                data_pasta = data_execucao.split("_")[0]
                
                # Pega o ano da data_execucao "dd-mm-YYYY_HH-MM"
                try:
                    ano_execucao = data_pasta.split("-")[2]  # "YYYY"
                except Exception:
                    ano_execucao = ""
                
                # Caminho relativo considerando: /txts/ANO/data_execucao/
                if ano_execucao:
                    caminho_pasta_txts = f"../../../{subpasta_txts}/{ano_execucao}/{data_pasta}/{nome_arquivo_txt}"
                else:
                    caminho_pasta_txts = f"../../../{subpasta_txts}/{data_pasta}/{nome_arquivo_txt}"
            
                celula.hyperlink = caminho_pasta_txts
                celula.font = Font(color="0000FF", underline="single")
             

            # Formatacao numerica por coluna
            if nome_campo in colunas_percentual and numerico:
                
                # Converte para fracao
                if celula.value > 1:
                    celula.value = celula.value / 100.0
                celula.number_format = "0.00%"
                celula.alignment = Alignment(horizontal="right")
            elif nome_campo in colunas_duas_casas and numerico:
                celula.number_format = "0.00"
                celula.alignment = Alignment(horizontal="right")
            elif nome_campo in colunas_inteiro and numerico:
                celula.number_format = "0"
                celula.alignment = Alignment(horizontal="right")

            # Destaques da comparacao entre execucoes
            if nome_campo == "Status_Comparacao":
                if status_comparacao_registro == "Novo":
                    celula.fill = preenchimento_comparacao_novo
                    celula.font = Font(bold=True)
                elif status_comparacao_registro == "Alterado":
                    celula.fill = preenchimento_comparacao_alterado
                    celula.font = Font(bold=True)
                elif status_comparacao_registro == "Sem alteracao":
                    celula.fill = preenchimento_comparacao_sem_alteracao
            elif nome_campo == "Campos_Alterados":
                if status_comparacao_registro == "Novo":
                    celula.fill = preenchimento_comparacao_novo
                elif status_comparacao_registro == "Alterado":
                    celula.fill = preenchimento_comparacao_alterado
            elif nome_campo == "Computador" and status_comparacao_registro == "Novo":
                celula.fill = preenchimento_comparacao_novo
            elif status_comparacao_registro == "Alterado" and nome_campo in campos_tecnicos_alterados_registro:
                celula.fill = preenchimento_comparacao_alterado

            # Mede largura da coluna 
            texto_celula = str(celula.value) if celula.value is not None else ""
            if len(texto_celula) > largura_maxima_coluna[indice_coluna]:
                largura_maxima_coluna[indice_coluna] = len(texto_celula)
    
    # Habilita AutoFiltro na planilha apos inserir os dados coletados
    aba_planilha.auto_filter.ref = aba_planilha.dimensions

    # Aplica larguras
    for indice_coluna, largura in largura_maxima_coluna.items():
        letra_coluna = get_column_letter(indice_coluna)
        aba_planilha.column_dimensions[letra_coluna].width = min(largura + 2, 60)
        
        # Formatacao condicional da aba Inventario
    linha_inicial_dados = 2
    linha_final_dados = aba_planilha.max_row

    if linha_final_dados >= linha_inicial_dados:
        preenchimento_alerta = PatternFill("solid", fgColor="FFF2CC")   # amarelo claro
        preenchimento_critico = PatternFill("solid", fgColor="F4CCCC") # vermelho claro

        indice_coluna_tempo_total_ligado = indice_por_campo["Tempo_Total_Ligado"]
        indice_coluna_total_gb_ram = indice_por_campo["Total_GB_RAM"]
        indice_coluna_disco_uso_pct = indice_por_campo["DiscoC_Uso_Pct"]
        indice_coluna_disco_livre_pct = indice_por_campo["DiscoC_Livre_Pct"]

        letra_coluna_tempo_total_ligado = get_column_letter(indice_coluna_tempo_total_ligado)
        letra_coluna_total_gb_ram = get_column_letter(indice_coluna_total_gb_ram)
        letra_coluna_disco_uso_pct = get_column_letter(indice_coluna_disco_uso_pct)
        letra_coluna_disco_livre_pct = get_column_letter(indice_coluna_disco_livre_pct)

        intervalo_tempo_total_ligado = (
            f"{letra_coluna_tempo_total_ligado}{linha_inicial_dados}:"
            f"{letra_coluna_tempo_total_ligado}{linha_final_dados}"
        )
        intervalo_total_gb_ram = (
            f"{letra_coluna_total_gb_ram}{linha_inicial_dados}:"
            f"{letra_coluna_total_gb_ram}{linha_final_dados}"
        )
        intervalo_disco_uso_pct = (
            f"{letra_coluna_disco_uso_pct}{linha_inicial_dados}:"
            f"{letra_coluna_disco_uso_pct}{linha_final_dados}"
        )
        intervalo_disco_livre_pct = (
            f"{letra_coluna_disco_livre_pct}{linha_inicial_dados}:"
            f"{letra_coluna_disco_livre_pct}{linha_final_dados}"
        )

        # Disco livre (%): <= 10% critico | <= 20% alerta
        aba_planilha.conditional_formatting.add(
            intervalo_disco_livre_pct,
            CellIsRule(
                operator="lessThanOrEqual",
                formula=["0.10"],
                stopIfTrue=True,
                fill=preenchimento_critico,
            ),
        )
        aba_planilha.conditional_formatting.add(
            intervalo_disco_livre_pct,
            CellIsRule(
                operator="lessThanOrEqual",
                formula=["0.20"],
                stopIfTrue=True,
                fill=preenchimento_alerta,
            ),
        )

        # Disco em uso (%): >= 90% critico | >= 80% alerta
        aba_planilha.conditional_formatting.add(
            intervalo_disco_uso_pct,
            CellIsRule(
                operator="greaterThanOrEqual",
                formula=["0.90"],
                stopIfTrue=True,
                fill=preenchimento_critico,
            ),
        )
        aba_planilha.conditional_formatting.add(
            intervalo_disco_uso_pct,
            CellIsRule(
                operator="greaterThanOrEqual",
                formula=["0.80"],
                stopIfTrue=True,
                fill=preenchimento_alerta,
            ),
        )

        # RAM total: <= 4 GB critico | <= 8 GB alerta
        aba_planilha.conditional_formatting.add(
            intervalo_total_gb_ram,
            CellIsRule(
                operator="lessThanOrEqual",
                formula=["4"],
                stopIfTrue=True,
                fill=preenchimento_critico,
            ),
        )
        aba_planilha.conditional_formatting.add(
            intervalo_total_gb_ram,
            CellIsRule(
                operator="lessThanOrEqual",
                formula=["8"],
                stopIfTrue=True,
                fill=preenchimento_alerta,
            ),
        )

        # Tempo total ligado:
        # >= 15 dias critico | >= 7 dias alerta
        aba_planilha.conditional_formatting.add(
            intervalo_tempo_total_ligado,
            FormulaRule(
                formula=[
                    f'=IFERROR(VALUE(LEFT({letra_coluna_tempo_total_ligado}{linha_inicial_dados},FIND("d",{letra_coluna_tempo_total_ligado}{linha_inicial_dados})-1))>=15,FALSE)'
                ],
                stopIfTrue=True,
                fill=preenchimento_critico,
            ),
        )
        aba_planilha.conditional_formatting.add(
            intervalo_tempo_total_ligado,
            FormulaRule(
                formula=[
                    f'=IFERROR(VALUE(LEFT({letra_coluna_tempo_total_ligado}{linha_inicial_dados},FIND("d",{letra_coluna_tempo_total_ligado}{linha_inicial_dados})-1))>=7,FALSE)'
                ],
                stopIfTrue=True,
                fill=preenchimento_alerta,
            ),
        )


    # Aba RESUMO - total de coletas com sucesso e falhas
    falhas_captura = falhas_captura or []
    total_sucesso = len(todos_dados)
    total_falhas = len(falhas_captura)
    total_alvos = total_alvos_planejados if total_alvos_planejados is not None else (total_sucesso + total_falhas)
    taxa_sucesso = (total_sucesso / total_alvos) if total_alvos else 0.0
    taxa_falhas  = (total_falhas  / total_alvos) if total_alvos else 0.0

    # Cria uma planilha "secundaria" de resumo dentro do arquivo xlsx gerado
    aba_resumo = planilha.create_sheet("Resumo")

    # Titulo
    aba_resumo.merge_cells("A1:B1")
    celula_titulo = aba_resumo.cell(row = 1, column = 1, value="Resumo da Execucao")
    celula_titulo.font = Font(bold = True)
    celula_titulo.alignment = Alignment(horizontal="center")

    # Indicadores:
    # Total de Alvos
    aba_resumo.cell(row=3, column=1, value="Total de Alvos").font = Font(bold=True)
    celula = aba_resumo.cell(row=3, column=2, value=total_alvos); celula.number_format = "#,##0"; celula.alignment = Alignment(horizontal="right")

    # Coletas com sucesso
    aba_resumo.cell(row=4, column=1, value="Coletas com Sucesso").font = Font(bold=True)
    celula = aba_resumo.cell(row=4, column=2, value="=COUNTA(Inventario!C:C)-1"); celula.number_format = "#,##0"; celula.alignment = Alignment(horizontal="right")

    # Falhas de coleta
    aba_resumo.cell(row=5, column=1, value="Falhas de Coleta").font = Font(bold=True)
    celula = aba_resumo.cell(row=5, column=2, value="=B3-B4"); celula.number_format = "#,##0"; celula.alignment = Alignment(horizontal="right")

    # Taxa de sucesso
    aba_resumo.cell(row=6, column=1, value="Taxa de Sucesso").font = Font(bold=True)
    celula = aba_resumo.cell(row=6, column=2, value="=IF(B3>0, B4/B3, 0)"); celula.number_format = "0.00%"; celula.alignment = Alignment(horizontal="right")
    
    # Taxa de falhas
    aba_resumo.cell(row=7, column=1, value="Taxa de Falhas").font = Font(bold=True)
    celula = aba_resumo.cell(row=7, column=2, value="=IF(B3>0, B5/B3, 0)"); celula.number_format = "0.00%"; celula.alignment = Alignment(horizontal="right")
    
    # Tempo total de execucao
    aba_resumo.cell(row=8, column=1, value="Tempo Total de Execucao").font = Font(bold=True)
    celula = aba_resumo.cell(row=8, column=2, value=formatar_tempo_execucao(tempo_execucao_segundos))
    celula.alignment = Alignment(horizontal="right")

    linha_inicio_falhas = 10

    # Indicadores da comparacao entre execucoes
    if resultado_comparacao_execucoes and resultado_comparacao_execucoes.get("Caminho_Arquivo_Base"):
        aba_resumo.merge_cells("A10:B10")
        celula_titulo_comparacao = aba_resumo.cell(row=10, column=1, value="Comparacao entre Execucoes")
        celula_titulo_comparacao.font = Font(bold=True)
        celula_titulo_comparacao.alignment = Alignment(horizontal="center")

        aba_resumo.cell(row=11, column=1, value="Planilha Base").font = Font(bold=True)
        aba_resumo.cell(row=11, column=2, value=resultado_comparacao_execucoes.get("Nome_Arquivo_Base", "N/D"))

        aba_resumo.cell(row=12, column=1, value="Total Comparados").font = Font(bold=True)
        celula = aba_resumo.cell(row=12, column=2, value=resultado_comparacao_execucoes.get("Total_Comparados", 0))
        celula.number_format = "#,##0"
        celula.alignment = Alignment(horizontal="right")

        aba_resumo.cell(row=13, column=1, value="Total com Alteracoes").font = Font(bold=True)
        celula = aba_resumo.cell(row=13, column=2, value=resultado_comparacao_execucoes.get("Total_Com_Alteracoes", 0))
        celula.number_format = "#,##0"
        celula.alignment = Alignment(horizontal="right")

        aba_resumo.cell(row=14, column=1, value="Total Novos").font = Font(bold=True)
        celula = aba_resumo.cell(row=14, column=2, value=resultado_comparacao_execucoes.get("Total_Novos", 0))
        celula.number_format = "#,##0"
        celula.alignment = Alignment(horizontal="right")

        aba_resumo.cell(row=15, column=1, value="Total sem Alteracoes").font = Font(bold=True)
        celula = aba_resumo.cell(row=15, column=2, value=resultado_comparacao_execucoes.get("Total_Sem_Alteracoes", 0))
        celula.number_format = "#,##0"
        celula.alignment = Alignment(horizontal="right")

        linha_inicio_falhas = 17

    
    # Larguras dinamicas
    rotulos_resumo = ["Resumo da Execucao","Total de Alvos","Coletas com Sucesso","Falhas de Coleta","Taxa de Sucesso","Taxa de Falhas", "Tempo Total de Execucao"]
    valores_resumo_formatados = [f"{total_alvos:,}".replace(",", "."), f"{total_sucesso:,}".replace(",", "."), f"{total_falhas:,}".replace(",", "."), f"{taxa_sucesso:.2%}", f"{taxa_falhas:.2%}", formatar_tempo_execucao(tempo_execucao_segundos)]
    largura_coluna_1 = min(max(len(resultados) for resultados in rotulos_resumo) + 2, 35)
    largura_coluna_2 = min(max(len(str(valores)) for valores in valores_resumo_formatados) + 5, 20)
    aba_resumo.column_dimensions["A"].width = largura_coluna_1
    aba_resumo.column_dimensions["B"].width = largura_coluna_2

    if resultado_comparacao_execucoes and resultado_comparacao_execucoes.get("Caminho_Arquivo_Base"):
        largura_planilha_base = len(str(resultado_comparacao_execucoes.get("Nome_Arquivo_Base", "N/D"))) + 2
        aba_resumo.column_dimensions["B"].width = max(aba_resumo.column_dimensions["B"].width, min(largura_planilha_base, 45))


    # Tabela de falhas
    if falhas_captura:
        falhas_ordenadas = sorted(
            falhas_captura,
            key=lambda f: (
                str(f.get("Categoria") or ""),
                str(f.get("Motivo") or ""),
                str(f.get("Computador") or ""),
            ),
        )

        aba_resumo.merge_cells(start_row=linha_inicio_falhas, start_column=1, end_row=linha_inicio_falhas, end_column=5)
        celula_falhas_titulo = aba_resumo.cell(row=linha_inicio_falhas, column=1, value="Falhas Detalhadas")
        celula_falhas_titulo.font = Font(bold=True)
        celula_falhas_titulo.alignment = Alignment(horizontal="center", vertical="center")

        # Estilo do cabecalho
        cabecalho = linha_inicio_falhas + 1
        cabecalhos_falhas = ["Computador", "Categoria", "Motivo", "Codigo", "Erro_Tecnico"]

        for indice_coluna, nome_cabecalho in enumerate(cabecalhos_falhas, start=1):
            celula = aba_resumo.cell(row=cabecalho, column=indice_coluna, value=nome_cabecalho)
            celula.font = Font(bold=True)
            celula.fill = PatternFill("solid", fgColor="DDDDDD")
            celula.alignment = Alignment(horizontal="center", vertical="center")

        # Dados
        primeira_linha_dados = cabecalho + 1
        linha = primeira_linha_dados
        for falha in falhas_ordenadas:
            aba_resumo.cell(row=linha, column=1, value=falha.get("Computador", "N/D"))
            aba_resumo.cell(row=linha, column=2, value=falha.get("Categoria", "N/D"))
            aba_resumo.cell(row=linha, column=3, value=falha.get("Motivo", "N/D"))
            aba_resumo.cell(row=linha, column=4, value=falha.get("Codigo", "N/D"))
            aba_resumo.cell(row=linha, column=5, value=falha.get("Erro_Tecnico", "N/D"))
            linha += 1

        # Filtro e congelamento
        aba_resumo.auto_filter.ref = f"A{cabecalho}:E{linha-1}"
        aba_resumo.freeze_panes = f"A{primeira_linha_dados}"

        # Ajuste de larguras
        largura_nome_computador = max((len(str(f.get("Computador") or "N/D")) for f in falhas_ordenadas), default=0)
        largura_categoria = max((len(str(f.get("Categoria") or "N/D")) for f in falhas_ordenadas), default=0)
        largura_texto_motivo = max((len(str(f.get("Motivo") or "N/D")) for f in falhas_ordenadas), default=0)
        largura_codigo = max((len(str(f.get("Codigo") or "N/D")) for f in falhas_ordenadas), default=0)
        largura_erro_tecnico = max((len(str(f.get("Erro_Tecnico") or "N/D")) for f in falhas_ordenadas), default=0)

        aba_resumo.column_dimensions["A"].width = max(aba_resumo.column_dimensions["A"].width, min(largura_nome_computador + 2, 35))
        aba_resumo.column_dimensions["B"].width = max(aba_resumo.column_dimensions["B"].width, min(largura_categoria + 2, 20))
        aba_resumo.column_dimensions["C"].width = max(aba_resumo.column_dimensions["C"].width, min(largura_texto_motivo + 2, 45))
        aba_resumo.column_dimensions["D"].width = max(12, min(largura_codigo + 2, 28))
        aba_resumo.column_dimensions["E"].width = max(25, min(largura_erro_tecnico + 2, 80))

        # Aba adicional: Falhas por Motivo
        aba_falhas_motivo = planilha.create_sheet("Falhas por Motivo")

        cabecalhos_motivo = ["Categoria", "Motivo", "Quantidade", "Percentual"]
        for indice_coluna, nome_cabecalho in enumerate(cabecalhos_motivo, start=1):
            celula = aba_falhas_motivo.cell(row=1, column=indice_coluna, value=nome_cabecalho)
            celula.font = Font(bold=True)
            celula.fill = PatternFill("solid", fgColor="DDDDDD")
            celula.alignment = Alignment(horizontal="center", vertical="center")

        agrupamento_falhas = {}
        for falha in falhas_ordenadas:
            categoria = str(falha.get("Categoria") or "N/D")
            motivo = str(falha.get("Motivo") or "N/D")
            chave = (categoria, motivo)
            agrupamento_falhas[chave] = agrupamento_falhas.get(chave, 0) + 1

        linha_falha = 2
        for (categoria, motivo), quantidade in sorted(
            agrupamento_falhas.items(),
            key=lambda item: (-item[1], item[0][0], item[0][1])
        ):
            aba_falhas_motivo.cell(row=linha_falha, column=1, value=categoria)
            aba_falhas_motivo.cell(row=linha_falha, column=2, value=motivo)

            celula_qtd = aba_falhas_motivo.cell(row=linha_falha, column=3, value=quantidade)
            celula_qtd.number_format = "#,##0"
            celula_qtd.alignment = Alignment(horizontal="right")

            percentual = (quantidade / total_falhas) if total_falhas else 0
            celula_pct = aba_falhas_motivo.cell(row=linha_falha, column=4, value=percentual)
            celula_pct.number_format = "0.00%"
            celula_pct.alignment = Alignment(horizontal="right")

            linha_falha += 1

        aba_falhas_motivo.auto_filter.ref = f"A1:D{linha_falha-1}"
        aba_falhas_motivo.freeze_panes = "A2"
        aba_falhas_motivo.column_dimensions["A"].width = 20
        aba_falhas_motivo.column_dimensions["B"].width = 45
        aba_falhas_motivo.column_dimensions["C"].width = 12
        aba_falhas_motivo.column_dimensions["D"].width = 12

    else:
        aba_resumo.freeze_panes = "A3"

        aba_falhas_motivo = planilha.create_sheet("Falhas por Motivo")
        aba_falhas_motivo.cell(row=1, column=1, value="Sem falhas registradas nesta execucao.")
        aba_falhas_motivo.column_dimensions["A"].width = 40


    # Aba COMPARACAO - comparacao entre execucoes
    if resultado_comparacao_execucoes and resultado_comparacao_execucoes.get("Caminho_Arquivo_Base"):
        aba_comparacao = planilha.create_sheet("Comparacao")

        aba_comparacao.merge_cells("A1:E1")
        celula_titulo_comparacao = aba_comparacao.cell(row=1, column=1, value="Comparacao entre Execucoes")
        celula_titulo_comparacao.font = Font(bold=True)
        celula_titulo_comparacao.alignment = Alignment(horizontal="center", vertical="center")

        aba_comparacao.cell(row=3, column=1, value="Planilha Base").font = Font(bold=True)
        aba_comparacao.cell(row=3, column=2, value=resultado_comparacao_execucoes.get("Nome_Arquivo_Base", "N/D"))

        aba_comparacao.cell(row=4, column=1, value="Total Comparados").font = Font(bold=True)
        celula = aba_comparacao.cell(row=4, column=2, value=resultado_comparacao_execucoes.get("Total_Comparados", 0))
        celula.number_format = "#,##0"
        celula.alignment = Alignment(horizontal="right")

        aba_comparacao.cell(row=5, column=1, value="Total com Alteracoes").font = Font(bold=True)
        celula = aba_comparacao.cell(row=5, column=2, value=resultado_comparacao_execucoes.get("Total_Com_Alteracoes", 0))
        celula.number_format = "#,##0"
        celula.alignment = Alignment(horizontal="right")

        aba_comparacao.cell(row=6, column=1, value="Total Novos").font = Font(bold=True)
        celula = aba_comparacao.cell(row=6, column=2, value=resultado_comparacao_execucoes.get("Total_Novos", 0))
        celula.number_format = "#,##0"
        celula.alignment = Alignment(horizontal="right")

        aba_comparacao.cell(row=7, column=1, value="Total sem Alteracoes").font = Font(bold=True)
        celula = aba_comparacao.cell(row=7, column=2, value=resultado_comparacao_execucoes.get("Total_Sem_Alteracoes", 0))
        celula.number_format = "#,##0"
        celula.alignment = Alignment(horizontal="right")

        alteracoes_por_campo = resultado_comparacao_execucoes.get("Alteracoes_Por_Campo", [])
        aba_comparacao.cell(row=3, column=4, value="Alteracoes por Campo").font = Font(bold=True)
        aba_comparacao.cell(row=4, column=4, value="Campo").font = Font(bold=True)
        aba_comparacao.cell(row=4, column=5, value="Quantidade").font = Font(bold=True)
        for coluna in (4, 5):
            celula = aba_comparacao.cell(row=4, column=coluna)
            celula.fill = PatternFill("solid", fgColor="DDDDDD")
            celula.alignment = Alignment(horizontal="center", vertical="center")

        linha_campo = 5
        for campo, quantidade in alteracoes_por_campo:
            aba_comparacao.cell(row=linha_campo, column=4, value=campo)
            celula = aba_comparacao.cell(row=linha_campo, column=5, value=quantidade)
            celula.number_format = "#,##0"
            celula.alignment = Alignment(horizontal="right")
            linha_campo += 1

        linha_inicio_detalhes = max(10, linha_campo + 2)
        cabecalho_comparacao = linha_inicio_detalhes
        cabecalhos_comparacao = ["Computador", "Status", "Campo", "Valor_Anterior", "Valor_Atual"]

        for indice_coluna, nome_cabecalho in enumerate(cabecalhos_comparacao, start=1):
            celula = aba_comparacao.cell(row=cabecalho_comparacao, column=indice_coluna, value=nome_cabecalho)
            celula.font = Font(bold=True)
            celula.fill = PatternFill("solid", fgColor="DDDDDD")
            celula.alignment = Alignment(horizontal="center", vertical="center")

        comparacoes = resultado_comparacao_execucoes.get("Comparacoes", [])

        if comparacoes:
            linha_comparacao = cabecalho_comparacao + 1

            for comparacao in comparacoes:
                aba_comparacao.cell(row=linha_comparacao, column=1, value=comparacao.get("Computador", "N/D"))
                celula_status = aba_comparacao.cell(row=linha_comparacao, column=2, value=comparacao.get("Status", "N/D"))
                aba_comparacao.cell(row=linha_comparacao, column=3, value=comparacao.get("Campo", "N/D"))
                aba_comparacao.cell(row=linha_comparacao, column=4, value=comparacao.get("Valor_Anterior", "N/D"))
                celula_atual = aba_comparacao.cell(row=linha_comparacao, column=5, value=comparacao.get("Valor_Atual", "N/D"))

                if comparacao.get("Status") == "Novo":
                    celula_status.fill = preenchimento_comparacao_novo
                    celula_status.font = Font(bold=True)
                    celula_atual.fill = preenchimento_comparacao_novo
                elif comparacao.get("Status") == "Alterado":
                    celula_status.fill = preenchimento_comparacao_alterado
                    celula_status.font = Font(bold=True)
                    celula_atual.fill = preenchimento_comparacao_alterado

                linha_comparacao += 1

            aba_comparacao.auto_filter.ref = f"A{cabecalho_comparacao}:E{linha_comparacao-1}"
            aba_comparacao.freeze_panes = f"A{cabecalho_comparacao+1}"
        else:
            aba_comparacao.cell(
                row=cabecalho_comparacao + 1,
                column=1,
                value="Nenhuma alteracao relevante encontrada nos computadores comparados.",
            )

        aba_comparacao.column_dimensions["A"].width = 22
        aba_comparacao.column_dimensions["B"].width = 18
        aba_comparacao.column_dimensions["C"].width = 32
        aba_comparacao.column_dimensions["D"].width = 45
        aba_comparacao.column_dimensions["E"].width = 45

    # Salva arquivo
    os.makedirs(os.path.dirname(caminho_xlsx) or ".", exist_ok=True)
    planilha.save(caminho_xlsx)