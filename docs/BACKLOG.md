# Backlog - Monitoramento de Computadores

## Status

- **Feito:** implementado e validado funcionalmente.
- **Finalizado por decisão de implantação:** preparado tecnicamente, mas não ativado no ambiente atual por decisão registrada.
- **Futuro:** melhoria opcional que não bloqueia a versão em produção.

## Funcionalidades concluídas

### PC-001 — Cadastro sem senha UltraVNC
**Prioridade:** Alta  
**Status:** Feito  
A senha UltraVNC não fica salva no cadastro do computador.

### PC-002 — Host/Nome do PC e IP com método de acesso
**Prioridade:** Alta  
**Status:** Feito  
Cadastro permite acesso por Host/Nome do PC, IP ou modo automático.

### PC-003 — Monitoramento por ping e porta UltraVNC
**Prioridade:** Alta  
**Status:** Feito  
Sistema verifica periodicamente se o PC responde a uma tentativa de ping e se a porta UltraVNC está disponível. O monitoramento pode ser ativado ou desativado individualmente na edição do computador, mantendo equipamentos guardados cadastrados sem incluí-los nos ciclos automáticos. Testes e acesso individual continuam disponíveis sob demanda. Esta verificação representa o estado atual; histórico de pacotes, latência e perda fica nos itens PC-074 e PC-075.

### PC-004 — Sistema operacional no cadastro
**Prioridade:** Média  
**Status:** Feito  
Campo de sistema operacional disponível no cadastro, listagem, detalhes e exportação.

### PC-005 — Login local
**Prioridade:** Alta  
**Status:** Feito  
Sistema possui login local com usuários iniciais definidos no `.env`.

### PC-006 — Permissões por perfil
**Prioridade:** Alta  
**Status:** Feito  
Administrador tem acesso completo. Visualizador acessa somente o Wallboard e recebe computadores conforme as permissões dos grupos associados.

### PC-007 — Dashboard operacional
**Prioridade:** Alta  
**Status:** Feito  
Dashboard com cards, filtros, ordenação e ações administrativas.

### PC-008 — Filtro por setor
**Prioridade:** Alta  
**Status:** Feito  
Dashboard e Computadores filtram por setor. O Wallboard permite selecionar, pesquisar e combinar vários setores simultaneamente, inclusive nas preferências pessoais.

### PC-009 — Filtro por status
**Prioridade:** Alta  
**Status:** Feito  
Dashboard, Computadores e Wallboard filtram por status.

### PC-010 — Filtro por categoria
**Prioridade:** Alta  
**Status:** Feito  
Sistema permite filtrar Produção, Administrativo e Outro.

### PC-011 — Wallboard com filtros por URL
**Prioridade:** Alta  
**Status:** Feito  
Wallboard aceita filtros por categoria, setor, status, modo e ordenação.

### PC-012 — Wallboard compacto para 20+ PCs
**Prioridade:** Alta  
**Status:** Feito  
Wallboard compacto suporta grande volume de PCs com cards otimizados.

### PC-013 — Wallboard modo ao vivo/VNC
**Prioridade:** Alta  
**Status:** Feito 
Modo ao vivo usa noVNC/Websockify e deve ser validado no servidor final com `static/novnc/core/rfb.js` presente.

### PC-014 — Rotação controlada do Wallboard
**Prioridade:** Média  
**Status:** Feito  
Rotação só troca filtros quando a URL tiver `rotacao=1`.

### PC-015 — Testar agora
**Prioridade:** Alta  
**Status:** Feito  
Teste manual atualiza status, VNC e registra evento.

### PC-016 — Ordenação dos computadores
**Prioridade:** Média  
**Status:** Feito  
Ordenação por problemas, criticidade, A-Z, Z-A, setor, categoria, sistema e último check.

### PC-017 — Detalhes do computador
**Prioridade:** Média  
**Status:** Feito  
Tela mostra cadastro, status, eventos e dados técnicos do Inventário TI.

### PC-018 — README consolidado
**Prioridade:** Alta  
**Status:** Feito  
README concentra instalação, uso, configuração, wallboard, noVNC e operação em servidor.

### PC-019 — Importação do Inventário TI
**Prioridade:** Alta  
**Status:** Feito  
Importação manual de XLSX com prévia, confirmação e opções de atualização. A coleta automática duas vezes ao dia e a integração com o projeto Inventário TI estão planejadas no PC-076.

### PC-020 — Dados técnicos do Inventário TI
**Prioridade:** Alta  
**Status:** Feito  
Dados técnicos ficam em colunas próprias e podem ser editados pelo admin.

### PC-021 — Usuários importados do Inventário TI
**Prioridade:** Alta  
**Status:** Feito  
Usuários importados entram como `usuario_computador`, sem acesso ao sistema.

### PC-022 — Vários computadores por usuário
**Prioridade:** Alta  
**Status:** Feito  
Usuário coletivo pode ficar vinculado a vários computadores.

### PC-023 — Selecionar responsável cadastrado no computador
**Prioridade:** Média  
**Status:** Feito  
Cadastro/edição permite selecionar usuário já cadastrado e preencher responsável.

### PC-024 — Gestão de usuários
**Prioridade:** Alta  
**Status:** Feito  
Tela lista usuários do sistema e utilizadores de computador, com resumo e filtros automáticos.

### PC-025 — Visualização prática de vínculos de usuários
**Prioridade:** Média  
**Status:** Feito  
Usuários exibem quantidade e lista dos computadores vinculados.

### PC-026 — Tela de configurações
**Prioridade:** Média  
**Status:** Feito  
Tela consulta variáveis carregadas do ambiente.

### PC-027 — Auditoria de ações
**Prioridade:** Alta  
**Status:** Feito  
Eventos registram login, logout, cadastro, edição, exclusão, testes, VNC, exportações e importações.

### PC-028 — Execução com Waitress
**Prioridade:** Alta  
**Status:** Feito  
Sistema preparado para rodar com Waitress em produção.

### PC-029 — Execução automática no Windows Server
**Prioridade:** Alta  
**Status:** Feito  
A execução automática foi validada no Windows Server definitivo. A tarefa inicia o Waitress no boot, impede instâncias duplicadas, executa sem depender de uma janela interativa e mantém o projeto ativo com o ambiente virtual e a pasta local do servidor. As permissões do diretório de logs e do arquivo de bloqueio foram ajustadas e a aplicação passou a responder normalmente pela rede interna.

### PC-030 — Exportação CSV/XLSX/PDF
**Prioridade:** Média  
**Status:** Feito  
Exportações respeitam filtros e incluem dados relevantes.

### PC-031 — Modularização do backend
**Prioridade:** Alta  
**Status:** Feito  
Código separado em `app_core/`, rotas, serviços, banco, monitoramento e VNC.

### PC-032 — Responsividade mobile
**Prioridade:** Média  
**Status:** Feito  
Ajustado espaço entre cabeçalho e conteúdo nas telas comuns, sem afetar Wallboard.

### PC-033 — Backup automático do banco SQLite
**Prioridade:** Alta  
**Status:** Feito  
Criado script `scripts/backup_banco.bat` com backup seguro via `sqlite3.backup()`, pasta configurável e retenção dos últimos backups.

### PC-034 — Log de produção em arquivo único
**Prioridade:** Média  
**Status:** Feito  
Criado `logs/server.log` com `RotatingFileHandler`, configuração por `.env` e registro de inicialização, erros críticos, Waitress, CSRF e eventos técnicos.

### PC-035 — Validação final do noVNC no servidor
**Prioridade:** Alta  
**Status:** Feito  
O fluxo UltraVNC/noVNC foi validado no ambiente corporativo com Websockify, reutilização do slot conhecido, cooldown seguro entre credenciais, limpeza dos processos, conexões simultâneas e controle de sessões. O servidor mantém uma ponte por computador e encerra processos sem uso conforme as regras implementadas.

### PC-036 — Revisar firewall/portas no servidor
**Prioridade:** Alta  
**Status:** Feito  
A porta da aplicação, a faixa Websockify, o acesso do servidor às portas UltraVNC e o acesso por outros computadores da rede interna foram validados no servidor definitivo. O diagnóstico em `scripts/verificar_rede_portas.py` permanece disponível para novas instalações.

### PC-037 — Limpeza final do repositório
**Prioridade:** Média  
**Status:** Feito  
Remover documentos duplicados, logs, bancos, `.env`, pacotes `.whl` e noVNC vendorizado do Git.

### PC-038 — Relatórios de disponibilidade e estabilidade
**Prioridade:** Alta  
**Status:** Feito  
**Dependências:** PC-074 e PC-075
A tela administrativa `/relatorios/disponibilidade` calcula por período:
- disponibilidade percentual baseada no tempo efetivamente coberto por amostras;
- tempo estimado online e offline;
- quantidade de quedas observadas;
- duração média e máxima das quedas;
- perda de pacotes e latência média;
- computadores e setores mais instáveis;
- períodos sem dados de monitoramento;
- períodos com ping desativado ou computador desativado.
O cálculo não prolonga automaticamente o último estado durante intervalos excessivos sem amostras. Esses trechos são classificados como ausência de coleta e ficam fora do percentual de disponibilidade. O início do período consultado também não é tratado como início de uma queda sem uma perda registrada.
Foi criada uma trilha automática das mudanças de `ativo` e `ping_ativo` no SQLite. Bancos existentes recebem somente um marco inicial no momento da migração, sem presumir retroativamente quando uma configuração antiga foi alterada. As exportações CSV e PDF consolidam os indicadores por computador. O XLSX também inclui setores, períodos de indisponibilidade e períodos sem coleta ou monitoramento.
A tela, os cálculos, os filtros e as exportações foram validados funcionalmente na empresa. A gestão do histórico utiliza a mesma base da Qualidade do Ping e permite remover dados antigos, o período filtrado ou todo o histórico de amostras, preservando a trilha de ativação do monitoramento necessária para interpretar períodos sem coleta.

### PC-039 — Alertas emergenciais por e-mail
**Prioridade:** Alta  
**Status:** Feito  
**Etapa:** Produção validada  
**Dependência:** PC-080
Implementado o canal SMTP usando as mesmas regras, deduplicação, reenvios, horários, silenciamentos e recuperações do motor central.
O envio foi validado no relay corporativo com recebimento real de teste, abertura e recuperação. O HTML das mensagens utiliza estrutura compatível com Outlook, com resumo visual e detalhes operacionais do computador e da regra.
A solução inclui:
- configuração administrativa de host, porta, segurança `STARTTLS`, `SSL/TLS` ou relay sem criptografia;
- autenticação opcional por usuário, mantendo `SMTP_PASSWORD` somente no `.env`;
- remetente, nome de exibição, `Reply-To`, prefixo do assunto, timeout e validação do certificado;
- grupos com vários destinatários em Para e Cc;
- envio real de teste pela interface;
- fila de saída separada da transação do motor para não manter o SQLite bloqueado durante a conexão SMTP;
- registros de pendência, envio, falha, supressão, tempo de entrega e identificador da mensagem;
- disparo de abertura, alerta persistente e recuperação;
- preservação do histórico de notificações quando uma regra é excluída.
A configuração do relay e o recebimento em caixa real foram confirmados no ambiente corporativo.

### PC-040 — Alertas via Microsoft Teams
**Prioridade:** Alta
**Status:** Feito
**Etapa:** Produção validada
**Dependência:** PC-080
Implementado o canal Microsoft Teams por URL HTTPS de Workflow/Power Automate ou webhook autorizado, utilizando Adaptive Cards e sem armazenar a URL secreta no SQLite.
A solução reutiliza integralmente as regras, deduplicação, incidentes, recuperação, reenvios, horários permitidos, silenciamentos, grupos, fila e auditoria do e-mail. Cada grupo pode habilitar ou desabilitar a publicação no Teams. A tela administrativa permite configurar parâmetros não secretos, executar teste real, processar a fila e acompanhar sucesso, falha, supressão e duração das tentativas.
O modelo compacto, o transporte PowerShell/.NET, o proxy do sistema, o processamento da fila, o envio de teste e o fluxo real de notificações foram validados no ambiente corporativo.

### PC-041 — HTTPS / reverse proxy com certificado interno
**Prioridade:** Alta  
**Status:** Finalizado por decisão de implantação  
A aplicação permanece preparada para reverse proxy, `ProxyFix`, HSTS e cookies seguros. No ambiente atual, restrito à rede interna, o HTTPS não foi ativado e não bloqueia o aceite da versão. Caso o sistema seja publicado fora da rede confiável, a implantação de certificado e reverse proxy volta a ser obrigatória.

### PC-042 — Conexão SQLite por contexto Flask
**Prioridade:** Alta  
**Status:** Feito  
`get_db()` passou a reutilizar conexão por request com fechamento em `teardown_appcontext`, mantendo compatibilidade com o padrão atual `with get_db() as conn`. Fora de request, a conexão continua sendo aberta e fechada no próprio contexto.

### PC-043 — Monitoramento paralelo controlado
**Prioridade:** Alta  
**Status:** Feito  
`monitor_loop()` passou a usar `ThreadPoolExecutor` com limite configurável por `MONITOR_MAX_WORKERS`, evitando que muitos PCs façam o ciclo passar do intervalo configurado.

### PC-044 — Índices SQLite para filtros e consultas
**Prioridade:** Alta  
**Status:** Feito  
Criados índices para computadores, usuários, vínculos e eventos, melhorando filtros por categoria, setor, status, host, IP, eventos e usuários.

### PC-045 — Retenção automática de eventos
**Prioridade:** Média  
**Status:** Feito  
Adicionada limpeza automática da tabela `eventos` por idade (`EVENT_RETENTION_DAYS`) e quantidade máxima (`EVENT_RETENTION_MAX_ROWS`).

### PC-046 — SESSION_COOKIE_SECURE ausente
**Prioridade:** Alta  
**Categoria:** Segurança  
**Status:** Finalizado por decisão de implantação  
`SESSION_COOKIE_SECURE` permanece configurável pelo `.env`. No ambiente HTTP interno validado deve ficar `false`; em uma futura implantação HTTPS deve ser alterado para `true`, junto com HSTS e o reverse proxy. A decisão está documentada e não bloqueia a versão atual.

### PC-047 — Headers de segurança HTTP ausentes
**Prioridade:** Média  
**Categoria:** Segurança  
**Status:** Feito  
Implementados headers básicos: `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` e `Permissions-Policy`. CSP e HSTS ficaram configuráveis por `.env` para evitar quebra do noVNC e permitir ativação segura no deploy.

### PC-048 — Websockify: file handle de log nunca fechado
**Prioridade:** Média  
**Categoria:** Backend  
**Status:** Feito  
O arquivo de log agora é aberto somente durante o `Popen` e fechado imediatamente no processo pai. O subprocesso mantém sua própria referência até ser encerrado pelo sistema operacional.

### PC-049 — Revisão dos tratamentos genéricos de erro
**Prioridade:** Média  
**Status:** Feito  
Os fluxos críticos de inicialização, banco, Websockify, monitoramento, alertas, importação e Inventário TI possuem registro técnico e mensagens operacionais. Falhas complementares não desfazem dados já aplicados e os principais processos em segundo plano deixam estado consultável. Exceções residuais permanecem como manutenção evolutiva, sem bloquear a operação validada.

### PC-050 — Implantação final 24x7 no Windows Server
**Prioridade:** Alta  
**Status:** Feito  
**Etapa:** Produção concluída
A aplicação foi implantada no Windows Server definitivo com ambiente virtual, dependências, configuração local, banco, permissões, firewall, Waitress, logs, backups e execução contínua pelo Agendador de Tarefas. O acesso pela rede, o monitoramento, o Wallboard, o noVNC/Websockify, os alertas e a coleta automática do Inventário TI foram validados. HTTPS permanece formalmente adiado para o ambiente interno e deverá ser ativado se a aplicação for exposta fora da rede confiável.

### PC-051 — Copiar identificação e endereço do computador
**Prioridade:** Média  
**Status:** Feito  
Adicionadas ações nas telas de edição e detalhes para copiar nome de exibição, Host/Nome do PC, endereço IP e identificação completa. As ações individuais ficam posicionadas ao lado das respectivas informações e foi mantido um único botão "Copiar tudo" com visual discreto. A cópia possui confirmação visual e fallback para navegadores sem acesso moderno à área de transferência.

### PC-052 — Padronização e validação dos dados do Inventário TI
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-054
Os limites, domínios, normalizações e validações foram centralizados no backend e reutilizados pelo cadastro, edição, importação e auditoria. Novos dados passam a ter Host, IPv4, MAC, campos numéricos em GB, espaços e limites tratados de forma consistente. Os registros antigos não são alterados automaticamente.

### PC-053 — Gerenciamento de múltiplos responsáveis por computador
**Prioridade:** Alta  
**Status:** Feito  
A relação muitos-para-muitos existente em `usuario_computadores` é utilizada para representar os responsáveis de cada computador. Cadastro e edição permitem selecionar vários responsáveis, inclusive usuários do Inventário TI, administradores e visualizadores do sistema. A edição de qualquer usuário também permite selecionar seus computadores, sem remover vínculos ao converter um utilizador do Inventário em usuário do sistema. Os vínculos existentes são pré-selecionados e o responsável textual legado também é reconhecido por nome ou login quando ainda não houver vínculo. A tela de detalhes mostra todos os responsáveis atuais.

### PC-054 — Auditoria de integridade e consistência do banco
**Prioridade:** Alta  
**Status:** Feito  
Criado diagnóstico somente leitura em `scripts/auditar_banco.py`, com atalho `scripts/auditar_banco.bat`. A auditoria verifica integridade do SQLite, chaves estrangeiras, estrutura, índices, campos obrigatórios, valores fora do padrão, hosts, IPv4, portas, datas, duplicidades, limites atuais, vínculos entre usuários e computadores e referências dos eventos. O script confirma o hash do banco antes e depois, não executa correções e permite salvar relatório em texto ou JSON. A Sprint 51.2 removeu o falso positivo que tratava vínculos de administradores e visualizadores como erro, pois usuários do sistema também podem possuir computadores desde a Sprint 49.

### PC-055 — Melhorias na importação do Inventário TI
**Prioridade:** Alta  
**Status:** Feito  
A importação passou a identificar linhas duplicadas e conflitos de Host/IP, preservar dados existentes quando a planilha trouxer valores vazios, mostrar a linha original da planilha, avisos e motivos por registro, preservar usuários do sistema e atualizar somente seus vínculos, revalidar a base no momento da confirmação e gerar relatório final em CSV ou JSON.

### PC-056 — Melhorias nas exportações
**Prioridade:** Alta  
**Status:** Feito  
As exportações de computadores, usuários e eventos foram ampliadas para CSV, XLSX e PDF. A área de computadores permite selecionar colunas e usar presets; os filtros atuais são preservados. Os XLSX possuem abas de resumo, parâmetros e dados, com cabeçalhos formatados e AutoFiltro sem objetos de Tabela incompatíveis. Os PDFs exibem e repetem os títulos das colunas em todas as páginas e, desde a Sprint 51.2, distribuem a largura conforme o conteúdo e a finalidade de cada campo, evitando espaço excessivo em colunas curtas e quebras arbitrárias no meio das palavras.

### PC-057 — Grupos de acesso por setor
**Prioridade:** Alta 
**Status:** Feito
Administradores podem cadastrar grupos, selecionar categorias e setores, definir modos permitidos e filtros padrão, incluindo uma combinação de vários setores para a primeira abertura do Wallboard. Visualizadores podem participar de um ou mais grupos; categoria, setor e modo precisam ser autorizados pela mesma regra de grupo. O acesso é validado no backend do Wallboard, API de status e rotas noVNC/Websockify. Usuários sem grupo ativo ou com grupos sem permissões válidas não recebem acesso a computadores. Em múltiplos grupos, filtros padrão conflitantes não são forçados. As telas de Grupos e Usuários possuem pesquisa e filtros automáticos. Administradores e visualizadores também podem salvar preferências pessoais do Wallboard, sempre limitadas às permissões atuais do perfil. O Wallboard utiliza cabeçalho responsivo, cards com dimensões estáveis por largura de tela e preservação da proporção da imagem remota, evitando sobreposição e distorção quando poucos computadores são filtrados.

### PC-058 — Configurações operacionais editáveis
**Prioridade:** Alta  
**Status:** Feito  
A tela de Configurações permite editar parâmetros operacionais autorizados de monitoramento, Wallboard e retenção de eventos. As personalizações ficam em tabela própria no SQLite, têm prioridade sobre o `.env`, registram o administrador responsável e são aplicadas sem reiniciar o servidor. Restaurar os padrões remove as personalizações e volta a usar o `.env`. Segredos, credenciais, caminhos estruturais, proxy, segurança e portas-base permanecem somente para consulta e exigem alteração no `.env` com reinicialização. A estrutura está preparada para receber futuramente os parâmetros dos alertas emergenciais por e-mail.

### PC-059 — KPIs e gerenciamento de eventos
**Prioridade:** Média  
**Status:** Feito  
A página Eventos possui KPIs de eventos filtrados, mudanças de status, atividades VNC e ações administrativas. Foram adicionados filtros por tipo e período, seleção individual ou total dos registros exibidos e exclusão administrativa por seleção, filtros/período ou limpeza completa. Todas as exclusões exigem confirmação reforçada e geram um novo evento de auditoria. Os arquivos técnicos em `logs/` permanecem separados e protegidos pela rotação e retenção do servidor.

### PC-060 — Ordenação pelos cabeçalhos da tabela de computadores
**Prioridade:** Média  
**Status:** Feito  
Adicionada ordenação crescente e decrescente ao clicar nos cabeçalhos Nome, Host, IP, Categoria, Setor, Célula, Sistema Operacional, Criticidade, Porta, Status, Último check e Ativo. A coluna e a direção selecionadas possuem indicador visual.

### PC-061 — Seleção de setores cadastrados no computador
**Prioridade:** Média  
**Status:** Feito  
Os setores existentes são exibidos como sugestões no cadastro e na edição do computador. Continua sendo possível digitar um setor novo; espaços são normalizados e valores que diferem apenas por capitalização reutilizam a grafia já cadastrada.

### PC-062 — Padronização de vínculos e retorno com filtros
**Prioridade:** Alta  
**Status:** Feito  
A edição de usuários passou a utilizar seleção pesquisável de computadores com checkboxes, contador e etiquetas. As subtelas receberam navegação de retorno e a listagem de computadores preserva busca, filtros e ordenação ao abrir detalhes, editar ou cadastrar um computador.

### PC-063 — Navegação contextual entre Dashboard, Usuários e Computadores
**Prioridade:** Alta  
**Status:** Feito  
A listagem de usuários preserva busca e tipo ao editar, cadastrar ou abrir um computador vinculado. Detalhes e edição de computadores retornam para a tela de origem, incluindo o Dashboard com os filtros selecionados. Os retornos aceitam somente caminhos internos validados.

### PC-064 — Tipo de dispositivo
**Prioridade:** Média  
**Status:** Feito  
Adicionado o campo Tipo de dispositivo com as opções Desktop, Notebook / Laptop, Mini PC, PC industrial, Outro e Não informado. O campo está integrado ao cadastro, edição, detalhes, Dashboard, listagem, filtros, ordenação por cabeçalho, exportações, importação opcional do Inventário TI e auditoria do banco. Registros antigos permanecem como Não informado.

### PC-065 — Reaproveitamento efetivo da credencial UltraVNC conhecida
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-035
O sistema confirma e persiste o slot que autenticou com sucesso sem executar um novo teste de rede. A gravação possui tentativas curtas com `keepalive`, permanece após reiniciar o servidor e não é apagada por falhas de rede, computador offline, queda da sessão ou indisponibilidade do Websockify.
Somente recusas explícitas consecutivas podem invalidar o slot, conforme `ULTRAVNC_KNOWN_SLOT_MAX_AUTH_FAILURES`. A edição do computador preserva descobertas feitas em outra aba, e a tela de detalhes mostra situação, última validação, contador de recusas, data e motivo técnico da última falha. A senha real continua somente no `.env`.
A validação final nos equipamentos reais continua vinculada ao PC-035.

### PC-066 — Controle de sessões e abas do Wallboard
**Prioridade:** Alta  
**Status:** Feito
**Dependência:** PC-057
Cada aba do Wallboard agora possui identificador próprio, associado ao usuário, à sessão autenticada e à instância atual da página. O navegador registra modo, filtros e computadores ao vivo, enviando heartbeat periódico ao backend.
Os tokens VNC abertos pelo Wallboard ficam vinculados à aba responsável. Ao trocar filtros, fechar a página, sair da sessão ou atingir o timeout sem heartbeat, todas as referências daquela aba são liberadas. Um iframe pertencente a uma aba expirada não consegue reativar sozinho o token VNC.
Identificadores duplicados, inclusive quando um navegador clona o armazenamento de uma aba, recebem um novo identificador antes de carregar o modo ao vivo. O backend mantém também um histórico curto em memória das abas encerradas, preparando as métricas do futuro painel de capacidade.
A camada utiliza memória e trava interna, sem gravar heartbeat no SQLite. Isso evita escrita contínua no banco durante o funcionamento 24x7. Reiniciar o servidor limpa naturalmente o registro de conexões ativas.
Validado na empresa com múltiplos usuários e Wallboards simultâneos. Fechamento, heartbeat, logout e liberação das referências preservaram as demais abas ativas.

### PC-067 — Limites globais de VNC e Websockify
**Prioridade:** Alta  
**Status:** Feito
**Dependência:** PC-066
Foram adicionados limites reais no backend para:
- abas ao vivo por usuário;
- clientes VNC por usuário;
- clientes por computador;
- clientes VNC no servidor inteiro;
- proxies Websockify ativos;
- inicializações simultâneas de Websockify;
- tamanho e tempo máximo da fila de novas conexões.
As solicitações em fase de inicialização também são reservadas nas contagens, impedindo que várias requisições simultâneas ultrapassem os limites antes de o processo abrir a porta. A mesma proteção vale para Wallboards e acessos individuais.
Ao alcançar um limite, o monitoramento de status continua funcionando. O card mostra uma mensagem objetiva de capacidade temporariamente atingida, retorna resposta controlada e não inicia processos adicionais.
Os limites ficam editáveis na tela de Configurações e entram em vigor sem reiniciar o servidor. Foi criado também um snapshot interno de clientes, proxies, fila e capacidade, que servirá de base para o futuro painel do PC-070.
A validação inicial na empresa alcançou três usuários, 40 clientes VNC e 24 proxies Websockify sem falhas da API ou consumo anormal de memória. O bloqueio ocorreu porque os limites conservadores de 40 clientes e 25 proxies foram atingidos, não porque o servidor apresentou travamento.
O perfil ampliado foi validado na empresa com 45 clientes VNC de 60, 25 proxies de 40, três usuários simultâneos, aproximadamente 257,7 MB de memória e API do Wallboard em 8,17 ms. A quantidade de inicializações simultâneas, a fila e as threads do Waitress permanecem inalteradas para evitar picos.

### PC-068 — Pausa de abas ocultas e prevenção de duplicidade
**Prioridade:** Média  
**Status:** Feito  
**Dependência:** PC-066
O Wallboard passou a usar a API de visibilidade do navegador. Quando uma aba em modo ao vivo permanece oculta além do período configurado, seus iframes VNC são removidos e o backend libera imediatamente os clientes associados, mantendo somente o monitoramento de status.
Ao voltar para a aba, a sessão é retomada e as telas são carregadas novamente pelos mesmos lotes já existentes. Abas visíveis em televisores ou monitores não são pausadas. O intervalo das consultas de status também fica maior enquanto a página está em segundo plano, sem alterar o heartbeat usado para expiração e limpeza das sessões.
Foi adicionada detecção por `BroadcastChannel` para outro Wallboard ao vivo do mesmo usuário no mesmo navegador. A interface apenas avisa e oferece pausar a aba atual; não bloqueia automaticamente dois Wallboards visíveis usados intencionalmente em monitores diferentes.
Os tempos de pausa e atualização oculta, além do aviso de duplicidade, podem ser ajustados na tela Configurações sem reiniciar o servidor. A sessão pausada deixa de contar como aba ao vivo e não pode iniciar ou reativar clientes VNC até ser retomada.
Validado na empresa com abas ocultas, retomada progressiva, Wallboards duplicados e liberação dos clientes sem interromper conexões ainda utilizadas.

### PC-069 — Redução de carga das atualizações do Wallboard
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-066
A atualização da API do Wallboard passou a impedir requisições sobrepostas da mesma aba. Atualizações automáticas aguardam a chamada em andamento; atualizações forçadas cancelam a chamada anterior antes de iniciar outra. O agendamento usa `setTimeout` após a conclusão da resposta, evitando acúmulo de chamadas lentas.
Cada Wallboard recebe um atraso aleatório configurável somado ao intervalo normal. Isso distribui as consultas de vários monitores ao longo de alguns segundos, em vez de concentrá-las no mesmo instante. Abas ocultas continuam utilizando o intervalo reduzido já implementado no PC-068.
A API passou a retornar somente os campos realmente utilizados pelo Wallboard, reduzindo o tamanho da resposta. Foi adicionado cache privado de curta duração separado por usuário e filtros, sem compartilhar permissões entre usuários. Respostas possuem `ETag`; quando os dados não mudam, o navegador recebe HTTP `304` sem baixar novamente o JSON.
Foram criadas métricas em memória de quantidade de requisições, chamadas ativas, falhas, acertos do cache, respostas `304`, duração média/máxima, respostas lentas e tamanho do payload. Essas informações servirão de base para o painel do PC-070. Respostas acima do limite configurado são registradas no log.
Parâmetros editáveis adicionados:
- `WALLBOARD_REFRESH_JITTER_MS`;
- `WALLBOARD_STATUS_CACHE_SECONDS`;
- `WALLBOARD_API_SLOW_MS`.
Validado na empresa com vários Wallboards simultâneos. O bloqueio de chamadas sobrepostas, cache, `ETag`, respostas `304` e redução do payload permaneceram estáveis.

### PC-070 — Painel de utilização e capacidade
**Prioridade:** Média  
**Status:** Feito  
**Dependências:** PC-066 e PC-067
A tela de Configurações passou a possuir uma área somente de consulta, atualizada a cada dez segundos enquanto a página está visível. O painel reúne:
- Wallboards e usuários ativos;
- abas visíveis, ocultas, pausadas e expiradas recentemente;
- clientes VNC ativos e em inicialização em relação ao limite global;
- proxies Websockify ativos e reservados;
- inicializações em andamento e solicitações aguardando na fila;
- computadores e usuários com mais clientes VNC;
- threads, processos gerenciados e memória aproximada da aplicação e dos proxies;
- quantidade, duração, falhas, cache e payload da API de status;
- solicitações VNC concluídas, reutilizadas, recusadas por capacidade e encerramentos inesperados;
- falhas VNC recentes e abas encerradas recentemente;
- horário da última atualização e alertas visuais a partir de 70% de utilização.
As métricas ficam somente na memória e reiniciam junto com o servidor. O endpoint é restrito a administradores e não retorna senhas, tokens, portas internas nem identificadores de sessão.
O painel foi validado na empresa com três usuários e três Wallboards ao vivo. A medição registrou 40 clientes VNC, 24 proxies Websockify, aproximadamente 256,2 MB para aplicação e proxies e média de 16,54 ms na API do Wallboard. As contagens corresponderam aos acessos realizados.
O painel e suas contagens foram validados na empresa. O acompanhamento prolongado de CPU, rede e memória continuará como parte do PC-081, sem manter este item em aberto.

### PC-071 — Limpeza confiável de processos Websockify
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-035
A limpeza inicial passou a consultar primeiro somente os listeners TCP da faixa Websockify por `netstat`. O PowerShell fica restrito ao fallback de portas e à identificação dos PIDs encontrados, evitando a enumeração completa de processos que causava timeout.
Somente processos confirmados como `python -m websockify` executados pelo mesmo interpretador da instalação podem ser encerrados. A árvore é finalizada com `taskkill /T /F`, a faixa é consultada novamente e o resultado diferencia sucesso, limpeza parcial, timeout e falha.
A rotina possui limite total, registra mensagens curtas sem imprimir o comando PowerShell completo e nunca bloqueia a inicialização do Waitress. Portas que continuarem ocupadas são ignoradas pela reserva normal do sistema.

### PC-072 — Teste de carga e definição da capacidade segura
**Prioridade:** Alta  
**Status:** Feito  
**Dependências:** PC-067, PC-068, PC-069 e PC-070
Os perfis conservador e ampliado foram testados com múltiplos usuários, Wallboards ao vivo, clientes VNC e processos Websockify. As medições registraram respostas rápidas da API, fila de inicialização vazia e consumo de memória estável. Os limites atuais foram aceitos para a quantidade de computadores e usuários do ambiente implantado; uma nova medição será necessária somente se houver crescimento relevante de volume.

### PC-073 — Seleção de múltiplos setores no Wallboard
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-057
O Wallboard passou a utilizar um componente pesquisável com checkboxes, contador, marcação de todos os setores disponíveis, limpeza rápida e aplicação explícita da combinação.
A lista é mantida por parâmetros repetidos na URL e também nas preferências pessoais. Administradores podem combinar qualquer setor ativo; visualizadores recebem somente os setores liberados pelos grupos e todas as requisições são validadas novamente no backend.
Categoria, setor e modo continuam vinculados às regras reais dos grupos, sem criar permissões cruzadas. Página inicial, API de status, contadores, modo compacto, modo ao vivo e rotação usam a mesma seleção. Quando há setores escolhidos, a rotação mantém a combinação fixa e alterna somente os estados. Uma seleção vazia continua representando todos os setores já permitidos ao usuário.
Após a validação com vários setores, o carregamento VNC foi corrigido para respeitar de fato os lotes e limitar subprocessos Websockify iniciando ao mesmo tempo. Isso evita que a ampliação do filtro gere um pico de importações Python e timeouts falsos na abertura das portas.

### PC-074 — Coleta contínua e controlada de amostras de ping
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-043
A verificação mantém histórico de conectividade sem executar processos `ping -t` permanentes. Uma thread dedicada executa rodadas contínuas de ping, independentes do ciclo de status e VNC, enquanto os testes manuais continuam gravando amostras identificadas separadamente.
A solução deverá usar amostragem controlada pelo monitoramento, com intervalo configurável, gravando para cada tentativa:
- computador e endereço utilizado;
- data e hora;
- pacote enviado;
- resposta recebida ou perda;
- latência em milissegundos quando houver resposta;
- timeout ou motivo básico da falha;
- origem da verificação automática ou manual.
Requisitos implementados:
- coleta contínua em thread própria, com pausa padrão de dez segundos após cada rodada e sem processos `ping -t`;
- limite exclusivo padrão de três pings simultâneos, separado do monitoramento de status;
- gravação de cada rodada em uma única transação, evitando uma conexão SQLite por computador;
- nenhuma rodada é reiniciada imediatamente após uma execução demorada, preservando recursos para o Wallboard;
- ciclo de status mantido separado para não duplicar amostras;
- índices por computador, data e resultado;
- retenção padrão de três dias e limite adicional de 3,5 milhões de registros;
- limpeza rotativa horária, sem executar exclusão a cada computador;
- parâmetros editáveis na tela Configurações;
- origem automática ou manual registrada;
- detalhe do computador com resumo das últimas 24 horas e as 20 amostras mais recentes;
- chamadas internas usadas apenas para abrir o VNC não geram amostras extras.
A coleta contínua, a leitura da latência, o registro das perdas, o intervalo entre rodadas e a exclusão dos computadores com ping individual desativado foram validados na empresa com o conjunto real de computadores. O acompanhamento prolongado de crescimento do banco e recursos do servidor continuará no piloto PC-081, sem manter esta funcionalidade em aberto. Os agregados históricos e relatórios foram implementados no PC-075.

### PC-075 — Estatísticas e relatório de qualidade do ping
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-074
A tela administrativa `/relatorios/ping` permite consultar o histórico por busca textual, período, categoria, setor, computador e origem da amostra. O período é limitado a 31 dias por requisição para evitar consultas excessivas no SQLite.
Foram implementados:
- pacotes enviados, recebidos e perdidos;
- percentual de perda e disponibilidade baseada nas amostras;
- latências mínima, máxima e média;
- maior sequência de perdas;
- agrupamento de perdas consecutivas em períodos de indisponibilidade;
- identificação da primeira resposta posterior e duração até a recuperação;
- comparação entre computadores com ordenações específicas;
- linha do tempo com gráfico de latência e faixa de recebido/perdido;
- amostras recentes do computador selecionado;
- busca por computador, categoria, setor, local, endereço e detalhes de falha, com limpeza rápida dos filtros;
- exportações CSV, XLSX e PDF;
- XLSX com resumo, parâmetros, comparação, períodos de falha e até 100 mil amostras detalhadas.
A navegação, os filtros, os indicadores e as exportações foram validados funcionalmente na empresa. A tela também permite excluir amostras anteriores ao início selecionado, excluir o período filtrado ou reiniciar todo o histórico, sempre com confirmação explícita e auditoria.


### PC-076 — Coleta automática do projeto Inventário TI
**Prioridade:** Alta  
**Status:** Feito  
**Dependências:** PC-019 e PC-055
Integrar ao projeto atual o fluxo existente de coleta em PowerShell e tratamento em Python, reutilizando o serviço de importação já validado.
Requisitos:
- execução programada em um ou mais horários configuráveis por dia;
- impedir duas execuções simultâneas;
- timeout, cancelamento e recuperação após falha;
- pasta temporária e limpeza segura dos arquivos gerados;
- registro do início, fim, duração, quantidade de computadores, atualizações, avisos e erros;
- tentativa manual pelo administrador;
- histórico das últimas execuções;
- opção de usar Tarefa Agendada do Windows para disparar o coletor sem depender de uma requisição web;
- credenciais e permissões de acesso protegidas no servidor.
Implementação inicial concluída na Sprint 72.0 após análise dos dois projetos. O coletor original ganhou modo não interativo e continua responsável pela coleta via AD/WinRM e pela geração de XLSX/TXT. O Monitoramento PCs controla dias da semana, execução manual, concorrência, timeout, cancelamento, recuperação após reinicialização, histórico e aplicação automática pelo serviço de importação existente.
Na Sprint 72.1, o coletor completo foi incorporado ao mesmo repositório em `InventarioTI/`, eliminando a dependência obrigatória de uma segunda pasta no servidor. Scripts Python, PowerShell, OUs e saídas relativas agora permanecem centralizados dentro de `monitoramento_pcs`, enquanto os arquivos gerados ficam ignorados pelo Git.
Na Sprint 72.2, a execução foi adaptada à política corporativa que bloqueia arquivos PowerShell não assinados em caminhos de rede, sem alterar a política global do Windows. Os scripts passam a ser carregados como `ScriptBlock` em memória. A tela agora aceita quantidade dinâmica de horários, permite ativar somente os necessários e acompanha a coleta em tempo real por computador, com progresso total, sucessos, falhas e pendências.
A execução manual, o agendamento interno, a coleta via AD/WinRM, o acompanhamento em tempo real e a atualização automática dos dados foram validados no ambiente corporativo. O disparador externo pelo Agendador de Tarefas do Windows permanece apenas como alternativa opcional, pois o agendador interno já atende ao fluxo 24x7.
Na Sprint 73.0, o histórico passou a permitir exclusão seletiva ou limpeza total, sempre bloqueando execuções ainda ativas e preservando os arquivos técnicos gerados pelo coletor.

### PC-077 — Política de atualização e validação do Inventário TI
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-076
Separar claramente os campos que podem ser atualizados automaticamente daqueles que precisam de validação da TI.
Atualização técnica automática sugerida:
- sistema operacional e versão;
- fabricante, modelo, série e MAC;
- processador, placa de vídeo e monitores;
- memória instalada;
- armazenamento total, livre e tipo;
- usuário logado;
- último boot, tempo ligado e tempo de inicialização;
- dados de rede coletados pelo inventário.
Validação administrativa sugerida:
- responsável e vínculos de responsáveis;
- nome de exibição;
- categoria e setor;
- célula/local;
- criticidade;
- ativo ou desativado;
- observações manuais.
A interface mostra valor atual, valor proposto, origem, data da coleta e permite aprovar ou rejeitar alterações selecionadas em lote. Dados técnicos continuam automáticos; nome, responsável e vínculos passam obrigatoriamente pela fila de aprovação. Categoria, setor, célula, criticidade, situação e observações também são reconhecidos como propostas caso uma versão futura da planilha os forneça. Toda decisão registra responsável, data e evento de auditoria.

### PC-078 — Regras de saúde técnica a partir do Inventário TI
**Prioridade:** Alta  
**Status:** Feito  
**Dependências:** PC-076 e PC-077
Transformar os dados técnicos em diagnósticos acionáveis.
Regras iniciais configuráveis:
- pouco espaço livre em disco por GB e percentual;
- memória instalada abaixo do mínimo esperado;
- uso ou memória disponível insuficiente, caso o coletor seja ampliado para capturar esses dados;
- tempo de inicialização acima do limite;
- computador ligado por tempo excessivo sem reinicialização;
- inventário desatualizado;
- sistema operacional ou versão fora do padrão;
- disco, rede ou dados técnicos ausentes.
Cada ocorrência possui severidade configurável, explicação, valor encontrado, limite aplicado, primeira e última detecção, resolução automática ou manual e vínculo com a execução que a detectou. A avaliação ocorre após cada coleta automática, após importações manuais e sob demanda. As regras não alteram criticidade, setor ou responsável.

### PC-079 — Painel de saúde técnica e qualidade do inventário
**Prioridade:** Média  
**Status:** Feito  
**Dependência:** PC-078
Criar uma área para transformar as regras técnicas em visão operacional:
- computadores com pouco armazenamento;
- memória abaixo do padrão;
- inicialização lenta;
- muito tempo ligado;
- inventário atrasado ou com coleta falhando;
- alterações administrativas aguardando aprovação;
- problemas por setor, categoria e criticidade;
- evolução e resolução dos alertas;
- acesso rápido ao detalhe do computador;
- exportação dos resultados filtrados.
O painel foi implementado com filtros automáticos, cards de acesso rápido, visão por setor/categoria/criticidade, evolução de 14 dias, falhas recentes de coleta, resolução em lote, links para os computadores e exportações CSV/XLSX.

### PC-080 — Motor central de alertas e recuperação
**Prioridade:** Alta  
**Status:** Feito  
**Dependência:** PC-038
Criada uma única estrutura para decidir quando um problema gera alerta, independentemente do canal usado.
O motor possui:
- regras por tipo de problema, criticidade, categoria, setor e grupo de destinatários;
- quantidade mínima de falhas e tempo mínimo de duração;
- janela de observação por regra;
- deduplicação por regra, computador e tipo de problema;
- intervalo entre reenvios;
- dias e horário permitidos, inclusive janelas que atravessam a meia-noite;
- janela de manutenção e silenciamento temporário global ou por regra, computador, categoria e setor;
- mensagem e registro de recuperação;
- histórico preparado para tentativas, sucessos, falhas e supressões por canal;
- teste manual seguro de cada regra sem criar incidente real;
- proteção contra amostras desatualizadas, preservando o estado quando a coleta estiver interrompida;
- retenção automática do histórico de alertas;
- execução automática em thread própria e execução manual pelo administrador.
Foram criadas três regras iniciais: computador crítico offline, perda de pacotes elevada e latência elevada. Somente a regra de computador crítico offline começa ativa; as demais permanecem desativadas para calibração no ambiente real. As notificações continuam registradas internamente e o canal de e-mail do PC-039 já utiliza o mesmo motor, a mesma fila e o mesmo histórico, sem lógica paralela. O Teams utiliza o mesmo motor e a mesma fila do e-mail. As regras técnicas do Inventário TI também foram conectadas à estrutura central de ocorrências e saúde.

### PC-081 — Implantação piloto 24x7 no Windows Server
**Prioridade:** Alta  
**Status:** Feito  
**Etapa:** Homologação concluída  
**Dependências:** PC-065, PC-066, PC-067, PC-068, PC-069, PC-070, PC-071 e PC-073
O piloto foi executado no Windows Server definitivo com pasta local, ambiente virtual, `.env`, banco, permissões, Waitress e tarefa agendada. Foram validados a execução automática, o acesso pela rede, o monitoramento contínuo, o Inventário TI agendado, os alertas, o controle de instância e a recuperação após reinicialização do processo. Os scripts de diagnóstico, backup e saúde permanecem disponíveis para manutenção.

### PC-082 — Sanitização para publicação pública
**Prioridade:** Alta  
**Status:** Feito  
A configuração real do Active Directory deixou de ser versionada e ganhou um arquivo de exemplo genérico. Referências à empresa, unidade, domínio, máquinas e identidade visual foram removidas da árvore pública. O projeto passou a incluir verificador automatizado de arquivos e padrões sensíveis, guia para criação de um repositório novo sem histórico anterior e regras adicionais no `.gitignore`.

## Ordem de implementação concluída

### Fase 1 — Confiabilidade do acesso e uso simultâneo

1. PC-066 — Controle de sessões e abas. **Feito**
2. PC-067 — Limites globais de VNC e Websockify. **Feito**
3. PC-068 — Pausa de abas ocultas e duplicadas. **Feito**
4. PC-069 — Redução de carga das atualizações. **Feito**
5. PC-070 — Painel de utilização e capacidade. **Feito**
6. PC-081 — Implantação piloto 24x7 para homologação. **Feito**
7. PC-072 — Teste de carga e definição dos limites seguros no servidor. **Feito**

### Fase 2 — Histórico de rede, relatórios e alertas

11. PC-074 — Coleta controlada de amostras de ping. **Feito**
12. PC-075 — Estatísticas de pacotes e latência. **Feito**
13. PC-038 — Relatórios de disponibilidade e estabilidade. **Feito**
14. PC-080 — Motor central de alertas. **Feito**
15. PC-039 — Canal de e-mail. **Feito e validado**
16. PC-040 — Canal Microsoft Teams. **Feito**

### Fase 3 — Inventário automático e saúde técnica

17. PC-076 — Coleta automática do Inventário TI. **Feito**
18. PC-077 — Política de atualização e aprovação. **Feito**
19. PC-078 — Regras de saúde técnica. **Feito**
20. PC-079 — Painel de saúde técnica e qualidade do inventário. **Feito**

### Fase 4 — Estabilização e implantação definitiva

21. PC-049 — Revisão final dos tratamentos de erro. **Feito**
22. PC-029 — Inicialização automática no servidor. **Feito**
23. PC-036 — Firewall e portas. **Feito**
24. PC-041 e PC-046 — HTTPS, proxy e cookies seguros. **Finalizados por decisão de implantação**
25. PC-050 — Implantação e aceite final 24x7. **Feito**

## Decisões de arquitetura registradas

- Não salvar senhas UltraVNC em texto aberto no SQLite; salvar apenas a referência ao slot protegido no `.env`.
- Não executar um `ping -t` permanente por computador. Usar amostras controladas e agregadas para evitar centenas de processos e consumo excessivo no servidor.
- Não permitir que limites de VNC dependam apenas do JavaScript do navegador; o backend deve ser a autoridade.
- Não atualizar automaticamente responsável, setor, categoria, criticidade ou estado ativo com base no inventário sem aprovação da TI.
- Não criar lógicas separadas para e-mail e Teams; ambos devem utilizar o mesmo motor de alertas.
- A implantação definitiva foi autorizada somente após definir e testar a capacidade segura do Wallboard ao vivo.