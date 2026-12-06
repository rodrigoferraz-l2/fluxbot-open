# Testes contínuos

O workflow `Testes do FluxBot` executa a suíte pytest em pushes e pull requests para
main, com Python 3.12 e credenciais sintéticas. Não recebe secrets de produção e não
publica o serviço. Actions externas estão fixadas por SHA.

Os três scripts manuais `test_bot_completo*.py` ficam fora da coleta porque executam
integrações externas. Os testes de webhook da suíte normal simulam o envio. Avaliação
do modelo com promptfoo continua separada, ainda sem CI, pois envolve custo e
variabilidade da API.

Sucesso deste workflow é evidência de teste, não proteção automática de branch.
Exigir o check para merge depende de configurar regra de branch separadamente.
O procedimento de deploy continua exigindo validação instalada e saúde do serviço.
