# Mapa de decisão: evolução do FluxBot para agente financeiro

## continuidade-contexto: Preservar o contexto financeiro em toda continuação
Blocked by:
Status: in-progress
Type: Prototype

### Question

Como garantir que frases curtas como “a queda em relação ao mês anterior” mantenham médico, objetivo, competência e mês de pagamento corretos?

### Answer

O primeiro ajuste foi preparado no branch isolado: a continuação de variação passa a usar o contexto já resolvido antes de cair no classificador geral. A suíte completa passou com 712 testes. Falta consolidar e repetir o cenário na conta real após publicação controlada.

## contrato-ferramentas: Transformar a IA em planejador com ferramentas seguras
Blocked by: continuidade-contexto
Status: open
Type: Prototype

### Question

Quais objetivos abertos o agente deve executar e quais ferramentas determinísticas cada objetivo pode chamar, sem permitir que o modelo invente números, SQL ou regras?

### Answer


## camada-semantic: Reutilizar a semântica para novas clínicas
Blocked by: contrato-ferramentas
Status: open
Type: Prototype

### Question

Quais entidades, métricas, períodos e regras devem ser configuráveis por clínica, mantendo a fórmula financeira e o isolamento por médico?

### Answer


## anomalias-gestao: Detectar anomalias e notificar a gestão
Blocked by: contrato-ferramentas, camada-semantic
Status: open
Type: Research

### Question

Quais sinais têm dados confiáveis no FluxBot/FluxBoard, quais limiares são aceitáveis e qual canal deve receber cada alerta?

### Answer


## fila-aprovacao: Ações com aprovação humana
Blocked by: contrato-ferramentas, anomalias-gestao
Status: open
Type: Prototype

### Question

Como representar uma sugestão de correção de fechamento, quem aprova, quais dados são exibidos e como registrar auditoria e rollback?

### Answer


## qualidade-loop: Medir qualidade e aprendizado contínuo
Blocked by: contrato-ferramentas
Status: open
Type: Research

### Question

Quais métricas devem acompanhar entendimento, contexto, precisão financeira, latência, custo, escalonamento e correções humanas?

### Answer

## Notes

Domínio: FluxBot e FluxBoard. Regras financeiras canônicas permanecem determinísticas; a IA interpreta, planeja e explica. Próximo ticket: consolidar a correção de continuidade e validar novamente na conta real antes de ampliar o piloto.
