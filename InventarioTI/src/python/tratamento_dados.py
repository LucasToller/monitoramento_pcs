import os
from datetime import datetime
import execucao_powershell

# Funcao: Coleta e trata dados individualmente de cada computador coletado
def coletar_dados_computador(computador: str, CAMINHO_SCRIPT_POWERSHELL: str, BASE_DIRETORIO: str, CONFIGURACAO_EXECUCAO: dict | None = None, cache_usuarios: dict | None = None) -> dict:
    
    dados = {"Computador": computador}
    try:
        
        # Retorno dos dados captados pelo script em PowerShell, de forma bruta (sem nenhum tratamento)
        retorno_dados_coletados_powershell = execucao_powershell.executar_script_remoto(computador, CAMINHO_SCRIPT_POWERSHELL,CONFIGURACAO_EXECUCAO)
        dados_brutos = execucao_powershell.converter_json_para_python(retorno_dados_coletados_powershell)
        if not dados_brutos:
            raise Exception("ERRO_SESSAO: Sessao remota retornou nula (maquina offline ou sem permissao).")


        # Tratamento dos dados  
        dados_computador = dados_brutos.get("CS", {})
        dados_sistema_operacional = dados_brutos.get("OS", {})
        dados_bios = dados_brutos.get("BIOS", {})
        dados_inicializacao = dados_brutos.get("Boot", {})
        dados_processador = dados_brutos.get("CPU", {})
        dados_placa_video = dados_brutos.get("GPU", [])
        dados_monitores = dados_brutos.get("Monitors_ID", [])
        dados_tamanho_monitores = dados_brutos.get("Monitors_Size", [])
        dados_memoria_ram = dados_brutos.get("RAM", [])
        dados_armazenamento = dados_brutos.get("Volumes", [])
        dados_discos = dados_brutos.get("Disks", [])
        dados_disco_c = dados_brutos.get("Disk_C", {})
        dados_rede = dados_brutos.get("Net", [])
        dados_ip = dados_brutos.get("IP", {})
        dados_placa_rede = dados_brutos.get("Net", [])
        
        
        # Nome completo do usuario no AD
        CAMINHO_POWERSHELL_OBTER_NOME_USUARIO = os.path.join(BASE_DIRETORIO, "src", "powershell", "obter_nome_usuario.ps1")
        usuario_ad = str(dados_computador.get("UserName") or "").strip()
        dados["Usuario_Logado"] = (usuario_ad.split("\\")[-1] if usuario_ad else "N/D")
        
        # Cache de usuarios
        usuario_logado = dados.get("Usuario_Logado", "N/D")
        if usuario_logado in ["", "N/D"]:
            dados["Usuario_Nome_Completo"] = "N/D"
        elif cache_usuarios is not None and usuario_logado in cache_usuarios:
            dados["Usuario_Nome_Completo"] = cache_usuarios[usuario_logado]
        
        else:
            nome_completo = execucao_powershell.obter_nome_usuario(usuario_logado,CAMINHO_POWERSHELL_OBTER_NOME_USUARIO,CONFIGURACAO_EXECUCAO)
            dados["Usuario_Nome_Completo"] = nome_completo
        
            if cache_usuarios is not None and nome_completo not in ["", "N/D", None]:
                cache_usuarios[usuario_logado] = nome_completo
   
           
        # Identificacao do computador - Fabricante, modelo e numero de serie
        fabricante = str(dados_computador.get("Manufacturer") or "").strip()
        modelo_computador = str(dados_computador.get("Model") or "").strip()
        serie_bios = str(dados_bios.get("SerialNumber") or "").strip()
        
        # Filtra valores invalidos/placeholder que alguns fabricantes gravam no SMBIOS
        espacos_reservados = {
        "", "default string", "to be filled by o.e.m.", "to be filled by oem",
        "system serial number", "not available", "unavailable", "n/a", "none", "unknown"
        }
        
        serie_bios_normalizada = serie_bios.lower().replace(".", "").replace(" ", "")
        serie_invalida = (
            serie_bios_normalizada in {p.replace(" ", "").replace(".", "") for p in espacos_reservados} 
            or (serie_bios != "" and serie_bios.strip("0") == "") 
            or (len(serie_bios) >= 6 and len(set(serie_bios)) == 1))  
        
        numero_serie_backup = str(dados_brutos.get("CSProduct", {}).get("IdentifyingNumber") or "").strip()
        serie_final = serie_bios if not serie_invalida and serie_bios else (numero_serie_backup or "N/D")
        dados["Fabricante"] = fabricante or "N/D"
        dados["Modelo"] = modelo_computador or "N/D"
        dados["Numero_Serie"] = serie_final
        
        
        # Sistema Operacional - SO, versao do SO e data de instalacao do sistema operacional
        dados["SO"] = dados_sistema_operacional.get("Caption", "N/D")
        dados["Versao_SO"] = dados_sistema_operacional.get("Version", "N/D")
        dados["Data_Instalacao_SO"] = dados_sistema_operacional.get("InstallDate", "N/D")
        
        data_instalacao = dados["Data_Instalacao_SO"]
        if isinstance(data_instalacao, str) and "Date(" in data_instalacao:
            try:
                # Extrai milissegundos e converte corretamente
                timestamp_ms = int(data_instalacao.split("(")[1].split(")")[0])
                data_instalacao_real = datetime.fromtimestamp(timestamp_ms / 1000)
                dados["Data_Instalacao_SO"] = data_instalacao_real.strftime("%A, %d de %B de %Y %H:%M:%S")
            except Exception:
                dados["Data_Instalacao_SO"] = "N/D"


        # Ultimo boot e tempo ligado - Data da ultima vez que foi inicializado e o tempo total ligado
        dados["Ultimo_Boot"] = "N/D"
        dados["Tempo_Total_Ligado"] = "N/D"

        # Fontes brutas: evento WMI
        carimbo_evento_boot = str(dados_inicializacao.get("TimeCreated", "") or "").strip()
        carimbo_wmi_boot = str(dados_sistema_operacional.get("LastBootUpTime", "") or "").strip()

        carimbo_boot_preferencial = carimbo_evento_boot or carimbo_wmi_boot
        data_ultimo_boot = None

        if carimbo_boot_preferencial:
            try:
                if "Date(" in carimbo_boot_preferencial:  
                    boot_milissegundos = int("".join(ch for ch in carimbo_boot_preferencial if ch.isdigit()))
                    data_ultimo_boot = datetime.fromtimestamp(boot_milissegundos / 1000)
                    
                elif "T" in carimbo_boot_preferencial and ":" in carimbo_boot_preferencial: 
                    iso_normalizado = carimbo_boot_preferencial[:-1] + "+00:00" if carimbo_boot_preferencial.endswith("Z") else carimbo_boot_preferencial
                    data_ultimo_boot = datetime.fromisoformat(iso_normalizado)
                    
                else:  
                    # Extrai apenas os 14 digitos iniciais no padrao WMI: YYYYMMDDHHMMSS
                    digitos = "".join(c for c in carimbo_boot_preferencial if c.isdigit())
                    if len(digitos := digitos) >= 14:
                        data_ultimo_boot = datetime.strptime(digitos[:14], "%Y%m%d%H%M%S")

                # Normaliza para horario local
                if data_ultimo_boot and getattr(data_ultimo_boot, "tzinfo", None) is not None:
                    data_ultimo_boot = data_ultimo_boot.astimezone().replace(tzinfo=None)
            except Exception:
                data_ultimo_boot = None

        if data_ultimo_boot:
            
            # Formata o ultimo boot
            dados["Ultimo_Boot"] = data_ultimo_boot.strftime("%A, %d de %B de %Y %H:%M:%S")
            try:
                segundos_totais = int((datetime.now() - data_ultimo_boot).total_seconds())
                if segundos_totais < 0:
                    segundos_totais = 0
                
                # Realiza o calculo do tempo total ligado   
                dias = segundos_totais // 86400 
                horas = (segundos_totais % 86400) // 3600 
                minutos = (segundos_totais % 3600) // 60 
                segundos=  segundos_totais % 60
                
                # Formata o tempo total ligado
                dados["Tempo_Total_Ligado"] = f"{dias}d {horas}h {minutos}m {segundos}s"
            except Exception:
                pass  
        

        # Tempo de inicializacao (minutos e segundos)
        if isinstance(dados_inicializacao, dict) and "Properties" in dados_inicializacao:
            try:
                tempo_inicializacao_ms = dados_inicializacao.get("Properties", [{}]*7)[6].get("Value", None)
                if tempo_inicializacao_ms:
                    tempo_total_segundos = int(float(tempo_inicializacao_ms) / 1000)
                    minutos = (tempo_total_segundos % 3600) // 60
                    segundos = tempo_total_segundos % 60
                    
                    dados["Tempo_Inicializacao"] = f"{minutos}m {segundos}s"
                else:
                    dados["Tempo_Inicializacao"] = "Sem dados"           
            except Exception:
                dados["Tempo_Inicializacao"] = "N/D"
        else:
            dados["Tempo_Inicializacao"] = "N/D"
            
            
        # Processador (CPU) - Nome, geracao e a frequencia em GHz
        dados["Processador"] = dados_processador.get("Name", "N/D")
        
        
        # Placa de Video (GPU) - Nome e memoria da placa de video
        if isinstance(dados_placa_video, dict):
            dados_placa_video = [dados_placa_video]

        placas_video = []
        for gpu in dados_placa_video:
            nome_placa_video = gpu.get("Name", "N/D")
            memoria = gpu.get("AdapterRAM", 0)
            memoria_GB = round(int(memoria) / (1024**3), 2) if memoria else "N/D"
            placas_video.append(f"{nome_placa_video} ({memoria_GB} GB)")
        
        dados["Placa_Video"] = ", ".join(placas_video) if placas_video else "N/D"


        # Monitor - Marca, modelo, polegada
        if isinstance(dados_monitores, dict):
            dados_monitores = [dados_monitores]
        if isinstance(dados_tamanho_monitores, dict):
            dados_tamanho_monitores = [dados_tamanho_monitores]

        dados_tamanho_por_instancia: dict[str, dict] = {}
        for registro_tamanho in (dados_tamanho_monitores or []):
            instancia_monitor = str(registro_tamanho.get("InstanceName") or "").strip()
            if instancia_monitor:
                dados_tamanho_por_instancia[instancia_monitor] = registro_tamanho

        # Converte arrays EDID (lista de ints) para texto legivel
        monitores_formatados: list[str] = []

        for registro_identificacao in (dados_monitores or []):
            instancia_monitor = str(registro_identificacao.get("InstanceName") or "").strip()

            # Marca do monitor
            fabricante_monitor = registro_identificacao.get("ManufacturerName")
            fabricante_texto = ""

            if isinstance(fabricante_monitor, list):
                for valor in fabricante_monitor:
                    try:
                        codigo_ascii = int(valor)
                    except Exception:
                        continue
                    if codigo_ascii <= 0:
                        continue
                    if 32 <= codigo_ascii <= 126:
                        fabricante_texto += chr(codigo_ascii)
            elif isinstance(fabricante_monitor, str):
                fabricante_texto = fabricante_monitor.strip()
            elif fabricante_monitor is not None:
                fabricante_texto = str(fabricante_monitor).strip()

            fabricante_texto = fabricante_texto.strip() or "N/D"

            # Modelo do monitor 
            modelo_monitor = registro_identificacao.get("UserFriendlyName")
            modelo_texto = ""

            if isinstance(modelo_monitor, list):
                for valor in modelo_monitor:
                    try:
                        codigo_ascii = int(valor)
                    except Exception:
                        continue
                    if codigo_ascii <= 0:
                        continue
                    if 32 <= codigo_ascii <= 126:
                        modelo_texto += chr(codigo_ascii)
            elif isinstance(modelo_monitor, str):
                modelo_texto = modelo_monitor.strip()
            elif modelo_monitor is not None:
                modelo_texto = str(modelo_monitor).strip()

            modelo_texto = modelo_texto.strip()

            # Fallback
            if not modelo_texto:
                codigo_produto = registro_identificacao.get("ProductCodeID")
                codigo_produto_texto = ""

                if isinstance(codigo_produto, list):
                    for valor in codigo_produto:
                        try:
                            codigo_ascii = int(valor)
                        except Exception:
                            continue
                        if codigo_ascii <= 0:
                            continue
                        if 32 <= codigo_ascii <= 126:
                            codigo_produto_texto += chr(codigo_ascii)
                elif isinstance(codigo_produto, str):
                    codigo_produto_texto = codigo_produto.strip()
                elif codigo_produto is not None:
                    codigo_produto_texto = str(codigo_produto).strip()

                modelo_texto = codigo_produto_texto.strip()

            if not modelo_texto:
                modelo_texto = "N/D"

            # Polegadas do monitor
            polegadas_monitor: int | None = None
            registro_tamanho_monitor = dados_tamanho_por_instancia.get(instancia_monitor, {})

            try:
                largura_cm = float(registro_tamanho_monitor.get("MaxHorizontalImageSize") or 0)
                altura_cm = float(registro_tamanho_monitor.get("MaxVerticalImageSize") or 0)

                # Calculo de conversao para polegadas
                if largura_cm > 0 and altura_cm > 0:
                    largura_polegadas = largura_cm / 2.54
                    altura_polegadas = altura_cm / 2.54
                    diagonal_polegadas = (largura_polegadas ** 2 + altura_polegadas ** 2) ** 0.5
                    
                    polegadas_arredondadas = int(round(diagonal_polegadas, 0))
                    if 10 <= polegadas_arredondadas <= 100:
                        polegadas_monitor = polegadas_arredondadas
            except Exception:
                polegadas_monitor = None

            if fabricante_texto == "N/D" and modelo_texto == "N/D":
                continue

            # Formatacao saida final
            nome_exibicao = modelo_texto if modelo_texto.lower().startswith(fabricante_texto.lower()) else f"{fabricante_texto} {modelo_texto}"
            nome_exibicao = nome_exibicao.replace("N/D", "").strip() or "Monitor Desconhecido"
            
            if polegadas_monitor is not None:
                monitores_formatados.append(f'{nome_exibicao} ({polegadas_monitor}")')
            else:
                monitores_formatados.append(nome_exibicao)

        dados["Qtd_Monitores"] = len(monitores_formatados)
        dados["Monitores"] = "; ".join(monitores_formatados) if monitores_formatados else "N/D"


        # Memoria RAM - Quantidade de modulos, frequencia, total em Gigabytes e geracao (DDR)
        if isinstance(dados_memoria_ram, dict):
            dados_memoria_ram = [dados_memoria_ram]
            
        # Mapa para geracao DDR 
        mapa_geracao_DDR = {20: "DDR1", 21: "DDR2", 24: "DDR3", 26: "DDR4", 34: "DDR5"}
            
        total_ram = 0
        memoria_ram = []
        geracao_encontrada = set()
        
        for modulo in dados_memoria_ram:     
            capacidade = int(modulo.get("Capacity", 0))
            frequencia = modulo.get("Speed", "N/D")
            codigo_tipo_memoria = modulo.get("SMBIOSMemoryType", modulo.get("MemoryType"))
            
            try:
                codigo_tipo_memoria = int(codigo_tipo_memoria) if codigo_tipo_memoria is not None else None
            except (TypeError, ValueError):
                codigo_tipo_memoria = None
                
            geracao = mapa_geracao_DDR.get(codigo_tipo_memoria, "N/D")
            
            if capacidade > 0:
                memoria_ram.append({
                    "Capacidade_GB": round(capacidade/ (1024**3), 2),
                    "Frequencia_MHz": frequencia,
                    "Geracao_RAM": geracao
                })
                total_ram += capacidade
                if geracao not in ("N/D",):
                    geracao_encontrada.add (geracao)
                    
        dados["Qtd_Modulos_RAM"] = len(memoria_ram)
        dados["Total_GB_RAM"] = round(total_ram / (1024**3), 2) if total_ram else "N/D"
        dados["Memoria_RAM"] = memoria_ram
        dados["Geracao_RAM"] = (next(iter(geracao_encontrada)) if len(geracao_encontrada) == 1
                                else ("Misto" if geracao_encontrada else "N/D"))


        # Armazenamento Fisico - tipo de disco fisico (SSD/HDD). Tamanho, utilizacao e disponivel em GB e %
        if isinstance(dados_armazenamento, dict):
            dados_armazenamento = [dados_armazenamento]
        if isinstance(dados_discos, dict):
            dados_discos = [dados_discos]
            
            for campo_c in ("DiscoC_Total_GB","DiscoC_Usado_GB","DiscoC_Uso_Pct","DiscoC_Livre_GB","DiscoC_Livre_Pct"):
                dados.setdefault(campo_c, "N/D")

        if dados_armazenamento:
            try:
                for volume in dados_armazenamento:
                    # letra da unidade (C, D, …)
                    letra = (volume.get("DriveLetter") or "").strip().upper()
                    prefixo = f"Disco_{letra}" if letra else "Disco_Sem_Letra"
                    
                    total = int(volume.get("Size") or 0)
                    livre = int(volume.get("SizeRemaining") or 0)
                    usado = max(total - livre, 0)

                    if total > 0:
                        Total_GB = round(total / (1024**3), 2)
                        Usado_GB = round(usado / (1024**3), 2)
                        Uso_Pct = round((usado / total) * 100, 2)
                        Livre_GB = round(livre / (1024**3), 2)
                        Livre_Pct = round((livre / total) * 100, 2)
                        
                        # Chaves dinamicas por unidade
                        dados[f"{prefixo}_Total_GB"] = Total_GB
                        dados[f"{prefixo}_Usado_GB"] = Usado_GB
                        dados[f"{prefixo}_Uso_Pct"] = Uso_Pct
                        dados[f"{prefixo}_Livre_GB"] = Livre_GB
                        dados[f"{prefixo}_Livre_Pct"] = Livre_Pct
                        
                        if letra == "C":
                            dados["DiscoC_Total_GB"] = Total_GB
                            dados["DiscoC_Usado_GB"] = Usado_GB
                            dados["DiscoC_Uso_Pct"] = Uso_Pct
                            dados["DiscoC_Livre_GB"] = Livre_GB
                            dados["DiscoC_Livre_Pct"] = Livre_Pct
                    else:
                        for sufixo in ("Total_GB","Usado_GB","Uso_Pct","Livre_GB", "Livre_Pct"):
                            dados[f"{prefixo}_{sufixo}"] = "N/D"
                        if letra == "C":
                            for campo_c in ("DiscoC_Total_GB","DiscoC_Usado_GB","DiscoC_Uso_Pct","DiscoC_Livre_GB", "DiscoC_Livre_Pct"):
                                dados[campo_c] = "N/D"
            except Exception:
                pass
            
               
        # Objetivo: mostrar o tamanho "real/nominal" do SSD/HDD (ex.: 256/512/1024 GB)
        dados_disco_c_fisico = dados_disco_c or {}

        if isinstance(dados_disco_c_fisico, list):
            dados_disco_c_fisico = dados_disco_c_fisico[0] if dados_disco_c_fisico else {}

        tamanho_disco_c_fisico_bytes = 0
        try:
            tamanho_disco_c_fisico_bytes = int(dados_disco_c_fisico.get("Size") or 0)
        except Exception:
            tamanho_disco_c_fisico_bytes = 0

        if tamanho_disco_c_fisico_bytes > 0:
            tamanho_disco_c_fisico_real_gb = tamanho_disco_c_fisico_bytes / (1000 ** 3)
            dados["DiscoC_Fisico_Tamanho_Real_GB"] = round(tamanho_disco_c_fisico_real_gb, 2)

            # Tamanho nominal: escolhe o mais proximo dentre capacidades comuns
            tamanhos_nominais_comuns_gb = [
                64, 80, 96, 120, 128, 160, 180, 192,
                240, 250, 256, 320,
                480, 500, 512, 640,
                960, 1000, 1024,
                2000, 2048,
                4000, 4096
            ]

            tamanho_nominal_mais_proximo = min(
                tamanhos_nominais_comuns_gb,
                key=lambda x: abs(x - tamanho_disco_c_fisico_real_gb)
            )

            # Tolerancia de aproximacao de tamanho
            tolerancia_gb = max(6.0, float(tamanho_nominal_mais_proximo) * 0.03)

            if abs(float(tamanho_nominal_mais_proximo) - tamanho_disco_c_fisico_real_gb) <= tolerancia_gb:
                dados["DiscoC_Fisico_Tamanho_Nominal_GB"] = int(tamanho_nominal_mais_proximo)
            else:
                # fallback: arredonda para inteiro se nao encaixar nos tamanhos comuns
                dados["DiscoC_Fisico_Tamanho_Nominal_GB"] = int(round(tamanho_disco_c_fisico_real_gb, 0))

        else:
            dados["DiscoC_Fisico_Tamanho_Real_GB"] = "N/D"
            dados["DiscoC_Fisico_Tamanho_Nominal_GB"] = "N/D"

        # Modelo do disco fisico
        modelo_disco_c = str(dados_disco_c_fisico.get("Model") or "").strip()
        if not modelo_disco_c:
            modelo_disco_c = str(dados_disco_c_fisico.get("FriendlyName") or "").strip()

        dados["DiscoC_Fisico_Modelo"] = modelo_disco_c or "N/D"    
            
        # Tipos dos discos fisicos
        tipos_discos = []
        capacidade_fisica_total_bytes = 0 
        
        for disco in dados_discos:
            tipo = disco.get("MediaType", "N/D")
            tamanho = int(disco.get("Size") or 0)
            capacidade_fisica_total_bytes += tamanho 
            tamanho_GB = round(tamanho / (1024**3), 2) if tamanho else "N/D"
            tipos_discos.append(f"{tipo} ({tamanho_GB} GB)" if tamanho_GB != "N/D" else tipo)
        
        dados["Capacidade_Fisica_Total"] = round(capacidade_fisica_total_bytes / (1024**3), 2) if capacidade_fisica_total_bytes else "N/D"
        dados["Tipo_Armazenamento"] = ", ".join(tipos_discos) if tipos_discos else "N/D"


        # Rede - padroniza adaptadores em lista e escolhe o adaptador principal pelo IP ativo
        if isinstance(dados_rede, dict):
            dados_rede = [dados_rede]
        elif not isinstance(dados_rede, list):
            dados_rede = []

        if isinstance(dados_placa_rede, dict):
            dados_placa_rede = [dados_placa_rede]
        elif not isinstance(dados_placa_rede, list):
            dados_placa_rede = []

        if isinstance(dados_ip, list):
            dados_ip = dados_ip[0] if dados_ip else {}
        elif not isinstance(dados_ip, dict):
            dados_ip = {}

        ip_principal = str(dados_ip.get("IPAddress") or "").strip()
        alias_ip_principal = str(dados_ip.get("InterfaceAlias") or "").strip().lower()

        adaptador_principal = None

        # 1) Tenta encontrar correspondencia exata entre InterfaceAlias do IP e Name do adaptador
        for adaptador in dados_rede:
            nome_adaptador = str(adaptador.get("Name") or "").strip().lower()
            if alias_ip_principal and nome_adaptador == alias_ip_principal:
                adaptador_principal = adaptador
                break

        # 2) Tenta correspondencia parcial caso venha pequena diferenca no nome
        if adaptador_principal is None:
            for adaptador in dados_rede:
                nome_adaptador = str(adaptador.get("Name") or "").strip().lower()
                if alias_ip_principal and (
                    alias_ip_principal in nome_adaptador or nome_adaptador in alias_ip_principal
                ):
                    adaptador_principal = adaptador
                    break

        # 3) Fallback: usa o primeiro adaptador disponivel
        if adaptador_principal is None and dados_rede:
            adaptador_principal = dados_rede[0]

        dados["IP_Principal"] = ip_principal or "N/D"
        dados["MAC"] = (
            str(adaptador_principal.get("MacAddress") or "").strip()
            if adaptador_principal else ""
        ) or "N/D"
        dados["Velocidade_Rede"] = (
            str(adaptador_principal.get("LinkSpeed") or "").strip()
            if adaptador_principal else ""
        ) or "N/D"

        # Placa de Rede - Nome, descricao e velocidade (principal primeiro na lista)
        placa_rede = []
        placas_rede_ordenadas = []

        if adaptador_principal:
            placas_rede_ordenadas.append(adaptador_principal)

        for internet in dados_placa_rede:
            if internet is adaptador_principal:
                continue
            placas_rede_ordenadas.append(internet)

        for internet in placas_rede_ordenadas:
            nome = str(internet.get("Name") or "").strip() or "N/D"
            descricao = str(internet.get("InterfaceDescription") or "").strip() or "N/D"
            velocidade = str(internet.get("LinkSpeed") or "").strip() or "N/D"
            placa_rede.append(f"{nome} ({descricao}) - {velocidade}")

        dados["Placa_Rede"] = ", ".join(placa_rede) if placa_rede else "N/D"
        
        
    # Fim do laco da funcao coletar_dados_computador    
    except Exception as e:   
        dados["Erro"] = str(e)  
    return dados