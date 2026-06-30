# Publicação segura do projeto

Este projeto foi preparado para publicação sem depender de dados reais do ambiente corporativo.

## Arquivos locais que nunca devem ser publicados

- `.env`;
- `InventarioTI/config/configuracoes.json`;
- `database/`, `logs/`, `backups/`, `imports/` e `InventarioTI/saidas/`;
- planilhas, documentos internos, bundles Git e pacotes offline;
- chaves, webhooks, credenciais SMTP, senhas VNC, nomes reais de máquinas, OUs, domínios e caminhos de rede.

## Preparação do Inventário TI

Após clonar o projeto, crie a configuração local:

```powershell
Copy-Item .\InventarioTI\config\configuracoes.example.json .\InventarioTI\config\configuracoes.json
```

Edite apenas `configuracoes.json`. O arquivo é ignorado pelo Git.

## Verificação antes do commit

Execute:

```bat
scripts\verificar_arquivos_sensiveis.bat
```

O verificador analisa os arquivos rastreados pelo Git e reprova configurações reais, bancos, logs, backups, saídas, documentos internos, webhooks, credenciais atribuídas, distinguished names, contas de domínio e caminhos UNC.

## Criação de um novo repositório público

Quando um repositório anterior já recebeu dados internos, não reaproveite a pasta `.git`. Crie uma cópia limpa da árvore atual:

```powershell
robocopy C:\caminho\monitoramento_pcs C:\caminho\monitoramento_pcs_publico /E /XD .git .venv database logs backups imports git_backups InventarioTI\saidas /XF .env configuracoes.json *.db *.log *.bundle *.docx *.xlsx
cd C:\caminho\monitoramento_pcs_publico
git init
git branch -M main
git add .
py scripts\verificar_arquivos_sensiveis.py
git commit -m "chore: publicar versão sanitizada do projeto"
```

Revise o resultado de `git status` e `git ls-files` antes do primeiro push.

## Ambiente de produção

A sanitização do repositório não exige substituir a configuração real do servidor. O arquivo local `InventarioTI/config/configuracoes.json` e o `.env` continuam no servidor, apenas deixam de ser rastreados pelo Git.
