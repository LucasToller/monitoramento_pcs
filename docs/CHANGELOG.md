# Changelog - Monitoramento de Computadores


## Sprint 74.0 - Sanitização pública e encerramento da implantação

- Validada a implantação 24x7 no Windows Server com Waitress, ambiente virtual, tarefa agendada, acesso pela rede e execução automática sem usuário conectado.
- Finalizados no backlog os itens de infraestrutura, capacidade, piloto, revisão operacional e implantação definitiva; HTTPS permanece formalmente adiado para o ambiente interno.
- Removida do versionamento a configuração real do Active Directory; criado `InventarioTI/config/configuracoes.example.json` com valores genéricos.
- Adicionadas regras ao `.gitignore` para configuração interna do inventário, documentos locais e bundles Git.
- Removidas referências públicas à empresa, unidade, domínio, máquinas e caminhos corporativos nos módulos do coletor.
- Substituída a identidade visual corporativa por arquivos SVG genéricos do Monitoramento de Computadores.
- Criado verificador automatizado de arquivos e padrões sensíveis antes de commits públicos.
- Criado guia para gerar um novo repositório sem reutilizar o histórico Git que já recebeu dados internos.
- Corrigidos os exemplos de credenciais iniciais do README para não sugerirem senhas rejeitadas pela própria política de segurança.


## Sprint 73.0 - Governança do inventário e saúde técnica

- Validada no ambiente corporativo a coleta automática do Inventário TI, incluindo execução agendada e atualização dos dados no Monitoramento PCs.
- Adicionada limpeza do histórico de execuções por seleção ou de todos os registros finalizados; execuções em andamento permanecem protegidas e os arquivos XLSX/TXT não são apagados.
- Criada fila de aprovação para alterações administrativas detectadas pelo inventário, separando atualização técnica automática de nome, responsável e vínculos de usuários.
- A tela de aprovações apresenta valor atual, valor proposto, origem, execução, data da coleta e permite aprovar ou rejeitar vários itens em lote com auditoria completa.
- Criadas regras configuráveis de saúde técnica para pouco espaço em disco, memória baixa, inicialização lenta, tempo ligado excessivo, inventário atrasado, sistema operacional fora do padrão e dados técnicos ausentes.
- Cada ocorrência registra severidade, explicação, valor encontrado, limite, primeira e última detecção, resolução e execução de origem.
- A avaliação de saúde passa a ocorrer após coletas automáticas, importações manuais, alteração das regras e reavaliação sob demanda.
- Criado painel de saúde técnica com cards operacionais, filtros por computador/regra/severidade/categoria/setor/criticidade, resolução em lote, visão por setor e categoria, evolução de 14 dias e falhas recentes de coleta.
- Adicionadas exportações CSV e XLSX dos resultados filtrados do painel de saúde.
- Criadas migrações automáticas para propostas administrativas, configuração das regras e ocorrências de saúde sem substituir o banco existente.
- Falhas nas etapas complementares de aprovação ou saúde não invalidam uma importação técnica já aplicada; a execução fica como parcial, com mensagem operacional e detalhe no log.


## Sprint 72.2 - Coleta compatível com política corporativa e progresso em tempo real

- Corrigida a execução dos scripts PowerShell em ambientes onde a política corporativa exige assinatura digital de arquivos `.ps1` armazenados em rede.
- Os scripts integrados agora são lidos pelo Python e executados como `ScriptBlock` em memória, mantendo `ExecutionPolicy Bypass` apenas no processo filho e sem alterar a política global do Windows.
- O mesmo tratamento foi aplicado à listagem de computadores no Active Directory, à coleta local/remota via WinRM e à consulta do nome completo do usuário.
- O agendamento deixou de ser limitado a dois horários: a tela inicia com três linhas e permite ativar somente as necessárias, remover linhas ou adicionar novos horários.
- Adicionada persistência compatível com bancos existentes por meio de `horarios_json`, mantendo os campos antigos apenas para migração.
- Criado acompanhamento em tempo real com quantidade concluída/total, percentual, sucessos, falhas, pendentes e situação individual de cada computador.
- Criada a tabela `inventario_execucao_itens` para registrar computadores pendentes, em coleta, concluídos ou com falha em cada execução.
- O processo do coletor passou a emitir eventos estruturados e sem buffer, permitindo atualização da tela a cada dois segundos sem aguardar o término da planilha.


## Sprint 72.1 - Coletor do Inventário TI incorporado ao projeto

- O código completo necessário para a coleta via Active Directory, WinRM e PowerShell passa a fazer parte do mesmo repositório do Monitoramento PCs, dentro de `InventarioTI/`.
- Removida a dependência obrigatória de uma segunda pasta externa; quando `INVENTORY_TI_PROJECT_DIR` estiver vazio, o sistema utiliza automaticamente o coletor interno.
- As saídas passam a ser gravadas por padrão em `InventarioTI/saidas/`, usando caminho relativo ao próprio projeto.
- Adicionados ao Git os módulos Python, scripts PowerShell e a configuração das OUs necessários para a execução real.
- A pasta de saídas do coletor foi adicionada ao `.gitignore`, evitando versionar planilhas, TXTs e logs gerados.
- A tela administrativa agora identifica o componente como coletor integrado, sem orientar configuração obrigatória no `.env`.

## Sprint 72.0 - Base da coleta automática do Inventário TI

- Criada a tela administrativa **Inventário TI** com estado da integração, execução manual, configuração de dois horários diários, seleção dos dias da semana e histórico das últimas execuções.
- Adicionado agendador interno compatível com Flask e Waitress, iniciado junto com o servidor e protegido contra duas coletas simultâneas.
- A execução ocorre em segundo plano e permite solicitar cancelamento; timeout e reinicialização do servidor deixam o histórico em estado explícito, sem manter registros indefinidamente como em execução.
- O Monitoramento PCs passa a chamar o projeto Inventário TI em modo não interativo, preservando a geração original de XLSX, TXT e log de falhas.
- Após a coleta, a planilha gerada é processada pelo mesmo serviço de importação manual já validado, mantendo prevenção de duplicidade, validações e preservação de campos vazios.
- Campos técnicos e IP podem ser atualizados automaticamente; nome de exibição, responsável e usuários importados permanecem desativados por padrão por serem informações administrativas.
- Criadas migrações automáticas para configuração e histórico das execuções, sem substituir o banco existente.
- Adicionadas variáveis `INVENTORY_TI_*` ao `.env.example`; caminhos e permissões continuam fora do banco.

## Sprint 71.7 - Busca normalizada e estável

- Corrigido o campo de busca das telas Qualidade do Ping e Disponibilidade para não recarregar durante a composição de caracteres acentuados nem ao digitar o espaço entre palavras.
- O foco e a posição do cursor são restaurados após a filtragem automática, permitindo continuar a digitação normalmente.
- As buscas passam a ignorar acentos, diferenças entre maiúsculas e minúsculas e espaços duplicados; `célula`, `celula` e `CÉLULA` produzem o mesmo resultado.
- Termos separados podem corresponder a campos diferentes do mesmo registro, permitindo buscas como `cinto 030`, `produção célula` ou `host setor`.
- A mesma normalização foi aplicada a Dashboard, Computadores, Eventos, Usuários, Grupos, Wallboard, prévia de importação e seletores internos de computadores, responsáveis e setores.
- A limpeza filtrada dos históricos de Ping e Disponibilidade utiliza exatamente o mesmo critério da busca exibida na tela.


## Sprint 71.6 - Inclusão de regras de alerta

- Adicionado o botão **Incluir regra** diretamente no cabeçalho do card Regras de alerta.
- Padronizada a nomenclatura da ação de cadastro no topo e no formulário de regras.


## Sprint 71.5 - Transporte corporativo e processamento real da fila do Teams

- Corrigida a mensagem de processamento manual que informava zero envios sem explicar que os registros estavam aguardando o horário de retentativa.
- O botão de processamento manual agora força uma tentativa imediata dos itens pendentes, ignorando somente naquele momento o backoff automático.
- A tela passa a separar itens prontos, agendados e o próximo horário de tentativa, além de informar quando outro processamento já está em andamento.
- Adicionado transporte `auto`: em Windows utiliza PowerShell/.NET para aproveitar o proxy do sistema e as credenciais integradas da conta que executa o servidor; em outros ambientes mantém o transporte Python.
- Adicionado suporte opcional a proxy HTTPS explícito e credenciais padrão do Windows por variáveis `TEAMS_*` mantidas exclusivamente no `.env`.
- Mantida uma única tentativa HTTP por execução da fila, preservando a proteção contra cartões duplicados e as retentativas persistentes de 30, 60 e 120 segundos.
- A interface do Teams agora mostra o transporte efetivo, o modo de proxy e o último erro sanitizado, sem revelar o endpoint do Workflow.


## Sprint 71.4 - Prioridade do .env e teste assíncrono do Teams

- Variáveis `SMTP_*` e `TEAMS_*` presentes no `.env` passam a ter prioridade sobre configurações antigas salvas no SQLite.
- Alterações de host, porta, remetente, segurança, destino, timeout e TLS são relidas sem reaproveitar valores de outro ambiente.
- Mantida no banco apenas uma configuração de contingência para instalações que não definem essas variáveis no `.env`.
- A tela SMTP esclarece que os destinatários pertencem aos grupos de alertas e não mudam ao trocar o servidor SMTP.
- O teste do Teams passou a ser enfileirado e processado em segundo plano, evitando que a página fique carregando durante respostas lentas do Workflow.
- Removidas retentativas HTTP internas; todas as novas tentativas agora são controladas exclusivamente pela fila persistente, reduzindo risco de cartões duplicados.
- O timeout efetivo do Teams passa a aceitar de 30 a 120 segundos, com recomendação de 45 segundos em redes corporativas.
- Mensagens de timeout agora orientam verificar liberação HTTPS ou proxy e informam que a tentativa permanecerá na fila.


## Sprint 71.3 - Retentativas automáticas do Microsoft Teams

- Corrigido o caso em que um timeout temporário do Workflow marcava a notificação como falha definitiva, mesmo quando o canal voltava a responder logo depois.
- Falhas transitórias de conexão, timeout, HTTP 429 e HTTP 5xx agora permanecem na fila e recebem novas tentativas automáticas espaçadas.
- Limitadas as retentativas em nível de fila para evitar reenvios indefinidos.
- O histórico passa a mostrar a próxima tentativa agendada; falhas permanentes continuam sendo encerradas imediatamente.
- Falhas transitórias do Teams registradas nas últimas 24 horas são recolocadas uma única vez na fila durante a atualização, permitindo recuperar o alerta que motivou esta correção.


## Sprint 71.2 - Card compacto e profissional no Microsoft Teams

- Confirmado o envio real das notificações pelo Workflow corporativo do Microsoft Teams.
- Redesenhado o Adaptive Card para seguir o padrão objetivo utilizado nos downtimes de TI.
- Removidos do cartão o assunto duplicado, o texto descritivo extenso, o bloco completo de detalhes e o rodapé interno.
- O cartão passa a mostrar somente setor, computador, host, IP, motivo ou status e horário.
- Criados cabeçalhos específicos e compactos para abertura, alerta persistente, recuperação e teste do canal.
- Latência e perda de pacotes exibem valor atual e limite no campo Motivo; falhas offline exibem a quantidade de falhas consecutivas.
- Datas e horários do cartão passam a usar o formato brasileiro.

## Sprint 71 - Canal Microsoft Teams

- Confirmado o envio real de teste ao Microsoft Teams pelo Workflow corporativo.
- Removida da interface qualquer exibição do host ou endpoint do Workflow; as telas mostram apenas que a URL está protegida e configurada no `.env`.
- O card de teste mantém somente o destino amigável e o timeout, sem revelar partes da credencial do webhook.
- Registrada a validação funcional da Sprint 70.5 no ambiente da empresa.
- Implementado o PC-040 com envio de abertura, alerta persistente e recuperação ao Microsoft Teams pelas mesmas regras do e-mail.
- Adicionada integração por Workflow/Power Automate ou webhook HTTPS autorizado, com Adaptive Cards responsivos.
- A URL `TEAMS_WEBHOOK_URL` permanece somente no `.env`, é relida a cada tentativa e não é salva nem exibida no SQLite.
- Criada tela administrativa para ativar o canal, identificar o destino, ajustar timeout/TLS, enviar teste real e processar a fila.
- Adicionada fila `teams` no histórico existente, com status pendente, enviado, falha, ignorado ou suprimido, duração e identificador retornado pelo endpoint.
- Cada grupo de destinatários pode habilitar ou desabilitar a publicação no Teams sem afetar o envio por e-mail.
- Adicionado tratamento de HTTP 429 e falhas temporárias com tentativas limitadas e espera progressiva.
- A tela principal de Alertas agora exibe cards separados de SMTP e Teams e identifica corretamente o destino no histórico.



## Sprint 70.5 - Limpeza, retenção e gestão dos silenciamentos

- Registrada a validação funcional e visual da Sprint 70.4 no ambiente da empresa.
- Adicionada limpeza manual dos incidentes recuperados ou encerrados, com seleção individual e limpeza completa do histórico resolvido.
- Incidentes ativos, em observação ou ainda vinculados a notificações pendentes permanecem protegidos contra exclusão manual e automática.
- Adicionada limpeza manual do histórico de notificações e testes, com seleção individual e limpeza de todos os registros finalizados.
- Notificações pendentes da fila de envio permanecem protegidas para não interromper entregas ainda não processadas.
- A retenção automática existente foi reforçada para executar a cada hora mesmo quando o motor estiver desativado ou sem regras ativas.
- A rotação remove somente incidentes finalizados, notificações não pendentes e silenciamentos concluídos mais antigos que `ALERT_HISTORY_RETENTION_DAYS`.
- Silenciamentos cuja janela termina passam automaticamente ao estado concluído e podem ser removidos pela retenção.
- Adicionadas ações para editar, encerrar e excluir silenciamentos temporários, com confirmações e auditoria na tela de Eventos.
- As limpezas de alertas geram eventos administrativos do tipo `limpeza_alertas`.


## Sprint 70.4 - Silenciamento e gestão dos grupos de destinatários

- Registrada a validação do novo layout responsivo dos e-mails e dos detalhes de rede adicionados na Sprint 70.3.
- O card Grupos de destinatários passa a aparecer antes do Silenciamento temporário na tela de Alertas.
- Os campos do silenciamento agora seguem o padrão visual escuro da tela de Eventos, incluindo bordas, foco e ícone de calendário.
- Reorganizados os botões Editar, Ativar/Desativar e Excluir dos grupos para manter alinhamento e espaçamento consistentes.
- Adicionada exclusão segura de grupos de destinatários. A exclusão é bloqueada quando existem regras ou incidentes vinculados e quando o grupo é o último cadastrado.
- As notificações históricas permanecem preservadas para auditoria quando um grupo sem vínculos é excluído.

## Sprint 70.3 - Detalhamento de rede e reorganização da tela de Alertas

- Confirmado o funcionamento do envio SMTP após a correção da leitura da credencial no `.env`.
- Os e-mails de alerta agora exibem separadamente o Host/Nome do PC, o endereço efetivamente usado para acesso e o IP cadastrado.
- O rótulo genérico `Endereço` foi substituído por `Endereço de acesso`.
- O modelo HTML recebeu regras responsivas para empilhar cabeçalho, indicadores e detalhes em telas estreitas, preservando o layout em tabelas para o Outlook desktop.
- As áreas de Silenciamento temporário e Grupos de destinatários foram movidas para logo abaixo de Regras de alerta.
- A seção de Incidentes foi deslocada para depois dessas configurações, deixando os dados operacionais extensos na parte inferior da tela.

## Sprint 70.1 - Contenção visual e novo layout dos e-mails de alerta

- Confirmado o envio SMTP real no ambiente corporativo, incluindo alertas automáticos de abertura e recuperação.
- Corrigido o estouro horizontal das tabelas da tela de Alertas; conteúdos extensos permanecem dentro dos cards e recebem rolagem interna quando necessário.
- Ajustadas as colunas das regras, incidentes, grupos e histórico para quebra de texto controlada sem ampliar a página inteira.
- Reorganizado o card `Enviar teste real`, com identificação do servidor utilizado, campos maiores, orientações e botão alinhado.
- Redesenhado o HTML dos e-mails de abertura, reenvio, recuperação e teste SMTP em padrão corporativo compatível com Outlook.
- Os e-mails agora apresentam cabeçalho institucional, faixa visual por tipo de evento, resumo em indicadores, mensagem principal e tabela com computador, endereço, localização, criticidade, regra, falhas e horários.
- Mantida a versão em texto simples como alternativa para clientes de e-mail que não renderizam HTML.

## Sprint 70 - Ajustes visuais e canal SMTP de alertas

- Registrada a validação funcional do motor central de alertas da Sprint 69 no ambiente da empresa.
- Reorganizada a tela principal de Alertas para corrigir campos comprimidos, alinhamentos e leitura das áreas de silenciamento e grupos.
- O formulário de criação e edição de regras passou a usar os mesmos cards selecionáveis das telas de Grupos, com marcação de todos, limpeza e contador por criticidade, categoria, setor e dia da semana.
- Adicionada exclusão segura de regras, removendo incidentes e silenciamentos vinculados e preservando as notificações anteriores para auditoria.
- Corrigida a criação automática das regras iniciais para que regras excluídas não sejam recriadas ao reiniciar o sistema.
- Grupos de destinatários ganharam tela própria de criação e edição, com vários endereços em Para e Cc.
- Implementado o `PC-039` com configuração de SMTP/relay, porta, STARTTLS, SSL/TLS, usuário, remetente, Reply-To, prefixo de assunto, timeout e validação de certificado.
- A senha SMTP permanece exclusivamente no `.env`, não é armazenada no SQLite e não é exibida na interface ou nos logs.
- Adicionado envio real de teste pela interface, com registro de sucesso, falha, duração e identificador da mensagem.
- Criada fila de e-mail separada: o motor conclui a gravação no SQLite antes de abrir a conexão SMTP.
- Aberturas, reenvios e recuperações passam a gerar tentativas no canal `email`, respeitando horário permitido e silenciamentos.
- Adicionados estados de e-mail pendente, enviado, falha, ignorado e suprimido no histórico de notificações.
- A validação final do envio externo fica pendente dos dados do relay corporativo e de uma caixa de e-mail real da empresa.

## Sprint 69 - Motor central de alertas e recuperação

- Registrada a validação funcional da Sprint 68 no ambiente da empresa.
- Implementado o `PC-080` com nova tela administrativa `/alertas`.
- Criadas regras centrais por tipo de problema, criticidade, categoria, setor e grupo de destinatários.
- Adicionados os tipos iniciais computador crítico offline, perda de pacotes elevada e latência elevada.
- Implementados quantidade mínima de falhas, duração mínima, janela de observação, limite técnico e intervalo entre reenvios.
- Implementadas deduplicação por regra/computador/tipo, estados em observação, alerta ativo, recuperação e encerramento.
- Adicionados dias e horários permitidos, com suporte a janelas que atravessam a meia-noite.
- Criados silenciamentos temporários globais ou por regra, computador, categoria e setor.
- O motor preserva incidentes quando as amostras estão desatualizadas, evitando interpretar parada da coleta como falha ou recuperação.
- Adicionados grupos de destinatários independentes dos canais e um grupo inicial `TI`.
- Criado histórico de notificações, testes, supressões e tentativas preparado para os canais de e-mail e Teams.
- Adicionado teste manual seguro de cada regra sem abrir incidente real.
- Criados parâmetros operacionais para ativação, intervalo, validade das amostras e retenção do histórico.
- Adicionada thread própria do motor tanto no Flask local quanto no Waitress.
- Somente a regra inicial de computador crítico offline começa ativa; perda e latência ficam desativadas até calibração na empresa.


## Sprint 68 - Limpeza controlada do histórico de ping

- Marcados como validados e concluídos os itens PC-074, PC-075 e PC-038 após os testes funcionais das últimas alterações.
- Adicionada gestão do histórico diretamente nas telas Qualidade do Ping e Disponibilidade.
- Criadas opções para excluir amostras anteriores ao início do período, excluir o período filtrado ou excluir todo o histórico.
- A exclusão respeita busca, categoria, setor, computador e os demais filtros próprios de cada tela.
- As duas telas utilizam a mesma tabela de amostras; uma limpeza realizada em qualquer uma delas aparece imediatamente na outra.
- A trilha de ativação e desativação do monitoramento é preservada para manter a interpretação correta de ping desativado, computador desativado e ausência de coleta.
- Todas as ações exigem confirmação textual explícita, são restritas a administradores e geram evento de auditoria.
- A coleta contínua permanece ativa após a limpeza, permitindo iniciar uma nova janela de acompanhamento sem reiniciar o sistema.

## Sprint 67 - Relatório de disponibilidade e estabilidade

- Implementado o `PC-038` com a nova tela administrativa `/relatorios/disponibilidade`.
- Adicionados filtros automáticos por busca, período, categoria, setor, computador, criticidade e ordenação.
- A disponibilidade passa a utilizar tempo coberto por amostras, sem transformar automaticamente intervalos longos sem coleta em tempo online ou offline.
- O início do período consultado não é considerado início de uma queda sem uma perda efetivamente registrada.
- Separados os tempos de indisponibilidade real, ausência de coleta, ping desativado e computador desativado.
- Criada trilha automática no SQLite para alterações futuras de `ativo` e `ping_ativo`, com migração compatível para bancos existentes e sem reconstrução do banco.
- Adicionados indicadores de disponibilidade média, tempo online, tempo offline, quedas, duração média, maior indisponibilidade e computadores sem dados.
- Criadas tabelas por computador, por setor, de períodos de indisponibilidade e de períodos sem coleta ou monitoramento.
- Implementadas exportações CSV, XLSX e PDF. O XLSX inclui as abas Resumo, Parâmetros, Computadores, Setores, Períodos de indisponibilidade e Períodos sem coleta.
- Adicionados acessos pelo menu principal, pela tela Computadores e pelo detalhe de cada computador.


## Sprint 66.3 - Aplicação automática dos filtros

- Removido o botão `Filtrar` das telas Eventos e Qualidade do Ping.
- Os filtros de seleção, ordenação e período passam a ser aplicados automaticamente ao serem alterados.
- A busca textual do relatório de ping passa a aplicar o filtro após uma pequena pausa na digitação, seguindo o comportamento já utilizado na tela de Eventos.
- Mantido o botão `Limpar` para restaurar rapidamente os filtros padrão de cada tela.
- O JavaScript do relatório de ping foi mantido em arquivo externo, sem código de script incorporado ao template HTML.


## Sprint 66.2 - Correções visuais dos filtros e setores padrão

- Corrigido o alinhamento dos checkboxes e nomes dos setores no seletor de setores padrão da criação e edição de grupos.
- Os elementos do seletor deixam de herdar a largura e o espaçamento dos campos comuns do formulário.
- Os filtros da tela Qualidade do Ping foram reorganizados em duas linhas fixas no desktop, seguindo o padrão visual da tela de Eventos.
- Busca, categoria, setor, computador e origem ficam na primeira linha; período, ordenação e ações ficam na segunda.
- Adicionados ajustes responsivos para impedir que os botões Filtrar e Limpar ultrapassem o conteúdo da página.


## Sprint 66.1 - Busca no relatório de ping e setores padrão múltiplos

- Adicionado campo de busca textual à tela de Qualidade do Ping, seguindo o padrão visual da tela de Eventos.
- A busca considera computador, categoria, setor, célula/local, endereço consultado, origem e informações de falha.
- Adicionado botão `Limpar`, que remove os filtros e retorna ao período padrão das últimas 24 horas.
- A busca também é preservada nas exportações CSV, XLSX e PDF e passa a constar nos parâmetros do relatório.
- O cadastro e a edição de grupos passaram a aceitar vários setores como preferência padrão do Wallboard.
- Criado seletor pesquisável com checkboxes, contador, marcação de todos, limpeza e aplicação dos setores padrão.
- Uma seleção vazia continua significando todos os setores liberados; setores padrão nunca ampliam as permissões reais do grupo.
- O banco recebe automaticamente a coluna JSON `filtro_setores`, migrando o setor padrão único já existente sem perda de configuração.
- Mantidos os ajustes de alinhamento e destaque azul dos calendários do relatório de ping.


## Sprint 66 - Estatísticas e relatório de qualidade do ping

- Implementado o `PC-075` com uma nova tela administrativa de qualidade do ping em `/relatorios/ping`.
- Adicionados filtros por período, categoria, setor, computador e origem da amostra, com limite de 31 dias por consulta para preservar o SQLite.
- Criados indicadores de pacotes enviados, recebidos e perdidos, percentual de perda, latências mínima, média e máxima, quantidade de períodos de falha e maior sequência de perdas.
- Adicionada comparação entre computadores com ordenação por perda, latência, quantidade de falhas, amostras, setor ou nome.
- Criada linha do tempo do computador selecionado ou do equipamento com pior perda no período, com gráfico de latência e faixa visual de pacotes recebidos/perdidos.
- Sequências contínuas de perdas passam a ser agrupadas como períodos de indisponibilidade, incluindo início, última perda, recuperação, duração, quantidade de perdas e motivo.
- Adicionada tabela das amostras recentes do computador exibido na linha do tempo.
- Implementadas exportações CSV, XLSX e PDF. O XLSX inclui abas de resumo, parâmetros, comparação, períodos de falha e até 100 mil amostras detalhadas.
- Adicionado acesso ao relatório pelo menu principal, pela tela de Computadores e pelo detalhe de cada computador.
- As consultas reutilizam os índices existentes do histórico e não alteram a coleta, o `.env` nem a estrutura do banco.


## Sprint 65.3 - Otimização do Wallboard e ping por computador

- Identificado que a lentidão restante do modo ao vivo não vinha do cache da senha preferida, mas da abertura simultânea de muitos iframes enquanto o backend permitia somente duas inicializações de Websockify por vez.
- O carregamento do Wallboard passou a aguardar a conclusão da abertura HTTP de cada card antes de avançar a fila, respeitando o limite real de inicializações simultâneas do Websockify.
- Cards presos durante a abertura são cancelados após um tempo de segurança e voltam para a fila sem bloquear os demais.
- Erros temporários de capacidade no iframe passam a tentar novamente automaticamente.
- A rota incorporada do Wallboard deixou de executar um novo ping e um novo teste TCP para cada computador; ela reutiliza o estado já produzido pelo monitoramento em segundo plano.
- A tela individual e os testes manuais continuam executando uma verificação sob demanda.
- Adicionada ao cadastro e à edição a opção individual `Monitorar automaticamente por ping e porta UltraVNC`.
- Computadores com essa opção desativada permanecem cadastrados, mas deixam de participar do monitoramento principal e da coleta contínua de histórico de ping.
- O banco é atualizado automaticamente com a coluna `ping_ativo`, habilitada por padrão para preservar o comportamento dos computadores existentes.
- Nenhuma alteração obrigatória foi feita no `.env` nem nos dados já cadastrados.

## Sprint 65.2 - Proteção de desempenho da coleta contínua de ping

- Confirmado no banco de homologação que 119 computadores ativos eram processados em todas as rodadas.
- Com o intervalo operacional configurado em dois segundos, cada rodada levava aproximadamente oito a nove segundos e a seguinte começava imediatamente.
- O intervalo da coleta passou a ser uma pausa real aplicada após a conclusão da rodada, impedindo execução contínua sem folga.
- Criado `PING_HISTORY_MAX_WORKERS`, com padrão de três pings simultâneos e limite máximo de oito, separado de `MONITOR_MAX_WORKERS`.
- Os processos de ping no Windows passam a usar prioridade abaixo do normal, reduzindo a disputa com Waitress, Wallboard e Websockify.
- Mantidas a coleta por computador, a transação única por rodada, os testes manuais, a retenção e os dados já existentes no SQLite.
- Nenhuma alteração obrigatória foi feita no `.env` ou nos dados operacionais existentes; o valor de dois segundos continua válido, agora de forma protegida.

## Sprint 65.1 - Coleta contínua independente do ciclo de status

- O histórico de ping deixou de depender do intervalo de um minuto usado para atualizar online/offline e a porta VNC.
- Criada uma thread dedicada que executa rodadas contínuas de ping, com intervalo padrão de dez segundos.
- Se uma rodada demorar mais que o intervalo configurado, a próxima começa imediatamente, sem acumular execuções paralelas.
- Todas as amostras de uma rodada são gravadas em uma única transação SQLite para reduzir contenção no banco.
- O ciclo principal continua atualizando status e VNC, mas não grava mais uma amostra automática duplicada.
- Testes manuais continuam sendo registrados separadamente.
- Adicionada a configuração editável `PING_HISTORY_INTERVAL_SECONDS`.
- O limite padrão foi ampliado para 3,5 milhões de registros, suficiente para aproximadamente três dias com 119 computadores e intervalo de dez segundos.
- O valor legado de 750 mil registros é compatibilizado automaticamente com o novo perfil contínuo.
- O endpoint de saúde agora também verifica se a thread da coleta contínua está ativa.

## Sprint 65 - Coleta contínua e controlada de ping

- As melhorias PC-066 a PC-070 foram marcadas como concluídas após validação prática com múltiplos usuários e Wallboards.
- O perfil ampliado foi validado com 45 clientes VNC, 25 proxies, três usuários, aproximadamente 257,7 MB e API do Wallboard em 8,17 ms.
- Criada a tabela `ping_amostras` para registrar uma amostra por ciclo automático e por teste manual.
- Cada amostra guarda destino, pacotes enviados e recebidos, latência, motivo da falha, origem e data/hora.
- O ping passou a interpretar respostas válidas e motivos básicos de falha em Windows e Linux.
- Chamadas internas usadas somente para abrir VNC não criam amostras adicionais.
- Adicionada retenção rotativa padrão de três dias e limite de 750 mil registros, com limpeza horária.
- Criados índices por computador/data, data e resultado para manter as consultas e a retenção eficientes.
- A tela de detalhes do computador passou a mostrar o resumo das últimas 24 horas e as 20 amostras mais recentes.
- Adicionadas configurações operacionais para ativação, retenção e limite do histórico.
- `PC-074` foi marcado como implementado e pendente de validação da coleta no Windows da empresa.

## Sprint 64 - Ampliação controlada da capacidade VNC

- Registrada a primeira medição prática com três usuários, 40 clientes VNC, 24 proxies Websockify, aproximadamente 256,2 MB e API média de 16,54 ms.
- Confirmado que o bloqueio ocorreu pelos limites conservadores, sem indícios de saturação da API ou da memória observada.
- Adicionado na tela Configurações o botão `Aplicar perfil ampliado`, com aplicação imediata e registro em auditoria.
- O perfil ampliado configura 25 telas por Wallboard, 35 clientes por usuário, quatro visualizadores por computador, 60 clientes globais e 40 proxies.
- Inicializações simultâneas, fila e threads do Waitress permanecem inalteradas para evitar picos durante a abertura das telas.
- `PC-067` passou para limite inicial validado e perfil ampliado em homologação.
- `PC-070` foi validado na empresa e seguirá sendo acompanhado durante o piloto 24x7.
- `PC-072` passou para em andamento, com a primeira medição documentada.

## Sprint 63 - Preparação do piloto 24x7 no Windows Server

- Adicionada trava de instância para impedir duas execuções do servidor utilizando a mesma pasta e o mesmo banco SQLite.
- O encerramento do Waitress passou a liberar controladamente sessões do Wallboard e processos Websockify antes de finalizar.
- Criados os endpoints `/health/live` e `/health/ready` para verificar processo, banco, ciclo de monitoramento, threads, noVNC, Websockify e espaço livre.
- O monitoramento passou a registrar em memória início, término, duração, quantidade verificada e erros do último ciclo.
- Criado diagnóstico prévio do piloto para validar pasta local, `.env`, dependências, permissões, noVNC, banco, porta e endereço público.
- Criado verificador de prontidão que pode aguardar a inicialização do servidor e retornar código adequado para automações.
- Criados scripts para registrar e remover a tarefa principal do Windows e a tarefa diária de backup do SQLite.
- A tarefa principal inicia no boot, executa como `SYSTEM`, impede instâncias paralelas e tenta reiniciar o processo após falha.
- Ajustado `iniciar_servidor.bat` para retornar o código real do processo e não ficar preso em `pause` quando usado por automação.
- Criado o roteiro `docs/PILOTO_24X7.md` com preparação, validação, reinicialização, observação e retorno.
- `PC-029` e `PC-081` ficaram preparados e pendentes de validação prática no Windows Server.

## Sprint 62 - Painel de utilização e capacidade

- Adicionado à tela Configurações um painel administrativo somente de consulta para acompanhar o uso do servidor em tempo real.
- O painel mostra Wallboards e usuários ativos, abas visíveis, ocultas, pausadas e encerradas recentemente.
- Exibidos clientes VNC, proxies Websockify, inicializações simultâneas, fila e percentuais em relação aos limites configurados.
- Adicionados rankings dos computadores mais visualizados e usuários com mais clientes VNC.
- Exibidos tempo de execução, threads, processos gerenciados e consumo aproximado de memória da aplicação e dos proxies sem adicionar dependências.
- As métricas da API de status passaram a aparecer na interface, incluindo duração, falhas, cache, respostas HTTP 304 e tamanho dos payloads.
- Adicionados contadores de solicitações VNC, reutilização de proxies, falhas, bloqueios por capacidade, encerramentos inesperados e limpeza por ociosidade.
- Criado histórico curto em memória de falhas VNC recentes, sem exibir senhas, tokens, portas ou identificadores de sessão.
- O painel atualiza a cada dez segundos somente enquanto a página está visível e permite atualização manual.
- `PC-070` foi marcado como implementado e pendente de validação no ambiente da empresa.
- `PC-081` passa a ser a próxima etapa recomendada antes do teste de carga definitivo.

## Sprint 61 - Redução de carga das atualizações do Wallboard

- A atualização automática deixou de usar chamadas periódicas fixas que podiam se sobrepor quando uma resposta demorava.
- Atualizações normais aguardam a requisição em andamento; atualizações forçadas cancelam a anterior antes de iniciar outra.
- Adicionado atraso aleatório configurável entre Wallboards para evitar que vários monitores consultem a API no mesmo segundo.
- Mantido o intervalo maior de atualização quando a aba está oculta.
- A API `/api/status` passou a retornar somente os campos utilizados pelo Wallboard, reduzindo o payload.
- Adicionado cache privado de curta duração por usuário e combinação de filtros, sem compartilhar dados entre usuários.
- Adicionados `ETag` e resposta HTTP `304` quando o conteúdo não mudou.
- Criadas métricas em memória de duração, falhas, cache, respostas sem alteração, concorrência e tamanho das respostas para o futuro painel de capacidade.
- Respostas acima do limite configurado passam a ser registradas no log técnico.
- Adicionadas configurações editáveis para espalhamento, duração do cache e limite de resposta lenta.
- `PC-069` foi marcado como implementado e pendente de validação no ambiente da empresa.
- `PC-070` passa a ser a próxima melhoria planejada.

## Sprint 60 - Pausa de abas ocultas e prevenção de duplicidade

- O Wallboard passou a identificar quando a aba fica oculta por meio da API de visibilidade do navegador.
- Após o período configurado, a aba libera seus iframes VNC e o backend remove imediatamente os clientes associados, sem encerrar a sessão principal.
- Ao voltar para a aba, as telas ao vivo são restauradas progressivamente pelos lotes já configurados.
- Consultas de status passam a ocorrer em intervalo maior enquanto a página permanece em segundo plano.
- Abas pausadas deixam de contar como abas ao vivo e não podem iniciar nem reativar clientes VNC até a retomada.
- Adicionada detecção de outro Wallboard ao vivo do mesmo usuário no mesmo navegador com `BroadcastChannel`.
- A interface oferece pausar a aba atual, mas não bloqueia automaticamente dois Wallboards visíveis usados intencionalmente em monitores diferentes.
- Adicionadas configurações editáveis para tempo de pausa oculta, intervalo de atualização oculta e aviso de duplicidade.
- `PC-068` foi marcado como implementado e pendente de validação no ambiente da empresa.
- `PC-069` passa a ser a próxima melhoria planejada.


## Sprint 59 - Limites globais de VNC e Websockify

- Adicionados limites reais no backend para abas ao vivo por usuário, clientes por usuário, clientes por computador, clientes globais e proxies ativos.
- A tela de Configurações passou a permitir ajustar os limites de capacidade sem editar o `.env` ou reiniciar o servidor.
- A inicialização do Websockify passou a utilizar uma fila com tamanho e tempo máximo configuráveis, além do limite de processos iniciando ao mesmo tempo.
- A fila é limitada de acordo com a quantidade de threads do Waitress, preservando workers para login, API de status e demais páginas mesmo durante picos de abertura VNC.
- Clientes e proxies em fase de inicialização são reservados nas contagens para impedir ultrapassagem por requisições concorrentes.
- Acessos individuais e Wallboards utilizam as mesmas regras de capacidade.
- Ao atingir um limite, o status continua funcionando e o card exibe uma mensagem objetiva sem iniciar novos processos.
- Adicionado snapshot interno de clientes, proxies, fila e limites para servir de base ao futuro painel de capacidade do `PC-070`.
- `PC-066` e `PC-067` ficaram marcados como implementados e pendentes de validação no ambiente Windows da empresa.
- `PC-068` passa a ser a próxima melhoria planejada.


## Sprint 58 - Controle de sessões e abas do Wallboard

- Cada aba do Wallboard passou a receber um identificador próprio e uma identificação adicional da instância atual da página.
- O backend registra em memória usuário, sessão autenticada, modo, filtros, computadores ao vivo, abertura e último heartbeat.
- Adicionados endpoints protegidos para registrar, atualizar e encerrar a sessão de cada aba.
- Identificadores clonados ou já utilizados são recusados; o navegador cria automaticamente um novo identificador sem interromper o Wallboard.
- Os tokens VNC dos iframes passaram a ficar associados à aba que os abriu.
- Troca de filtros, fechamento da página, recarga preventiva e logout liberam as referências VNC daquela aba.
- Abas abandonadas expiram automaticamente e têm seus clientes VNC removidos, sem escrita periódica no SQLite.
- Heartbeats de um iframe pertencente a uma aba expirada são recusados para impedir que uma referência removida seja reativada.
- Adicionado histórico curto em memória das abas encerradas para uso futuro no painel de capacidade.
- Adicionadas configurações de heartbeat, timeout e frequência de limpeza ao `.env.example`.
- `PC-066` implementado e marcado para validação prática no ambiente da empresa.


## Sprint 57.1 - Correção da inicialização simultânea do Websockify

- Corrigido o carregamento do Wallboard que podia iniciar vários lotes VNC quase no mesmo instante quando `IntersectionObserver`, rolagem e redimensionamento disparavam juntos.
- O intervalo configurado entre os lotes passou a ser respeitado mesmo com vários eventos do navegador.
- Adicionado limite global para subprocessos Websockify em fase de inicialização, com padrão de dois por vez.
- A reserva de porta agora ocorre somente quando a solicitação entra na fila de inicialização, evitando manter portas ocupadas por pedidos ainda aguardando.
- Processos Websockify que continuam vivos após o primeiro timeout recebem uma única tolerância adicional antes de serem encerrados.
- Mantida integralmente a seleção de múltiplos setores e as regras de acesso da Sprint 57.
- Adicionado versionamento do JavaScript do Wallboard para evitar cache da rotina anterior.


## Sprint 57 - Seleção de múltiplos setores no Wallboard

- O filtro de setor do Wallboard passou a aceitar vários setores simultaneamente por meio de um componente pesquisável com checkboxes.
- Adicionados contador, ação para marcar todos os setores disponíveis, limpeza rápida e aplicação explícita da seleção.
- A URL utiliza parâmetros `setor` repetidos, preservando a combinação em atualizações, compartilhamento do endereço e chamadas da API de status.
- Preferências pessoais passaram a armazenar uma lista de setores, mantendo compatibilidade e migrando automaticamente preferências antigas de setor único.
- Administradores podem combinar qualquer setor ativo; visualizadores continuam limitados aos setores e combinações autorizados pelos grupos.
- Página inicial, API, contadores, modo compacto e modo ao vivo utilizam exatamente a mesma lista validada.
- A rotação mantém a combinação escolhida e alterna somente as visões de todos os estados, offline e VNC falhando.
- Seleção vazia continua significando todos os setores já permitidos, sem conceder acesso adicional.
- `PC-073` marcado como feito no backlog.


## Sprint 56 - Limpeza confiável do Websockify

- A limpeza de inicialização passou a consultar primeiro somente os listeners TCP da faixa Websockify com `netstat`.
- O PowerShell é utilizado apenas como fallback de consulta ou para identificar os PIDs encontrados, evitando enumerar todos os processos do Windows.
- Somente processos confirmados como `python -m websockify` do mesmo interpretador da instalação podem ser encerrados automaticamente.
- Adicionado limite total de 12 segundos para a rotina de órfãos, com tratamento específico de timeout sem exibir o comando PowerShell completo.
- A faixa de portas é validada novamente após o encerramento e o resultado diferencia sucesso, limpeza parcial, timeout e falha.
- Falhas na limpeza não impedem a inicialização do Waitress; portas ainda ocupadas continuam sendo evitadas pela reserva normal.
- O script manual deixou de registrar sucesso genérico quando a rotina retorna um aviso.
- `PC-071` marcado como feito no backlog.


## Sprint 55 - Reaproveitamento efetivo da credencial UltraVNC conhecida

- A confirmação do slot UltraVNC passou a usar uma operação rápida no banco, sem executar novo ping ou teste TCP após a autenticação.
- O navegador repete a confirmação do slot em até três tentativas curtas e utiliza `keepalive`, reduzindo perdas quando um card é recarregado, rotacionado ou fechado logo após conectar.
- Adicionadas data da última validação, quantidade de recusas explícitas consecutivas, data e motivo técnico da última recusa por computador.
- Falhas de rede, computador offline, encerramento do proxy e quedas de sessão não invalidam a credencial conhecida.
- O slot é removido somente após atingir o limite configurável de recusas explícitas de autenticação.
- Após a invalidação, o Wallboard pode retomar a descoberta segura sem testar imediatamente o slot recém-recusado.
- A edição do computador passou a preservar um slot detectado em outra aba enquanto o formulário permanecia aberto.
- A tela de detalhes passou a exibir a situação da credencial UltraVNC e seus dados de diagnóstico.
- Atualizado o versionamento do JavaScript da tela VNC para impedir o uso de código antigo armazenado no cache do navegador.
- Adicionada `ULTRAVNC_KNOWN_SLOT_MAX_AUTH_FAILURES` ao `.env.example`.
- `PC-065` marcado como feito no backlog.


## Sprint 54.1 - Reorganização completa do backlog pré-produção

- Revisada a versão atual do projeto antes de planejar novas implementações.
- Confirmado que o ping atual é periódico e mantém somente o estado corrente, sem histórico de pacotes e latência.
- Confirmado que o sistema persiste apenas o slot UltraVNC conhecido, mas o reaproveitamento efetivo precisa de revisão específica.
- Registrados os itens PC-065 a PC-081 para credencial VNC, concorrência do Wallboard, limites globais, limpeza Websockify, múltiplos setores, histórico de ping, Inventário TI automático, saúde técnica, motor de alertas e implantação piloto.
- Atualizados PC-003, PC-008, PC-019, PC-035, PC-038, PC-039, PC-040, PC-049 e PC-050 para refletir o estado real e as novas dependências.
- Definida a retenção configurável de amostras brutas de ping, com padrão inicial de três dias e possibilidade de agregados por períodos maiores.
- Separados campos técnicos de atualização automática dos campos administrativos que exigirão aprovação da TI.
- Registrada a decisão de usar um motor central para e-mail e Teams, evitando regras duplicadas entre os canais.
- Criada ordem de implementação em quatro fases: confiabilidade e concorrência, histórico de rede e alertas, inventário e saúde técnica, e implantação definitiva.
- Nenhum código, banco de dados ou configuração de ambiente foi alterado nesta Sprint.


## Sprint 54 - Configurações operacionais editáveis

- Criada a tabela `configuracoes_operacionais` para armazenar somente parâmetros autorizados, sem gravar segredos ou credenciais.
- A tela de Configurações passou a permitir ajustes de monitoramento, Wallboard e retenção de eventos.
- Valores personalizados têm prioridade sobre o `.env`; restaurar os padrões remove as sobrescritas do banco.
- Intervalo de monitoramento, timeouts, paralelismo, atualização do Wallboard, carregamento VNC e retenção são aplicados sem reiniciar o servidor.
- Alterações registram data, administrador responsável e evento de auditoria.
- Parâmetros estruturais e de segurança continuam somente para consulta, com indicação de alteração pelo `.env` e reinicialização necessária.
- A retenção de eventos é reavaliada imediatamente quando seus limites são alterados.
- A auditoria do banco passou a validar a nova tabela e seu índice.
- `PC-058` marcado como feito no backlog.


## Sprint 53.3 - Estabilização visual do Wallboard

- Reorganizado o cabeçalho em áreas separadas para marca, filtros, navegação, preferências e indicadores.
- Corrigida a sobreposição do botão Voltar com o filtro de ordenação.
- Diferenciadas visualmente as ações Salvar preferência e Usar padrão.
- Os cards passaram a usar uma quantidade fixa de colunas conforme a largura da tela, sem se expandirem quando o filtro retorna poucos computadores.
- Padronizada a proporção dos cards do modo ao vivo.
- A tela remota no noVNC passou a preservar sua proporção original, utilizando faixas neutras quando necessário em vez de distorcer o conteúdo.
- Mantida a adaptação do cabeçalho e dos cards para monitores menores.


## Sprint 53.2 - Ajustes visuais e preferências pessoais do Wallboard

- Corrigido o espaçamento das descrições e contadores nas áreas de categorias e setores liberados do formulário de grupos.
- Padronizada a ordem das categorias como Administrativo, Produção e Outro.
- Melhorada a distribuição das etiquetas de categorias e setores na listagem de grupos, com espaçamento e rolagem controlada.
- Criada a tabela `wallboard_preferencias` para armazenar categoria, setor, status, modo e ordenação por usuário.
- Administradores e visualizadores podem salvar os filtros atuais do Wallboard como preferência pessoal.
- Preferências de visualizadores são validadas contra as permissões atuais dos grupos antes de serem salvas e aplicadas.
- Adicionada a opção `Usar padrão` para remover a preferência pessoal e voltar ao padrão dos grupos ou do sistema.
- A API de atualização do Wallboard passou a aplicar as mesmas preferências usadas na página.


## Sprint 53.1 - Permissões detalhadas e filtros de grupos

- Adicionada permissão real por categoria em cada grupo, permitindo liberar Produção, Administrativo ou qualquer combinação disponível.
- Substituída a caixa separada de permissão noVNC por modos permitidos: somente compacto, somente ao vivo ou ambos.
- O acesso agora valida categoria, setor e modo dentro da mesma regra de grupo, evitando combinações indevidas entre grupos diferentes.
- Criada a tabela `grupo_categorias` e a coluna `modos_permitidos`, com migração automática que preserva os grupos existentes.
- Os filtros padrão de categoria, setor e modo são ajustados automaticamente às permissões selecionadas no formulário.
- Adicionadas pesquisa e filtragem automática na tela de Grupos por status, categoria, setor, modo e vínculo com visualizadores.
- Ampliados os filtros da tela de Usuários para tipo, perfil, status, grupo, origem e vínculo com computador.
- Os cartões de resumo de Grupos e Usuários agora refletem os registros visíveis após a filtragem.
- As exportações de usuários passaram a respeitar todos os novos filtros.


## Sprint 53 - Grupos de acesso por setor

- Criadas as tabelas `grupos`, `grupo_setores` e `usuario_grupos` por migração automática e compatível com o banco existente.
- Adicionadas telas administrativas para listar, cadastrar, editar e excluir grupos de acesso.
- Cada grupo pode liberar um ou mais setores, definir filtros padrão e autorizar ou não o modo ao vivo/noVNC.
- Usuários visualizadores podem ser associados a um ou mais grupos diretamente no cadastro e na edição de usuários.
- Para múltiplos grupos, os setores permitidos são somados; filtros padrão só são aplicados quando os grupos ativos possuem a mesma configuração.
- Visualizador sem grupo ativo, ou associado somente a grupos sem setores, entra no Wallboard sem receber acesso a computadores.
- O limite por setor passou a ser aplicado no backend do Wallboard, na API de status e nas rotas noVNC/Websockify, impedindo contorno por URL ou chamada direta.
- O modo ao vivo fica disponível ao visualizador somente nos setores pertencentes a grupos ativos com permissão VNC.
- Adicionada visualização dos grupos atribuídos na tela de Usuários e identificação dos grupos ativos no cabeçalho do Wallboard.
- `PC-057` marcado como feito no backlog.


## Sprint 52.1 - Avisos do visualizador no Wallboard

- Ajustada a exibição das mensagens de acesso restrito para que apareçam no próprio Wallboard.
- Removido o acúmulo dessas mensagens na tela de alteração de senha.


## Sprint 52 - Base de acesso dos visualizadores

- Usuários com perfil `visualizador` passaram a ter acesso funcional somente ao Wallboard.
- O login, a página inicial e a conclusão da troca de senha agora redirecionam cada perfil para sua tela correta: Dashboard para administradores e Wallboard para visualizadores.
- Adicionada proteção global para impedir que rotas futuras marcadas apenas como autenticadas exponham outros módulos aos visualizadores.
- O Dashboard passou a exigir perfil administrador explicitamente.
- O menu principal dos visualizadores exibe somente o Wallboard; na tela do Wallboard foram mantidas as ações de senha e saída.
- Tentativas de acesso direto a computadores, eventos, usuários, configurações ou Dashboard retornam ao Wallboard com mensagem clara.
- Mantido temporariamente o modo compacto para visualizadores; permissões por grupo e eventual modo ao vivo serão implementados nas próximas etapas do `PC-057`.


## Sprint 51.3 - Status ICMP, Eventos e Wallboard

- Corrigida a detecção de disponibilidade no Windows para exigir uma resposta ICMP real com `TTL=`, evitando classificar como online respostas de “host de destino inacessível”.
- Mantido o monitoramento paralelo e os intervalos atuais, sem alteração de variáveis do `.env`.
- Renomeada a interface “Eventos e Logs” para “Eventos”, mantendo os arquivos técnicos da pasta `logs/` separados da tela.
- Ajustado o ícone nativo dos campos de data para azul-claro em navegadores Chromium/Edge.
- Ajustado o canvas noVNC incorporado para ocupar integralmente a área útil de cada card no modo ao vivo do Wallboard.
- Preservadas as rotinas de atualização automática do Dashboard e do Wallboard, que passam a refletir os estados corrigidos gravados pelo monitor.


## Sprint 51.2 - Correção de regressões do VNC, login e PDFs

- Restaurado o dimensionamento do botão SVG de mostrar/ocultar senha, evitando que o ícone ocupe toda a tela de login e formulários.
- Corrigido o encerramento do Websockify no Windows para finalizar toda a árvore de processos, evitando filhos órfãos mantendo portas 6100+ ocupadas.
- Adicionada limpeza inicial de processos Websockify órfãos pertencentes à mesma `.venv` e à faixa de portas configurada neste projeto.
- Atualizado `scripts/limpar_websockify.bat` para reutilizar a rotina segura do backend em vez de encerrar apenas o processo pai.
- Ajustadas as larguras dos PDFs conforme o tipo e o conteúdo real de cada coluna, reduzindo espaços desperdiçados e priorizando descrições e campos extensos.
- Removida a quebra arbitrária no meio das palavras nos cabeçalhos e células dos PDFs.
- Atualizada a auditoria para aceitar computadores vinculados a usuários do sistema, regra válida desde a Sprint 49.
- Preservadas as correções de seleção de colunas, cabeçalhos e compatibilidade XLSX da Sprint 51.1.


## Sprint 51.1 - Correção e estabilização das exportações

- Corrigido o seletor de colunas da exportação de computadores, com checkboxes e presets realmente clicáveis e enviados ao backend.
- Corrigida a geração de PDF com até 12 colunas selecionadas, mantendo validação apenas quando o limite for ultrapassado.
- Adicionadas exportações completas de usuários e eventos em CSV, XLSX e PDF, respeitando os filtros das respectivas telas.
- Os PDFs passaram a exibir títulos de colunas visíveis e repeti-los em todas as páginas.
- Removidos objetos de Tabela dos arquivos XLSX, mantendo AutoFiltro e estilos para evitar mensagens de reparo do Microsoft Excel.
- Mantidas abas de Resumo, Parâmetros e dados; computadores também possuem Inventário TI e Responsáveis.
- Adicionados títulos, larguras, congelamento de cabeçalho e filtros nos arquivos XLSX.
- `PC-056` marcado como feito no backlog.


## Sprint 50 - Melhorias na importação do Inventário TI

- Adicionada identificação da linha original da planilha em toda a prévia e no relatório final.
- Adicionada detecção de linhas duplicadas por Host ou IP dentro da própria planilha.
- Bloqueados conflitos em que o Host e o IP correspondem a computadores diferentes no banco.
- Valores vazios da planilha passam a preservar explicitamente os dados válidos já cadastrados, com aviso na prévia.
- A prévia ganhou busca e filtro por ação, além de indicadores de conflitos, duplicados e linhas com avisos.
- Usuários do sistema encontrados pelo login são preservados e podem receber o vínculo com o computador sem alteração de perfil ou senha.
- Corrigido o uso de `pc_id` durante a confirmação para impedir que um vínculo reutilize acidentalmente o computador processado na linha anterior.
- A base é revalidada no momento da confirmação para evitar criação duplicada quando houver alteração depois da prévia.
- Criada página de resultado com relatório detalhado e downloads em CSV ou JSON.
- Arquivos temporários de prévia e resultado passam a expirar automaticamente após 24 horas.
- `PC-055` marcado como feito no backlog.


## Sprint 49 - Usuários do sistema, filtros compactos e gestão de eventos

- Usuários do sistema passaram a manter e editar vínculos com computadores, incluindo administradores e visualizadores da TI.
- A conversão de utilizador do Inventário TI para usuário do sistema deixou de apagar os vínculos existentes.
- A seleção de computadores permanece disponível para os dois tipos de usuário e continua usando a relação `usuario_computadores`.
- Compactados os filtros do Dashboard e de Computadores e Relatórios para permanecerem em uma linha em telas desktop compatíveis.
- Substituídos os cards da página Eventos e Logs por KPIs de eventos filtrados, mudanças de status, eventos VNC e ações administrativas.
- Adicionados filtros por tipo de evento e intervalo de datas, com consulta e contagem realizadas no banco.
- Adicionada seleção de eventos e exclusão administrativa por seleção, filtros/período ou todos os registros, sempre com confirmação reforçada.
- Cada limpeza gera um novo evento de auditoria, preservando o registro da ação administrativa.
- Mantida a separação entre eventos estruturados do SQLite e arquivos técnicos da pasta `logs/`.
- `PC-059` marcado como feito no backlog.


## Sprint 48.4 - Navegação contextual e tipo de dispositivo

- A tela de Usuários passou a preservar busca e tipo na URL e ao retornar de cadastro ou edição.
- Links para computadores vinculados também retornam para a listagem de usuários com os filtros anteriores.
- Detalhes, edição e cadastro de computadores abertos pelo Dashboard retornam ao mesmo Dashboard com busca, categoria, setor, status, tipo e ordenação preservados.
- Centralizada a validação segura de páginas de retorno, aceitando somente caminhos internos.
- Adicionado o campo Tipo de dispositivo com as opções Desktop, Notebook / Laptop, Mini PC, PC industrial, Outro e Não informado.
- Criada migração compatível para bancos existentes, sem reclassificar equipamentos antigos.
- Integrado o tipo de dispositivo ao cadastro, detalhes, Dashboard, listagem, filtros, ordenação, relatórios, importação opcional e auditoria.


## Sprint 48.3 - Navegação e seleção de vínculos

- Padronizada a seleção de computadores na edição de usuários com busca, checkboxes, contador e etiquetas, seguindo o padrão da seleção de responsáveis nos computadores.
- Adicionados botões de retorno nas subtelas que ainda não possuíam navegação explícita.
- A tela de computadores passou a manter busca, categoria, setor, status, ordenação e ordenação por cabeçalho na URL.
- Detalhes, edição e cadastro recebem a página de retorno e voltam para a listagem com os filtros anteriores preservados.
- O botão Limpar remove os filtros persistidos da URL.


## Sprint 48.2 - Pré-seleção e usuários do sistema como responsáveis

- O seletor de responsáveis passou a incluir todos os usuários cadastrados, incluindo administradores e visualizadores do sistema, além dos usuários importados do Inventário TI.
- Usuários do sistema são identificados visualmente pelo perfil, sem alterar suas permissões de acesso.
- O responsável legado já salvo no computador é pré-selecionado automaticamente quando houver correspondência exata por nome ou login.
- Os vínculos existentes continuam sendo carregados normalmente e têm prioridade sobre o campo textual legado.
- A validação do backend passou a aceitar vínculos com usuários do sistema, mantendo a relação muitos-para-muitos existente.
- O campo legado `usuarios.computador_host` continua sendo atualizado somente para utilizadores de computador, evitando associar esse dado técnico às contas administrativas.
- Nenhuma migração ou alteração estrutural foi realizada no SQLite.


## Sprint 48.1 - Ajuste de múltiplos responsáveis por computador

- Removida a seção extensa de usuários vinculados criada na Sprint 48, que apresentava problemas de layout e não representava claramente a regra de negócio.
- Substituído o responsável cadastrado único por um seletor compacto que aceita vários responsáveis no mesmo computador.
- Mantidas busca, seleção por checkbox e indicação visual dos responsáveis escolhidos, agora em lista vertical sem rolagem horizontal.
- Os vínculos em `usuario_computadores` passaram a ser apresentados como responsáveis do computador, incluindo usuários de turnos diferentes.
- O campo textual foi mantido apenas como alternativa para responsável ainda não cadastrado e é ignorado quando há responsáveis selecionados.
- O resumo legado `computadores.responsavel` passa a ser preenchido automaticamente a partir dos responsáveis selecionados, preservando telas e exportações existentes.
- A tela de detalhes foi renomeada para exibir “Responsáveis pelo computador”.
- Nenhuma migração ou alteração estrutural foi realizada no SQLite.


## Sprint 48 - Gerenciamento de múltiplos usuários por computador

- Completado o gerenciamento da relação muitos-para-muitos pelo lado do computador, sem migração de banco.
- Adicionada busca e seleção por checkboxes dos utilizadores vinculados nas telas de cadastro e edição do PC.
- Permitida a vinculação de usuários de turnos diferentes ao mesmo computador.
- Adicionada visualização dos usuários vinculados na tela de detalhes, com identificação, origem e status ativo/inativo.
- Mantido o campo textual Responsável separado dos vínculos reais entre usuários e computadores.
- Ao editar um computador, somente os vínculos daquele PC são substituídos; os demais computadores de cada usuário são preservados.
- Sincronizados Host e nome do computador nos vínculos e mantido o campo legado `usuarios.computador_host` coerente.
- Adicionada validação contra IDs inválidos e conflitos de vínculo por Host, evitando reassociação silenciosa.
- Registradas nos eventos as quantidades de vínculos adicionados e removidos.
- `PC-053` marcado como feito no backlog.


## Sprint 47.5 - Descoberta segura de senha UltraVNC

- Confirmado pelos logs que o limite do Wallboard não era o bloqueio: todos os 13 computadores online iniciaram seus proxies Websockify.
- Confirmado que o modo de acesso por IP encaminha o proxy ao IP cadastrado; as falhas restantes aconteciam na autenticação UltraVNC.
- Corrigida a tentativa sequencial rápida de senhas, que fazia uma primeira senha incorreta bloquear ou rejeitar os slots seguintes.
- Computadores com slot conhecido continuam usando somente o slot já validado.
- Computadores sem slot passam a usar descoberta segura no Wallboard, com uma tentativa por vez e cooldown configurável entre falhas.
- Na tela individual, computadores sem slot aguardam seleção manual antes da primeira tentativa, evitando bloquear o UltraVNC com uma senha aleatória.
- Adicionado suporte a slots adicionais de senha pelo `.env`, sem alterar a estrutura do banco.
- Adicionadas `ULTRAVNC_SAFE_AUTO_DISCOVERY_ENABLED`, `ULTRAVNC_AUTH_FAILURE_COOLDOWN_SECONDS` e `ULTRAVNC_PASSWORD_SLOT_LIMIT`.
- Mantido heartbeat durante o cooldown, evitando que o proxy Websockify seja encerrado enquanto aguarda a próxima tentativa.
- Adicionado versionamento `47.5` ao JavaScript da tela VNC para impedir cache de versões anteriores.


## Sprint 47.4 - Correção da regressão de autenticação VNC

- Corrigida a regressão da Sprint 47.3 que transformava recusas transitórias do UltraVNC em falha terminal imediata no Wallboard.
- Removido o timeout artificial de autenticação, que podia encerrar sessões de computadores antigos ou lentos antes da resposta completa.
- Slots já conhecidos passam a repetir a mesma senha até duas vezes quando o servidor retorna a mensagem genérica `Your connection has been rejected`, antes de concluir a falha.
- Recusas explícitas de senha continuam avançando para o próximo slot configurado.
- Mantida a preservação do slot salvo: falhas temporárias não apagam a senha preferencial do computador.
- Mantidos o diagnóstico técnico, o teste individual de slots, a seleção correta de destino por Host/IP e o carregamento progressivo do Wallboard.
- Adicionado versionamento na URL de `vnc_frame.js` para impedir que o navegador reutilize a versão quebrada em cache.
- O intervalo padrão entre tentativas foi ajustado para 3 segundos; a variável de timeout por tentativa foi removida.


## Sprint 47.3 - Estabilização da autenticação UltraVNC

- Confirmado pelos logs que computadores configurados para acesso por IP são encaminhados ao IP cadastrado; a falha observada ocorre na autenticação, não na seleção do destino.
- Preservado o slot de senha já detectado quando houver falha transitória, evitando que o Wallboard apague uma configuração anteriormente funcional.
- No Wallboard, computadores com slot conhecido passam a testar somente esse slot; a tela individual mantém os demais slots disponíveis para recalibração.
- Aumentado o intervalo padrão entre tentativas para 5 segundos e adicionado timeout configurável por tentativa.
- Adicionado tratamento correto para o evento `credentialsrequired`, reenviando a senha quando o servidor solicitar apenas esse tipo de credencial e informando quando o equipamento exigir usuário ou destino adicional.
- Adicionados botões na tela individual para testar separadamente cada slot configurado, repetir a descoberta ou informar uma senha apenas para a sessão atual.
- Adicionado diagnóstico técnico de autenticação no log principal sem registrar senhas.
- Identificada duplicidade de endereço IP entre dois cadastros; a correção dos dados permanece manual para não alterar o banco automaticamente.

## Sprint 47.2 — Separação do JavaScript da tela VNC

- Movida toda a lógica noVNC, heartbeat, liberação do proxy e tentativas de senha de `templates/vnc_frame.html` para `static/js/vnc_frame.js`.
- O template passou a conter somente a estrutura HTML e um bloco JSON com os dados dinâmicos produzidos pelo Flask.
- Removidos os avisos falsos do analisador JavaScript do VS Code causados por expressões Jinja dentro do script inline.
- Mantido o carregamento como módulo ES, com importação do `RFB` diretamente da pasta noVNC vendorizada.
- Mantido o mesmo comportamento funcional das Sprints 47 e 47.1, sem alterar portas, senhas, banco ou variáveis do `.env`.


## Sprint 47.1 — Escalonamento do Wallboard e autenticação UltraVNC

- Confirmado que `WALLBOARD_VNC_MAX_ACTIVE=4` limitava o Wallboard a quatro conexões simultâneas.
- O carregamento passou a ocorrer em lotes configuráveis, evitando iniciar todos os processos Websockify/noVNC no mesmo instante.
- Quando o limite configurado for igual ou maior que a quantidade de PCs filtrados com VNC disponível, todos os cards filtrados são carregados progressivamente, inclusive fora da área visível.
- Adicionadas `WALLBOARD_VNC_LOAD_BATCH_SIZE` e `WALLBOARD_VNC_LOAD_DELAY_MS`.
- Corrigido o fluxo de tentativas de senha para impedir eventos duplicados de falha e espaçar as tentativas entre os slots configurados.
- Adicionada `ULTRAVNC_PASSWORD_RETRY_DELAY_MS` para reduzir recusas e bloqueios causados por tentativas muito rápidas.
- A tela individual passou a permitir senha manual quando todos os slots automáticos forem recusados.
- Adicionada seleção de slot preferencial na edição do computador, armazenando somente o número do slot no banco.
- Nenhuma senha real passou a ser armazenada no SQLite.

## Sprint 47 — Correção crítica da visualização noVNC

- Identificada a regressão que deixava as telas VNC vazias mesmo com Websockify e noVNC iniciados corretamente.
- O template passou a usar `vnc-custom-frame` e `vnc-screen`, mas o CSS mantinha dimensões apenas para a estrutura antiga `vnc-frame`.
- Adicionadas dimensões explícitas para o contêiner RFB nas telas individual e incorporada do Wallboard.
- Adicionado posicionamento integral da área de renderização noVNC, impedindo canvas com altura zero.
- Adicionado painel de estado sobreposto e responsivo para preparação, avisos e falhas de conexão.
- Nenhuma dependência, variável do `.env`, porta, banco de dados ou regra do Websockify foi alterada.
- `PC-035` permanece como `Validar ajuste` até o teste final com computadores reais da rede.


## Sprint 46.1 - Ajuste visual das ações de cópia

- Removidos os conjuntos de botões de cópia em bloco nas telas de detalhes e edição do computador.
- Mantido somente um botão "Copiar tudo" no cabeçalho das seções, com visual discreto em azul.
- Adicionadas ações de cópia inline ao lado das informações de Nome, Host/Nome do PC e IP.
- Padronizado o mesmo comportamento visual na tela de detalhes e na tela de edição.


## Sprint 46 — Padronização e validação dos dados do Inventário TI

- Criado `app_core/services/computer_data.py` para centralizar limites, domínios, normalizações e validações dos dados de computadores.
- Cadastro e edição passaram a validar novamente no backend nome, setor, método de acesso, Host, IPv4, porta, categoria, criticidade, MAC e campos numéricos do Inventário.
- Host passa a ser salvo em maiúsculas e sem espaços; MAC válido é normalizado para `AA-BB-CC-DD-EE-FF`.
- Valores de RAM e discos passam a ser normalizados como números em GB, removendo sufixos `GB`/`GiB` quando válidos.
- Campos textuais passam a remover espaços excedentes e respeitar no backend os mesmos limites exibidos no formulário.
- A importação passou a reutilizar as mesmas normalizações e validações, sem substituir o trabalho futuro de melhoria da prévia e dos relatórios por linha.
- A auditoria do banco passou a importar os limites oficiais do módulo central, evitando regras duplicadas.
- Nenhuma migração ou correção automática foi aplicada aos registros existentes do SQLite.
- `PC-052` marcado como feito no backlog.


## Sprint 45 — Auditoria de integridade e consistência do banco

- Criado `scripts/auditar_banco.py` para inspecionar o SQLite em modo `ro`, com `PRAGMA query_only`, sem executar alterações ou migrações.
- Adicionadas verificações de `PRAGMA integrity_check`, chaves estrangeiras, tabelas, colunas e índices esperados.
- Adicionada auditoria de campos obrigatórios, domínios utilizados pela aplicação, hosts, IPv4, portas, datas e limites atuais dos formulários.
- Adicionada detecção de duplicidades em hosts, IPs, nomes, usuários, MACs, números de série, setores e vínculos.
- Adicionada análise de vínculos órfãos ou divergentes entre usuários e computadores e de referências inconsistentes nos eventos.
- Adicionada comparação SHA-256 antes e depois da execução para confirmar que o arquivo SQLite permaneceu inalterado.
- Adicionado suporte a relatório em texto ou JSON, com saída opcional para arquivo e limite configurável de exemplos.
- Criado `scripts/auditar_banco.bat` para execução simplificada no Windows usando a `.venv` quando disponível.
- Documentado o diagnóstico no `README.md`.
- `PC-054` marcado como feito no backlog.


## Sprint 44 — Usabilidade da gestão de computadores

- Adicionados botões nas telas de edição e detalhes para copiar nome, Host/Nome do PC, IP e identificação completa.
- Adicionada confirmação visual da cópia e fallback para navegadores sem suporte à API moderna da área de transferência.
- Adicionada ordenação crescente e decrescente pelos cabeçalhos da tabela de computadores, com indicador visual da coluna ativa.
- Mantida a ordenação geral existente; ao selecionar uma opção da lista, a ordenação por cabeçalho é desativada.
- Adicionadas sugestões dos setores já cadastrados nas telas de novo computador e edição.
- Setores digitados passam a ter espaços normalizados e reutilizam a grafia de um setor existente quando diferem apenas por capitalização.
- Nenhuma alteração de estrutura ou migração foi realizada no banco SQLite.
- `PC-051`, `PC-060` e `PC-061` marcados como feitos no backlog, mantendo a numeração corrigida fornecida.


## Sprint 43 — Diagnóstico de firewall e portas do servidor

- Criado `scripts/verificar_rede_portas.py` para validar, sem alterar configurações, `APP_HOST`, `APP_PORT`, `PUBLIC_SERVER_HOST` e a faixa configurada do Websockify.
- Adicionada verificação das regras de entrada TCP habilitadas no Firewall do Windows para a porta da aplicação e para toda a faixa Websockify.
- Adicionado teste paralelo, em modo somente leitura, do acesso do servidor às portas UltraVNC dos computadores ativos cadastrados.
- Adicionada identificação de destinos vazios, nomes não resolvidos, portas inválidas, conflitos locais e portas Websockify indisponíveis.
- O diagnóstico informa comandos PowerShell sugeridos quando faltam regras de firewall, mas não cria nem altera regras automaticamente.
- Criado `scripts/verificar_rede_portas.bat` para execução simplificada no Windows, utilizando a `.venv` quando disponível.
- Documentado o teste externo obrigatório com `Test-NetConnection` a partir de outro computador da rede.
- `PC-036` movido de `Pendente` para `Validar ajuste`, aguardando execução no servidor definitivo.



## Sprint 42 — Estabilidade Websockify/noVNC e ciclo de vida dos processos

- Corrigida condição de corrida que permitia várias requisições reservarem a mesma porta Websockify.
- Adicionadas reservas de porta protegidas por lock e faixa máxima configurável.
- Garantido apenas um processo Websockify por computador, mesmo com carregamentos simultâneos do Wallboard.
- Corrigido vazamento de file handle dos logs: o processo pai fecha o arquivo logo após iniciar o subprocesso.
- Adicionado encerramento controlado com timeout e finalização da árvore de processos no Windows.
- Adicionados tokens por tela noVNC, heartbeat individual e liberação segura sem derrubar outra aba conectada ao mesmo PC.
- Adicionada limpeza automática de clientes abandonados e proxies sem uso, com período de tolerância configurável.
- A limpeza de processos órfãos passou a afetar somente processos pertencentes à instalação atual.
- Removida a propriedade obsoleta `showDotCursor`, melhorando compatibilidade com noVNC 1.7.
- Adicionadas variáveis de configuração para faixa de portas, heartbeat, inatividade, limpeza e encerramento.
- `PCNEW-014` marcado como feito e `PC-035` movido para validação em ambiente real.


## Sprint 41 — Headers de segurança e preparação HTTPS/reverse proxy

- Implementados headers HTTP básicos de segurança via `app_core/security.py`.
- Adicionados `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` e `Permissions-Policy`.
- Adicionada configuração opcional de CSP em modo report-only/ativo.
- Adicionada configuração opcional de HSTS para uso somente quando houver HTTPS real.
- Adicionada preparação para reverse proxy com `ProxyFix`, controlada por `.env`.
- Atualizado `.env.example` com comentários das novas variáveis.


## Sprint 40 - Limpeza final do repositório e proteção contra arquivos sensíveis

- Reforçado `.gitignore` para impedir commit de `.env`, bancos SQLite, arquivos WAL/SHM/JOURNAL, logs, backups, imports, noVNC, pacotes `.whl`, ambientes virtuais e caches Python.
- Adicionado `.gitattributes` para padronizar quebras de linha e tratar arquivos binários corretamente.
- Criado `scripts/limpar_repositorio.py` com modo simulação e modo aplicação para remover arquivos gerados localmente sem apagar `.env`, bancos ou noVNC.
- Criado `scripts/limpar_repositorio.bat` para facilitar a limpeza no Windows.
- Criado `scripts/verificar_arquivos_sensiveis.bat` para listar arquivos sensíveis que eventualmente já estejam versionados no Git.
- Atualizado `README.md` com orientações sobre o que não deve subir para o GitHub e como remover arquivos do versionamento sem apagar localmente.
- Marcado `PC-037` como feito no backlog.
- Registrados os itens `PCNEW-022` e `PCNEW-023` como tratados na auditoria Claude.


## Sprint 39 - Logging de produção

- Implementado log principal `logs/server.log` com rotação automática por tamanho.
- Adicionado módulo `app_core/logging_config.py` para centralizar configuração de logs.
- Ajustado `run_waitress.py` para usar o log centralizado em vez de `logging.basicConfig` isolado.
- Eventos técnicos gravados por `log_file()` também passam a ser espelhados no logging padrão.
- Adicionadas variáveis `LOG_LEVEL`, `LOG_FILE_NAME`, `LOG_MAX_BYTES` e `LOG_BACKUP_COUNT` no `.env.example`.
- Marcado `PC-034` como feito no backlog.


## Sprint 38 - Backend, SQLite e backup

- Ajustado `get_db()` para reutilizar conexão SQLite por request Flask e fechar no `teardown_appcontext`.
- Mantida compatibilidade com o padrão atual `with get_db() as conn` nas rotas e serviços.
- Adicionados `busy_timeout`, `foreign_keys`, `journal_mode=WAL` e `synchronous=NORMAL` nas conexões SQLite.
- Adicionados índices para computadores, usuários, vínculos e eventos.
- Adicionada retenção automática da tabela `eventos` por idade e quantidade máxima.
- `monitor_loop()` passou a executar verificações em paralelo com `ThreadPoolExecutor` e limite `MONITOR_MAX_WORKERS`.
- Criado backup seguro do SQLite com `scripts/backup_banco.py` e `scripts/backup_banco.bat`.
- Adicionadas variáveis de configuração no `.env.example` para SQLite, retenção, monitoramento paralelo e backups.


## Sprint 37 - Segurança inicial do sistema

- Adicionada validação de `SECRET_KEY`, bloqueando chave ausente, padrão ou fraca.
- Adicionada proteção CSRF para rotas de mutação (`POST`, `PUT`, `PATCH`, `DELETE`).
- Adicionado token CSRF automático em formulários e requisições `fetch` internas.
- Adicionado rate limiting básico no login e na troca de senha pela tela de login.
- Adicionada validação para impedir criação inicial de usuários com senhas padrão fracas em banco vazio.
- Adicionadas variáveis de segurança no `.env.example`: `REQUIRE_STRONG_SECRET_KEY`, `CSRF_ENABLED`, `SESSION_COOKIE_SECURE`, `LOGIN_RATE_LIMIT_ENABLED`, `LOGIN_MAX_ATTEMPTS`, `LOGIN_WINDOW_SECONDS` e `LOGIN_BLOCK_SECONDS`.


## Sprint 36 - Auditoria Claude adicionada ao backlog

- Adicionados 28 itens de auditoria ao `docs/BACKLOG.md`.
- Priorizados itens de segurança, backend e produção antes de novas funcionalidades.
- Marcados itens já parcialmente cobertos pelo projeto atual, como `.gitignore` para banco/noVNC e validação do Wallboard VNC.
- Mantidos como pendentes os pontos críticos ainda não implementados: CSRF, rate limiting, `SESSION_COOKIE_SECURE`, `SECRET_KEY` obrigatória, teardown do SQLite, monitoramento paralelo e backup automático.


## Sprint 35 - Correção Websockify/noVNC e estabilidade

- Corrigido problema de travamento no Wallboard modo ao vivo causado por múltiplos subprocessos Websockify importando `numpy`.
- Adicionado bloqueio de importação do `numpy` apenas no subprocesso Websockify, reduzindo consumo de memória.
- Adicionada limpeza automática de processos Websockify órfãos ao iniciar o servidor.
- Reforçada a alocação de portas Websockify para evitar portas presas ou duplicadas no banco.
- Melhorados logs de inicialização do Websockify em `logs/websockify_errors.log`.


## Sprint 34 - Wallboard modo ao vivo seguro

- Corrigido travamento do navegador/PC ao filtrar o Wallboard no modo ao vivo.
- O Wallboard não carrega mais todos os iframes VNC de uma vez.
- Adicionado carregamento sob demanda dos cards visíveis.
- Adicionada configuração `WALLBOARD_VNC_MAX_ACTIVE` para limitar conexões noVNC simultâneas.
- Reforçada inicialização do Websockify com validação da porta antes de carregar o noVNC.


## Sprint 33 - Correção Websockify/noVNC

- Corrigida a inicialização do Websockify para aguardar a porta ficar disponível antes de carregar o noVNC.
- Corrigida reutilização de portas Websockify duplicadas ou antigas gravadas no banco.
- As portas Websockify são recalculadas ao iniciar o sistema, evitando conflito após importações, reinícios ou alterações de computadores.
- Mantida a porta UltraVNC dos computadores em 5900; a faixa 6100+ continua sendo apenas a ponte local do servidor.


## Sprint 32 - Correção Wallboard scroll e intervalo configurável

- Corrigido o Wallboard para permitir rolagem vertical dos cards novamente.
- Ajustado o cabeçalho do Wallboard para não desconfigurar em zoom maior.
- Adicionada variável `WALLBOARD_REFRESH_SECONDS` para controlar o contador/atualização visual do Wallboard pelo `.env`.
- Mantida a separação entre atualização visual do Wallboard e rotação automática por filtros.


## Sprint 31 - Wallboard com intervalo configurável

- Removido o valor fixo de 30 segundos do JavaScript do Wallboard.
- O contador e a atualização automática passam a usar o valor enviado pelo backend a partir de `CHECK_INTERVAL_SECONDS` no `.env`.
- Mantido apenas o reload preventivo de 30 minutos para limpar conexões travadas.


## Sprint 30 - Ajuste do cabeçalho do Wallboard

- Ajustado o cabeçalho do Wallboard para evitar corte no texto dos filtros.
- Adicionado contador de atualização baseado em `CHECK_INTERVAL_SECONDS`.
- Mantida a rotação separada do contador de atualização: a rotação de filtros só ocorre com `rotacao=1`.
- Ajustado o layout do Wallboard para usar altura flexível sem afetar os cards.


## Sprint 29 - Gerenciamento de usuários e segurança de senha

- Adicionado campo de tipo de usuário editável: usuário do sistema ou utilizador de computador.
- Criado vínculo real entre utilizadores de computador e computadores cadastrados usando `usuario_computadores.computador_id`.
- Mantido suporte a hosts adicionais/legados quando o computador ainda não existir no cadastro.
- Adicionada troca de senha pelo próprio usuário com senha atual, nova senha e confirmação.
- Adicionada tela de troca de senha a partir da tela de login.
- Adicionado controle para administrador definir senha temporária e exigir troca no próximo acesso.
- Adicionada exigência da senha do administrador ao redefinir senha de outro usuário.
- Adicionado link de detalhes do computador nos vínculos exibidos na aba Usuários.


## Sprint 28 - Ajuste de navegação do Wallboard

- Removido o botão Sair do Wallboard para evitar encerramento acidental da sessão.
- Botão Dashboard renomeado para Voltar, mantendo o retorno para a tela principal.


## Sprint 27 - Responsividade mobile

- Corrigido espaço excessivo entre cabeçalho e conteúdo em telas comuns no modo mobile.
- Ajuste isolado para não alterar o comportamento do Wallboard.


## Sprint 26 - Usuários, responsável e edição do Inventário TI

- Adicionado campo para selecionar responsável já cadastrado no cadastro/edição de computador.
- Campo Responsável continua editável manualmente.
- Dados técnicos importados do Inventário TI passaram a ser editáveis na tela do computador.
- Tela Usuários passou a filtrar automaticamente ao digitar ou trocar tipo.
- Adicionada visualização prática de computadores vinculados ao usuário.


## Sprint 25 - Modularização final do app.py

- `app.py` foi reduzido para criação da aplicação e registro das rotas.
- Rotas separadas em módulos dentro de `app_core/routes/`.
- Serviços e regras de negócio mantidos em `app_core/`.


## Sprint 24 - Correção noVNC/RFB

- Validação do noVNC passou a usar `static/novnc/core/rfb.js`.
- Corrigido caso em que o noVNC estava instalado, mas o sistema ainda procurava `vnc.html`.


## Sprint 23 - Wallboard, VNC e rotação

- Wallboard não troca mais filtros sozinho.
- Rotação só é ativada quando a URL possui `rotacao=1`.
- Restaurada lógica de senhas UltraVNC automáticas.
- Waitress passou a iniciar monitoramento em background.


## Sprint 22 - Modularização em app_core

- Módulos movidos para a pasta `app_core/`.
- Corrigidos imports e dependências internas.
- Estrutura da raiz ficou mais limpa.


## Sprint 21 - Modularização inicial

- Criados módulos para configuração, banco, autenticação, eventos, monitoramento, VNC e utilitários.


## Sprint 20 - Usuários com vários PCs

- Criada tabela de vínculo entre usuários e computadores.
- Um mesmo usuário de computador pode estar vinculado a vários PCs.
- Importação do Inventário TI cria/atualiza vínculos automaticamente.


## Sprint 19 - Importação do Inventário TI aprimorada

- Importação passou a ter pré-visualização antes de gravar.
- Criados campos técnicos próprios na tabela de computadores.
- Criados usuários importados como `usuario_computador`.
- Adicionadas opções para preservar ou atualizar dados existentes.


## Sprint 18 - Importação inicial do Inventário TI

- Adicionada tela para importar planilha `.xlsx`.
- Criada leitura inicial de dados técnicos e responsáveis.


## Sprint 17 - Método de acesso

- Adicionado modo de acesso por Host/Nome do PC, IP ou automático.
- Monitoramento, VNC e exportações passaram a respeitar o método escolhido.


## Sprint 16 - Relatórios e modularização inicial

- Exportações CSV, XLSX e PDF melhoradas.
- Criado serviço inicial para relatórios.


## Sprint 15 - Waitress

- Projeto preparado para execução com Waitress.
- Criado `run_waitress.py`.
- Ajustada inicialização para ambiente 24x7.


## Sprint 14 - Ordem dos filtros

- Padronizada ordem dos filtros como Categoria > Setor > Status > Ordenação.
- Adicionada ordenação dinâmica na tela Computadores e Relatórios.


## Sprint 13 - Categoria de computador

- Adicionado campo Categoria: Produção, Administrativo ou Outro.
- Campo Célula/Local passou a ter rótulo dinâmico.
- Filtros por categoria adicionados ao Dashboard, Computadores e Wallboard.


## Sprint 12 - Resumo em Computadores e Relatórios

- Adicionados cards de resumo dinâmico.
- Contadores atualizam conforme filtros.


## Sprint 11 - Filtros e ordenação automática

- Removido botão Aplicar do Dashboard.
- Filtros passaram a aplicar automaticamente.
- Adicionada ordenação no Dashboard e Wallboard.


## Sprint 10 - Validação de cadastro

- Adicionadas validações de host, IP, textos, porta e duplicidade.


## Sprint 9 - UltraVNC automático com cache de senha

- Adicionado suporte a até três senhas UltraVNC no `.env`.
- Banco salva apenas o slot detectado.
- Admin pode limpar cache de senha.


## Sprints 1 a 8 - Base do sistema

- Criada base Flask/SQLite.
- Criado Dashboard, Wallboard, Computadores, Usuários e Configurações.
- Adicionados filtros, layout escuro, permissões e primeiras correções visuais.