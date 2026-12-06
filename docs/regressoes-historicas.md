# Regressões permanentes de perguntas históricas

Atualização: 10/09/2026. Suíte 804 antes, 817 depois. Treze novos casos em
tests/test_historico_medicos.py, executados pelo workflow pytest já existente.
Somente testes e documentação; nenhum módulo de produção modificado.

## Contratos cobertos

| Pergunta ou sequência histórica | Asserção na resposta final |
|---|---|
| Top convênios do ano | Ano, líder, exclusão de outro ano e outro médico; já existente |
| Cirurgia a receber → próximos meses → Esses eu já recebi | Respostas distintas, reconhecimento, repasses intactos; já existente |
| Quando faturei por cirurgia? → valor/meses | Esclarecimento, valor/período correto, CRM restrito; já existente |
| liste pacientes que apresentaram o codigo 30717027 | Com dados: nomes sintéticos, sete registros, quatro pacientes; sem dados: ausência restrita ao CRM |
| nome do paciente com cod 30717027 | Mesmas verificações, incluindo exclusão de paciente de outro médico com o mesmo código |
| Será pago que mês ? → No caso esse será pago em agosto | Contexto junho mantido, referência setembro, sem adotar agosto nem afirmar crédito |
| Produção de maio feita em agosto, correto? | Ano 2026 explicitado na variante permanente; ciclo de três meses sem afirmar crédito |
| Participação → 2 | Explicação da composição individual, depois esclarecimento do número sem inventar menu |
| Não, está tudo bem / Obrigado / vou falar contigo no teu | Encerramento, contexto limpo, cadastro continua ativo |
| ok → ia testar → capacidade de procurar paciente por código | Confirmação breve, convite a testar, pedido de código sem antecipar dados |
| Um relatório de glosas | Continuação do ano 2025, total zero e positivo R$ 40,00; exclui outro ano e outro CRM |

## Método e limites

Os novos casos passam pelo processamento do webhook, consultas SQLite e captura
da mensagem de saída. Transporte e verificação de identidade são interceptados:
esses testes não validam autenticação nem entrega WhatsApp. Banco temporário com
dados sintéticos; rede bloqueada. O classificador geral é configurado para falhar
se chamado nas rotas determinísticas, não para devolver a intenção esperada.
Datas/contextos iniciais explícitos eliminam dependência do dia da execução.

O teste de glosas começa com contexto anual conhecido. Não comprova compreensão
da primeira pergunta livre nem relatório detalhado por motivo/procedimento.
O teste do ciclo começa com competência conhecida, não com saudação/repasse.

Não afirmar cobertura automática integral das 27 mensagens da auditoria. Permanecem
fora desta extensão os encadeamentos completos começando com a saudação, o pedido
livre inicial de glosas, a troca fevereiro → junho e a lista histórica de todas
as cirurgias. Há testes parciais dessas capacidades em outros arquivos; isso não
substitui o replay dessas sequências com o modelo real. A pergunta institucional
tem regressão de classificação existente, não foi promovida aqui a novo caso final.

Perguntas futuras devem ganhar um caso com período e CRM adversários, resultado
esperado independente da saída observada e verificação do texto enviado. Nunca
copiar nomes, telefones ou registros financeiros de terceiros para fixtures.
