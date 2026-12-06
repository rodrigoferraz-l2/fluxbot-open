# Consistência das conversas

Continuações mensais curtas, como “e em maio?”, preservam a operação, o ano e os filtros suportados de rankings, procedimentos mensais, glosas detalhadas e campos financeiros. Um ano explícito substitui o anterior. Perguntas completas continuam pelo classificador. Contexto por código mantém seu fluxo próprio, com TTL e isolamento por médico.

Tipo, campo, ordenação e limite não são herdados ao trocar de operação. Períodos continuam compartilhados quando compatíveis; um mês explícito impede herdar um ano conflitante. O ano corrente é usado quando não há ano no contexto. Isto não resolve todas as referências temporais livres, nem muda a correspondência existente entre competência e pagamento.

A abertura de relatórios é determinística e usa o nome completo cadastrado. O corpo financeiro permanece intacto. Não há chamada ao modelo ou telemetria do conteúdo para gerar essa abertura. A classificação e a recuperação de conversas continuam usando IA. A data do prompt é construída em cada chamada, sem depender da data de inicialização do serviço.

Busca de paciente, procedimentos mensais/anuais e glosas detalhadas passam a omitir conteúdo nos novos registros de conversa e histórico, como já ocorria nas consultas por código. O registro de entrada é protegido após classificação; o de saída já nasce protegido. Logs antigos não são reprocessados. A classificação de entrada e outros caminhos de telemetria não são uma auditoria completa de privacidade.

A ajuda apresenta exemplos por código, convênio e realização, distingue faturamento de repasse e mantém comandos operacionais. Apenas uma sugestão é anexada à resposta.

Validação: testes sintéticos de continuação pelo webhook, privacidade de entrada/saída, troca de ano, preservação exata do relatório sem chamada ao modelo e regressão da suíte completa. Não são enviados WhatsApps reais durante esses testes.
