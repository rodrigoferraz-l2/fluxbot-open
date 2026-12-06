# Comparação de faturamento por código

Após “quanto faturei no código 30717027 em maio de 2026 pelo convênio Bradesco”,
o médico pode perguntar “e comparado com abril?” ou “compare com o mês anterior”.
Também aceita “compare o código 30717027 em maio de 2026 com abril de 2026”.

A resposta mostra os dois meses de realização, o convênio, os totais registrados e
a diferença (mês consultado menos base). Percentual usa a base de comparação e é
calculado apenas quando ela é positiva. São valores anteriores a impostos, rateio
e glosas, não repasse líquido. Registros não equivalem a atendimentos únicos.

A soma reutiliza a mesma rotina Decimal da consulta simples. Não multiplica por
quantidade, não elimina duplicatas e mantém valores negativos e zero. Ausência de
registros não vira zero: sem dados ou com valores inválidos, não calcula diferença.

A consulta exige CRM autenticado. O convênio é resolvido na união dos dois meses,
com correspondência exata ou escolha inequívoca; não troca de convênio quando um
mês está vazio. Escolher uma opção ambígua mantém os dois meses. Hospital e outros
filtros não suportados bloqueiam o resultado. A comparação usa o histórico privado
já existente da consulta por código, sem enviar conteúdo ao classificador externo.

Nesta entrega são dois meses, não intervalos livres, comparação anual ou contagem
de pacientes. O mês anterior atravessa janeiro/dezembro. Na continuação, mês sem
ano usa o contexto; anos explícitos aparecem na resposta. “Listar pacientes” volta
ao mês consultado. “E em março?” inicia a consulta desse mês, sem comparar.

Validação sintética inclui conversa em três turnos pelo webhook, isolamento de CRM,
convênio e código, duplicatas, quantidade distinta de um, base zero/negativa,
valores inválidos, ausência de registros, ambiguidade e filtros não suportados.
Não modifica bancos financeiros nem envia mensagens reais durante os testes.
