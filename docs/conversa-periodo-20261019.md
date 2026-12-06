# Esclarecer período sem perder a conversa

Quando o médico pergunta sobre competência/pagamento após uma análise resolvida,
o sistema consulta os dados do próprio cadastro e responde diretamente, sem uma
nova chamada ao modelo. O esclarecimento mantém o objetivo (composição, variação,
conferência ou cobertura), formato e período da conversa anterior.

Perguntas completas reconhecidas nesta entrega:

- “Isso é competência ou pagamento?”
- “Esse mês é de competência ou de pagamento?”
- “Qual a competência desse repasse?”
- “Qual o mês de pagamento desse repasse?”

A resposta informa a competência e o mês de pagamento de referência. Explica que
esse campo não confirma crédito bancário. Não inclui valores nem dados de terceiros.
O mês é consultado novamente pelo CRM autenticado; contexto não substitui existência
do registro. Pagamento com múltiplas competências pede esclarecimento.

O reconhecimento é deliberadamente de pergunta completa. Pedidos mistos, filtros,
terceiros, pendências de esclarecimento e restrições persistentes seguem as guardas
existentes. A flag e a lista de CRMs do piloto continuam obrigatórias. A indicação
de esclarecimento é transitória e não entra no estado persistido.

## Validação

`tests/test_dialogo_periodo.py` testa a entrada pelo webhook, saída final e estado,
com SQLite sintético, transporte capturado e provedor simulado. Inclui sequência
pagamento → esclarecimento → comparação → resumo, retomada de conferência,
restrição persistente, pedidos mistos, contexto legado e isolamento do piloto.

Antes do ajuste, cinco cenários de esclarecimento falharam: com o modelo simulado
indisponível, a resposta era falha técnica em vez da informação já resolvível.
Isso comprova a dependência desnecessária da interpretação nesse fluxo; não é
benchmark de precisão do modelo real. O teste não mede qualidade de linguagem
natural fora das quatro formulações reconhecidas.

## Relação com o plano analítico

Incremento conversacional do plano `2026-10-19-flux-analytics-integrado`, antecipado
antes da extração do contrato comum. Não implementa P1–P7, não muda modelo, cálculo,
sync ou FluxBoard. Reversão é de código; dados financeiros não precisam ser restaurados.
