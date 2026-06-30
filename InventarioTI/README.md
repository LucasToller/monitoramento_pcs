# Coletor integrado do Inventário TI

Este diretório faz parte do mesmo projeto e repositório do **Monitoramento de Computadores**. Não é necessário manter uma segunda pasta ou um segundo Git no servidor.

## Estrutura

```text
monitoramento_pcs/
├─ InventarioTI/
│  ├─ config/configuracoes.example.json
│  ├─ config/configuracoes.json  # local e ignorado pelo Git
│  ├─ src/python/
│  ├─ src/powershell/
│  └─ saidas/                 # criada automaticamente e ignorada pelo Git
├─ app_core/
├─ templates/
└─ run_waitress.py
```

Copie `config/configuracoes.example.json` para `config/configuracoes.json`. O arquivo real fica somente no ambiente de execução e é ignorado pelo Git, pois concentra:

- as OUs consultadas no Active Directory;
- a quantidade máxima de coletas paralelas;
- os timeouts do PowerShell;
- as subpastas de saída.

A configuração padrão usa `saidas` como caminho relativo. Portanto, planilhas, TXTs e logs de falha são criados em:

```text
monitoramento_pcs\InventarioTI\saidas
```


## Configuração segura

Na primeira instalação:

```powershell
Copy-Item .\InventarioTI\config\configuracoes.example.json .\InventarioTI\config\configuracoes.json
```

Edite apenas o arquivo `configuracoes.json` local com as OUs, domínio e eventual nome da máquina do servidor. Nunca envie esse arquivo ao repositório público. Antes de publicar, execute `scripts\verificar_arquivos_sensiveis.bat`.

## Execução pelo sistema

A tela administrativa **Inventário TI** do Monitoramento PCs executa automaticamente:

```powershell
python .\InventarioTI\src\python\main.py --automatico
```

O mesmo interpretador Python do Monitoramento PCs é utilizado por padrão. A variável `INVENTORY_TI_PROJECT_DIR` do `.env` deve permanecer vazia para usar o coletor interno.

## Execução manual para diagnóstico

A partir da raiz do Monitoramento PCs:

```powershell
.\.venv\Scripts\python.exe .\InventarioTI\src\python\main.py --automatico
```

Sem ambiente virtual:

```powershell
py .\InventarioTI\src\python\main.py --automatico
```

O modo sem `--automatico` mantém o menu original para testes pontuais:

```powershell
py .\InventarioTI\src\python\main.py
```

## Requisitos do servidor

- Windows com PowerShell;
- RSAT e módulo Active Directory;
- WinRM acessível nas máquinas-alvo;
- conta de execução com as permissões necessárias;
- dependências do `requirements.txt` principal instaladas.

Os arquivos `.ps1` integrados são lidos pelo Python e enviados ao PowerShell como blocos de código em memória. Isso evita a tentativa de executar diretamente um arquivo não assinado localizado em compartilhamento de rede e não modifica a política de execução configurada pela empresa.

O coletor utiliza `openpyxl`, que já faz parte das dependências do Monitoramento PCs. `colorama` é opcional.