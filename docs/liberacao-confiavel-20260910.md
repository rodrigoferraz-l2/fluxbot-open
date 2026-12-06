# Preparação de liberação: 10/09/2026

Estado: pacote publicado no piloto existente, validação pelo WhatsApp pendente.

## Publicação autorizada, 10/09/2026 às 18:11 BRT

Código do commit `0d72737` instalado: `conferencia_repasse.py`, `dialogo_semantico.py`,
`controle_conversa.py`, `responder.py` e `webhook.py`. Os quatro arquivos preexistentes
coincidiam por SHA256 com a base auditada; nenhuma alteração concorrente sobrescrita.
Branch `fix/continuidade-pagamento-20260910` enviada ao remoto, sem merge na main.

Backup dos quatro arquivos anteriores na VM:
`/opt/fluxbot/backups/release-20260910-Wh9FC7F5/`.
Rollback: restaurar esses quatro arquivos, retirar o novo módulo da pasta ativa
para a pasta de backup, validar import e reiniciar. Não restaurar o banco financeiro.

Import validado antes do restart; serviço ativo e startup concluído. Health confirmou
SQLite, conexão WhatsApp aberta e API do modelo utilizável. Hashes dos cinco arquivos
instalados iguais aos validados. Suíte isolada antes e depois: 745/745 aprovados em
ambas; mesmos arquivos instalados, SQLite sintético e rede bloqueada.

Flag e lista do piloto preservadas, somente conta de teste. Correções compartilhadas
de identidade/cancelamento/encaminhamento também estão no serviço. Nenhum import,
sync, edição de valores ou disparo mensal. Backup SQLite diário confirmado em 10/09;
pendência preexistente de pg_dump do FluxBoard não alterada.

Validação na conversa não concluída: o Mac ficou bloqueado ao acessar o WhatsApp.
Foi solicitado desbloqueio ao usuário. Não foram enviadas mensagens de teste nesta
publicação. Não tratar health/pytest como comprovação de ponta a ponta na conta real.
As seções seguintes preservam o histórico anterior à publicação.

## Retomada autorizada: continuidade validada

Após autorização, adicionada a ação de conversa `retomar_conclusao`, distinta de
comparação e composição. A aplicação exige conferência anterior com mês resolvido,
rejeita retomada com outro período e reconsulta as evidências. Não reutiliza um
status antigo como prova de que os dados continuam corretos. Resposta curta preserva
divergências e limites de cobertura, sem repetir relatório financeiro.

Baseline 736 testes; após alteração 745 aprovados. Nove novas regressões cobrem
retomada, mudança de objetivo, período inválido e atualização dos dados.

Avaliação real do webhook até resposta/contexto, com SQLite sintético e transporte
interceptado: 16/16 turnos em duas rodadas de oito. Casos: pagamento setembro com
competência junho; conferência; confirmação da conclusão; mudança para descontos;
novo pedido de conferência com comparação; correção para maio; conclusão limitada
sem base anterior; cancelamento. Na segunda rodada, confirmação usa a paráfrase
“Então não achou erro?”. Chamadas com IA entre 874 e 1581 ms nesta amostra.

Este resultado fecha o desvio reproduzido abaixo, não certifica a auditoria inteira.
O pedido de descontos mudou corretamente de objetivo, mas recebeu um resumo agregado;
isso não comprova qualidade de explicação detalhada. Não houve WhatsApp real, deploy,
ampliação do piloto, alteração de banco produtivo nem avaliação de todos os achados.
Próximo passo: publicação controlada do pacote no piloto existente e validação de
transporte na conta de teste, mediante autorização.

## Alterações

- Verificação de telefone exige exatamente quatro dígitos ASCII nos dois caminhos.
- Caminho JID bloqueia após três erros de telefone; falha ao salvar vínculo não confirma identidade.
- Cancelamento explícito de análise/consulta/comparação não desativa cadastro e limpa contexto.
- Encaminhamento por frustração só é confirmado após sucesso HTTP, sem prometer prazo humano.
- Conceitos deixam de afirmar rateio invariável, natureza do imposto e crédito bancário sem evidência.
- Consulta mensal explicitamente por pagamento resolve `mes_referencia` antes de competência.
- Serviço somente leitura `conferencia_repasse` separa evidências do texto: cálculo canônico,
  reconciliação, cobertura e comparação com a competência imediatamente anterior.
- Planejador do piloto pode escolher conferência; entrada de repasse não depende mais
  de uma lista restrita de palavras analíticas. Médico fora do piloto continua no legado.

Não é a refatoração completa do agente. Permanecem rotas concorrentes, filtros persistentes,
herança de período em outros handlers, autenticação por resolução de nome a revisar,
execução concorrente, imports/sync e métricas de qualidade. Alertas proativos e correção
de fechamento com aprovação não foram implementados.

## Evidência

Base: 712 testes aprovados. Após alteração: 736 aprovados, incluindo 24 novos.
Execução em diretório temporário, SQLite sintético, namespace de rede bloqueado,
mesmas exclusões da CI para três scripts de integração opt-in.

Avaliação adicional com modelo real atravessou o webhook, classificador, consulta,
resposta e contexto; envio WhatsApp interceptado, banco sintético temporário.
Seis turnos planejados, interrompidos na primeira falha: dois aprovados, um reprovado,
três não executados. Não confundir com conversa real no WhatsApp.

1. `Quanto recebi em setembro de 2026?`: aprovado. Competência junho, referência setembro,
   mesmo existindo também competência setembro na base. Líquido sintético R$ 210,00.
2. `Tem algo anormal no meu repasse?`: aprovado. Conferência sem divergência aritmética,
   competência junho, comparação maio, ressalva sobre fonte e crédito bancário.
3. `E então, está tudo certo?`: REPROVADO. Desviou para variação.

Saída completa do caso reprovado:

```text
O líquido não mudou em relação à competência 2026-05.

Competência: 2026-06. Mês de pagamento de referência: 2026-09.
Anterior: R$ 210,00. Atual: R$ 210,00.
Os componentes também permaneceram iguais.
```

Contexto após a resposta:

```json
{"intent":"dialogo_semantico","params":{"mes":"2026-06","base_periodo":"competencia","objetivo":"variacao","formato":"explicacao"}}
```

Esperado: manter o objetivo de conferência e responder à confirmação com limites
da verificação. O prompt contém essa orientação, mas ela não foi respeitada nessa
execução. O teste com modelo simulado não detecta a falha de compreensão.

Próximo passo: corrigir preservação do objetivo de conferência, sem transformar
qualquer continuação em repetição automática; repetir avaliação reservada, incluindo
mudança real de objetivo, correção de período, divergência e falta de dados.
Pausa obrigatória após falha conforme procedimento de manutenção. Nenhuma publicação.
