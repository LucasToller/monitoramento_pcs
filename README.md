<p align="center">
  <img src="./static/img/logo_monitoramento.svg" alt="Monitoramento de Computadores" width="105">
</p>

<h1 align="center">Monitoramento de Computadores</h1>

<p align="center">
  Plataforma web para monitoramento, inventário, disponibilidade, acesso remoto e manutenção preventiva de computadores.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/Flask-3.0.3-000000?logo=flask&logoColor=white" alt="Flask 3.0.3">
  <img src="https://img.shields.io/badge/Waitress-3.0.2-2F4F4F" alt="Waitress 3.0.2">
  <img src="https://img.shields.io/badge/SQLite-Banco_de_dados-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/Windows-Server-0078D4?logo=windows&logoColor=white" alt="Windows Server">
  <img src="https://img.shields.io/badge/Licenca-MIT-2EA44F" alt="Licença MIT">
</p>

---

## Sobre o projeto

O **Monitoramento de Computadores** centraliza em uma única aplicação web o acompanhamento de estações administrativas, computadores industriais e outros equipamentos conectados à rede.

O sistema foi desenvolvido para apoiar a rotina de TI com:

- monitoramento contínuo de disponibilidade;
- histórico de qualidade da conexão;
- inventário automático de hardware e software;
- Wallboard operacional;
- acesso remoto pelo navegador;
- alertas e registro de incidentes;
- identificação preventiva de problemas técnicos;
- execução contínua em Windows Server.

> **Uso recomendado:** rede interna. A exposição direta à internet exige HTTPS, reverse proxy e revisão das configurações de segurança.

## Funcionalidades

### Monitoramento

- Verificação contínua por ping.
- Teste de disponibilidade da porta UltraVNC.
- Estados online, offline e VNC indisponível.
- Monitoramento ativado ou desativado por computador.
- Histórico de latência e perda de pacotes.
- Controle de falhas consecutivas.
- Identificação de quedas e períodos sem coleta.
- Atualização automática do Dashboard e do Wallboard.

### Dashboard e relatórios

- Indicadores operacionais.
- Filtros por categoria, setor, célula, criticidade e status.
- Pesquisa sem diferença entre letras maiúsculas, minúsculas e acentos.
- Relatório de qualidade do ping.
- Relatório de disponibilidade e estabilidade.
- Histórico de eventos e auditoria.
- Exportações em CSV, XLSX e PDF.

### Wallboard

- Modo compacto para TVs e monitores.
- Modo ao vivo com noVNC.
- Seleção de múltiplos setores.
- Preferências individuais por usuário.
- Rotação opcional de filtros.
- Carregamento progressivo das conexões remotas.
- Pausa de abas ocultas.
- Detecção de Wallboards duplicados.
- Limites de conexões, abas e processos Websockify.
- Painel de capacidade e utilização do servidor.

### Inventário TI

- Consulta de computadores no Active Directory.
- Coleta remota por PowerShell e WinRM.
- Execução manual ou agendada.
- Vários horários configuráveis por dia.
- Seleção dos dias da semana.
- Acompanhamento em tempo real por computador.
- Cancelamento de execução.
- Histórico com exclusão seletiva ou completa.
- Geração de planilha consolidada.
- Geração de arquivos individuais por computador.
- Importação automática dos dados técnicos.
- Importação manual de planilhas com pré-visualização.
- Proteção contra conflitos de Host e IP.

### Governança do inventário

- Aprovação ou rejeição de alterações administrativas.
- Comparação entre valor atual e valor coletado.
- Aprovação em lote.
- Proteção contra propostas antigas.
- Preservação de alterações manuais mais recentes.
- Histórico das decisões realizadas.

### Saúde técnica

- Regras configuráveis por severidade.
- Detecção de armazenamento baixo.
- Identificação de memória RAM insuficiente.
- Detecção de inicialização lenta.
- Controle de tempo excessivo ligado.
- Identificação de inventário desatualizado.
- Verificação de sistema operacional fora do padrão.
- Detecção de dados técnicos ausentes.
- Resolução de ocorrências em lote.
- Indicadores por setor, categoria e criticidade.

### Alertas

- Motor central de alertas.
- Regras por evento e severidade.
- Deduplicação de notificações.
- Recuperação automática de incidentes.
- Reenvio configurável.
- Horários permitidos.
- Silenciamentos temporários.
- Histórico auditável.
- Integração opcional com e-mail SMTP.
- Integração opcional com Microsoft Teams.

### Usuários e permissões

- Perfil `admin` com acesso completo.
- Perfil `visualizador` com acesso controlado ao Wallboard.
- Grupos por categoria e setor.
- Permissões separadas para modo compacto e modo ao vivo.
- Associação de vários grupos ao mesmo usuário.
- Vários usuários vinculados ao mesmo computador.
- Vários computadores vinculados ao mesmo usuário.
- Troca de senha.
- Exigência de alteração de senha no próximo login.
- Auditoria das principais ações administrativas.

## Arquitetura resumida

```text
Computadores monitorados
        │
        ├── Ping e teste TCP ────────────────┐
        │                                     │
Active Directory + WinRM                      │
        │                                     │
        └── Coletor do Inventário TI ─────────┤
                                              ▼
                                   Aplicação Flask
                                              │
                 ┌────────────────────────────┼─────────────────────────┐
                 ▼                            ▼                         ▼
             SQLite                    Dashboard/Relatórios       Motor de alertas
                 │                            │                         │
                 └────────────────────────────┼─────────────────────────┘
                                              ▼
                                   Wallboard + noVNC
                                              │
                                          Websockify
                                              │
                                          UltraVNC
```

## Tecnologias

| Área | Tecnologias |
|---|---|
| Backend | Python, Flask e Waitress |
| Banco de dados | SQLite |
| Frontend | HTML, CSS e JavaScript |
| Inventário | PowerShell, Active Directory e WinRM |
| Acesso remoto | UltraVNC, noVNC e Websockify |
| Planilhas | openpyxl |
| Relatórios PDF | ReportLab |
| Produção | Windows Server e Agendador de Tarefas |

## Estrutura principal

```text
monitoramento_pcs/
├── app.py
├── run_waitress.py
├── iniciar_servidor.bat
├── requirements.txt
├── .env.example
├── app_core/
│   ├── routes/
│   ├── services/
│   ├── database.py
│   ├── monitoring.py
│   ├── inventory_automation.py
│   ├── inventory_governance.py
│   ├── inventory_health.py
│   ├── alert_engine.py
│   └── vnc_service.py
├── InventarioTI/
│   ├── config/
│   │   └── configuracoes.example.json
│   └── src/
│       ├── python/
│       └── powershell/
├── database/
├── docs/
├── imports/
├── logs/
├── scripts/
├── static/
└── templates/
```

## Requisitos

### Aplicação principal

- Windows 10, Windows 11 ou Windows Server.
- Python 3.11 ou superior.
- Permissão de leitura e escrita na pasta do projeto.
- Porta HTTP liberada no firewall.

### Inventário automático

- PowerShell.
- RSAT e módulo do Active Directory.
- WinRM configurado nos computadores.
- Conta com permissão para consultar o AD e executar comandos remotos.

### Acesso remoto

- UltraVNC Server instalado nos computadores.
- Porta VNC acessível pelo servidor.
- noVNC instalado em `static/novnc/`.
- Credenciais UltraVNC configuradas somente no `.env`.

O inventário automático e o acesso remoto são módulos opcionais. O monitoramento por ping funciona sem eles.

## Instalação

### 1. Clone o repositório

```powershell
git clone <URL_DO_REPOSITORIO>
cd monitoramento_pcs
```

### 2. Crie o ambiente virtual

```powershell
py -3.11 -m venv .venv
```

### 3. Instale as dependências

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Para instalação offline:

```powershell
.\.venv\Scripts\python.exe -m pip install `
  --no-index `
  --find-links=pacotes `
  -r requirements.txt
```

### 4. Crie o arquivo `.env`

```powershell
Copy-Item .env.example .env
```

Revise pelo menos:

```env
APP_HOST=0.0.0.0
APP_PORT=8000
PUBLIC_SERVER_HOST=IP_OU_DNS_DO_SERVIDOR

SECRET_KEY=SUBSTITUA_POR_UMA_CHAVE_FORTE

INITIAL_ADMIN_USER=admin
INITIAL_ADMIN_PASSWORD=SUBSTITUA_POR_UMA_SENHA_FORTE

CHECK_INTERVAL_SECONDS=30
PING_TIMEOUT_MS=1000
TCP_TIMEOUT_SECONDS=1.5
```

Gere uma chave segura:

```powershell
py -c "import secrets; print(secrets.token_hex(32))"
```

O arquivo `.env` contém dados locais e não deve ser versionado.

### 5. Configure o Inventário TI

Crie o arquivo local a partir do exemplo:

```powershell
Copy-Item `
  .\InventarioTI\config\configuracoes.example.json `
  .\InventarioTI\config\configuracoes.json
```

Edite `configuracoes.json` e informe:

- Unidades Organizacionais do Active Directory;
- identificação da máquina local, quando necessária;
- quantidade de execuções paralelas;
- timeouts da coleta.

O arquivo real é ignorado pelo Git.

### 6. Instale o noVNC, quando necessário

Copie a distribuição do noVNC para:

```text
static/novnc/
```

Estrutura mínima esperada:

```text
static/novnc/core/rfb.js
static/novnc/app/
static/novnc/vendor/
```

O noVNC não é instalado pelo `pip` e não é versionado neste repositório.

## Execução

### Execução manual com Waitress

```powershell
.\.venv\Scripts\python.exe -u .\run_waitress.py
```

Ou:

```powershell
.\iniciar_servidor.bat manual
```

Acesse utilizando o host e a porta configurados no `.env`:

```text
http://IP_OU_DNS_DO_SERVIDOR:8000
```

### Verificação de saúde

Endpoints disponíveis:

```text
/health/live
/health/ready
```

Teste local:

```powershell
Invoke-WebRequest `
  -Uri "http://127.0.0.1:8000/health/ready" `
  -UseBasicParsing
```

## Execução 24x7 no Windows Server

Mantenha o projeto em uma pasta local fixa, por exemplo:

```text
C:\monitoramento_pcs
```

Evite executar o banco, os logs ou o ambiente virtual em uma unidade de rede.

Valide o ambiente:

```powershell
.\scripts\verificar_piloto_24x7.bat
```

Crie as tarefas do Windows executando como administrador:

```powershell
.\scripts\criar_tarefa_windows.bat
```

Para remover as tarefas:

```powershell
.\scripts\remover_tarefa_windows.bat
```

A tarefa principal deve:

- iniciar junto com o Windows;
- executar com privilégios elevados;
- impedir uma segunda instância;
- permanecer sem limite de duração;
- reiniciar automaticamente após falha.

Quando executada sem usuário conectado, nenhuma janela de terminal é exibida. Confirme o funcionamento pelo navegador, pela porta configurada ou pelo endpoint `/health/ready`.

## Rotas principais

| Rota | Finalidade |
|---|---|
| `/` | Dashboard |
| `/computadores` | Computadores, filtros e exportações |
| `/usuarios` | Usuários e vínculos |
| `/grupos` | Grupos e permissões |
| `/wallboard` | Wallboard compacto ou ao vivo |
| `/relatorios/ping` | Qualidade do ping |
| `/relatorios/disponibilidade` | Disponibilidade e estabilidade |
| `/alertas` | Regras, canais e histórico |
| `/inventario` | Coletas e agendamentos |
| `/inventario/aprovacoes` | Aprovação de alterações |
| `/inventario/saude` | Saúde técnica |
| `/eventos` | Eventos e auditoria |
| `/configuracoes` | Configurações operacionais |

As rotas administrativas exigem autenticação e permissão adequada.

## Banco de dados e backups

O banco SQLite e suas migrações são criados automaticamente no primeiro início.

Backup manual:

```powershell
.\scripts\backup_banco.bat
```

Auditoria de integridade:

```powershell
.\scripts\auditar_banco.bat
```

Recomendações:

- mantenha o banco em disco local;
- utilize o script de backup;
- teste a restauração periodicamente;
- não versione arquivos SQLite.

## Segurança

O sistema inclui:

- proteção CSRF;
- limitação de tentativas no login;
- hash de senhas;
- validação da chave secreta;
- controle de sessões;
- headers HTTP de segurança;
- auditoria administrativa;
- bloqueio de múltiplas instâncias;
- validação e normalização de dados.

Para rede interna sem HTTPS:

```env
SESSION_COOKIE_SECURE=false
SECURITY_HSTS_ENABLED=false
USE_PROXY_FIX=false
PREFERRED_URL_SCHEME=http
```

Atrás de HTTPS e reverse proxy:

```env
SESSION_COOKIE_SECURE=true
SECURITY_HSTS_ENABLED=true
USE_PROXY_FIX=true
PREFERRED_URL_SCHEME=https
```

Não exponha a aplicação diretamente à internet utilizando somente a configuração padrão.

## Publicação segura

Antes de publicar ou enviar o projeto:

```powershell
.\.venv\Scripts\python.exe .\scripts\verificar_arquivos_sensiveis.py
```

Resultado esperado:

```text
OK: arquivos versionados verificados; nenhum dado sensível conhecido foi encontrado.
```

Nunca versione:

```text
.env
.venv/
database/*.db
logs/
imports/
backups/
git_backups/
InventarioTI/config/configuracoes.json
InventarioTI/saidas/
pacotes/
static/novnc/
*.bundle
```

Consulte também [`docs/PUBLICACAO_SEGURA.md`](docs/PUBLICACAO_SEGURA.md).

## Scripts úteis

| Script | Finalidade |
|---|---|
| `iniciar_servidor.bat` | Inicia o servidor |
| `scripts/criar_tarefa_windows.bat` | Cria as tarefas do Windows |
| `scripts/remover_tarefa_windows.bat` | Remove as tarefas |
| `scripts/backup_banco.bat` | Cria backup do SQLite |
| `scripts/auditar_banco.bat` | Verifica a integridade do banco |
| `scripts/verificar_rede_portas.bat` | Diagnostica rede e portas |
| `scripts/verificar_saude_servidor.bat` | Valida a prontidão do servidor |
| `scripts/verificar_piloto_24x7.bat` | Verifica os requisitos da implantação |
| `scripts/limpar_websockify.bat` | Limpa processos Websockify órfãos |
| `scripts/verificar_arquivos_sensiveis.bat` | Procura arquivos e dados sensíveis |

## Documentação

- [`docs/BACKLOG.md`](docs/BACKLOG.md) — requisitos e melhorias.
- [`docs/CHANGELOG.md`](docs/CHANGELOG.md) — histórico das Sprints.
- [`docs/PILOTO_24X7.md`](docs/PILOTO_24X7.md) — implantação no Windows Server.
- [`docs/PUBLICACAO_SEGURA.md`](docs/PUBLICACAO_SEGURA.md) — orientações para publicação.

## Limitações

- O projeto foi desenvolvido prioritariamente para Windows.
- Active Directory, WinRM, UltraVNC e Teams dependem da infraestrutura local.
- O noVNC deve ser instalado separadamente.
- O SQLite atende ao escopo atual; ambientes maiores podem exigir outro banco.
- A precisão dos alertas preventivos depende da frequência e qualidade das coletas.
- A configuração padrão não é destinada à exposição direta na internet.

## Status

O escopo principal está implementado e validado para execução contínua em Windows Server:

- monitoramento e relatórios;
- Dashboard e Wallboard;
- acesso remoto;
- inventário automático;
- governança de alterações;
- saúde técnica;
- alertas;
- backups;
- execução 24x7.

Possíveis evoluções incluem autenticação corporativa, banco de dados externo, novos canais de notificação e análises históricas avançadas.

## Licença

Distribuído sob a licença MIT. Consulte o arquivo [`LICENSE`](LICENSE).

## Autor

**Lucas Toller Gutmann**

Projeto desenvolvido como solução de monitoramento, inventário e manutenção preventiva de computadores em ambiente corporativo.