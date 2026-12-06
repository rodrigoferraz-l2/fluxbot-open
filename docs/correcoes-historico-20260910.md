# Correções derivadas do histórico de perguntas

Código d6ddae5, publicado em 10/09/2026 às 22:20 BRT.

- H01: do/no ano reconhecido como ano relativo no ranking, incluindo ano passado
  e explícito; testes de resposta após contexto histórico e mensal.
- H02: relato de recebimento reconhecido sem registrar baixa bancária; repetição
  da pergunta sobre pendências recebe orientação diferente.
- H03: quando versus quanto esclarecido; contexto SQLite permite seguir com
  valor ou meses. Meses são competências com cirurgia diferente de zero no repasse,
  não datas de realização nem confirmação de recebimento.

Baseline 794; 11 casos novos e um contrato antigo substituído: não se exige mais
SEM_BAIXAS idêntico após “Esses eu já recebi”. Exige-se reconhecimento sem mutação
financeira. 804 testes passaram antes/depois em cópia equivalente isolada, com
rede bloqueada e dados sintéticos. Mesmas exclusões de test_bot_completo.py,
test_bot_completo2.py e test_bot_completo3.py dos testes de CI.

Três módulos publicados: ranking_consulta.py, esclarecimentos.py e webhook.py.
Base/artefatos conferidos por SHA256; import/startup/health aprovados.
Backup: /opt/fluxbot/backups/historico-20260910-1UedC2gM/.
Rollback restaura os três módulos, valida import e reinicia; não restaurar DB.
Cron e backup diário conferidos. Nenhuma alteração de fórmula, dado financeiro,
env, import ou chamadas adicionais de IA. Branch de correção enviada, sem merge na main.

## Reteste real aprovado

10/09/2026, 22:26 a 22:28 BRT. Oito mensagens na Olívia, pela conta de teste.
Frases digitadas sem acentos por limitação da automação. Respostas observadas no WhatsApp:

1. “Top convenios do ano”: competência 2026, BRADESCO SAUDE em primeiro,
   R$ 7.515,80, 23 registros. Não retorna mais o histórico geral.
2. “O que tenho de cirurgia faturada a receber?”: explica ausência de baixas bancárias.
3. “O que ainda nao recebi e devo receber nos proximos meses?”: orientação distinta,
   sugere conciliação administrativa e consulta de competência.
4. “Esses eu ja recebi”: reconhece o relato e explicita que não confirmou baixa
   bancária nem alterou registros financeiros.
5. “Quando faturei por cirurgia?”: pergunta se o objetivo é valor ou meses.
6. “valor”: R$ 0,00 na competência 2026-06, antes dos descontos, sem afirmar recebimento.
7. Repetição de “Quando faturei por cirurgia?”: esclarecimento reapresentado.
8. “meses”: lista 2024-11; 2025-02, 03, 04, 07, 08, 10, 11, 12;
   2026-01, 03, 04. Explica competência versus realização e recebimento.

H01/H02/H03 aprovados para estes comportamentos. Não equivale à aprovação geral
do produto. Ausência de mutação financeira é evidência da suíte anterior; neste
reteste não houve comparação de DB. Sem novo código/deploy nem envio aos médicos.

## Consolidação na main

Em 10/09, integração autorizada após o reteste. Base remota c2a8fd2 é ancestral
da branch de correção, sem commits concorrentes na main na verificação inicial.
804 testes passaram novamente em 11,53 s, com o isolamento e as exclusões acima.
Hashes de todos os arquivos versionados em bot, db e tests coincidem com a cópia
testada. Integração somente no Git, sem restart, import ou cópia para produção.

A VM difere do repositório em três arquivos não alterados nesta branch:
db/enviar_repasses.py e db/operacao.py têm pausas aleatórias adicionais;
db/operacao_extracao.py usa timeout 180 em vez de 300 e não encaminha a variável
da API de visão ao container. Essas diferenças foram preservadas, não avaliadas
como correções nem incorporadas. Conciliar antes de qualquer deploy integral.
Os demais módulos Python versionados em bot e db coincidem com a VM.
