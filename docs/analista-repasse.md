# Primeiro fluxo de análise do repasse

Perguntas: “explique meu repasse”, “por que recebi menos?”, “como tenho repasse sem
atendimentos?”. Após uma consulta mensal: “por que caiu?”. Após explicação:
“e a diferença?” ou “e os descontos?”. Ajuda apresenta os exemplos.

Resposta determinística baseada em consulta somente leitura por CRM autenticado.
A composição mostra produtividade dividida pelo split do médico, cirurgia,
consulta e os descontos. Antes de atribuir contribuições, exige reconciliação
exata em centavos do bruto e do líquido. Inconsistências/valores ausentes exigem
conferência, sem alteração do banco ou explicação inventada.

Variação usa a competência imediatamente anterior, nunca pula mês ausente. Ordena
contribuições pelo impacto absoluto, mantendo sinais: redução de imposto aumenta
o líquido. Não atribui causas operacionais (agenda, atraso do convênio) sem dados.
Não utiliza o modelo para calcular valores nem transmitir os componentes.

Competência é a referência padrão e fica explícita. Um mês explicitamente pedido
como pagamento/pago/recebi é resolvido por mes_referencia; ambiguidade entre
competências exige especificação. Contexto passa a guardar a competência resolvida.
Só lê repasses finais, não repasses_preliminar. Links permanecem inalterados.

Cobertura consulta existência de procedimentos da competência. Ausência do
registro detalhado não implica ausência de atividade. A presença de linhas não
prova conciliação nem atendimentos únicos. O cadastro sintético incompleto não foi
preenchido em produção; os testes têm fixtures consistentes e inconsistentes.

Limites: primeiro conjunto determinístico de perguntas, não um analista universal.
Não aceita análise anual/intervalo livre, repasse líquido por código/convênio ou
causalidade operacional. O classificador geral existente permanece para outras
perguntas. Ainda há relatórios legados com rótulos de ticket/atendimentos a revisar.

Validação cobre composição, split, contribuição financeira, cobertura ausente,
CRM, períodos, inconsistência e conversa em dois turnos, sem WhatsApp real.
