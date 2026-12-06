# Descontos pedidos e resumo curto

Correção publicada em 10/09/2026 às 20:37 BRT, após autorização para todos os médicos.

## Publicação

Os dois módulos do commit `d8deb27` foram instalados, com hashes anteriores
conferidos contra a base e hashes novos iguais aos artefatos testados.
`DIALOGO_SEMANTICO_CRMS` passou a conter os 47 cadastros atuais, incluindo a conta
de teste. Não foi usado curinga: novos cadastros exigem inclusão na lista.
Nenhuma alteração em autenticação, CRM, dados financeiros ou permissões individuais.
Nenhum disparo em massa. Flag semântica continua ligada.

Backup dos dois módulos e da configuração privada na VM:
`/opt/fluxbot/backups/descontos-todos-20260910-1easj71u/`, diretório restrito.
Rollback: restaurar `analise_repasse.py` e `dialogo_semantico.py` em `bot/`, restaurar
`env.backup` como `.env` (modo 600), validar import e reiniciar `fluxbot.service`.
Não restaurar banco financeiro para reverter esta publicação.

Import antes do restart, startup, health SQLite/WhatsApp/modelo e hashes aprovados.
754 testes passaram antes e depois em cópia isolada equivalente, rede bloqueada e
SQLite sintético. Teste da configuração produtiva com planejador simulado confirmou
47 CRMs elegíveis e bloqueio de CRM ausente/não cadastrado. Backup diário SQLite
de 10/09 presente e cron configurado. Pendência anterior do backup do FluxBoard
não foi alterada.

Validação real no WhatsApp da conta de teste, 20:38 a 20:41 BRT: cinco turnos
aprovados. Setembro retornou junho; anomalia retornou conferência; confirmação
retomou conclusão limitada; “Agora explique quais descontos foram aplicados nesse
repasse” discriminou imposto, rateio e glosa; “Agora resume” voltou ao agregado.
Nenhuma mensagem foi enviada às contas dos demais médicos. Esta amostra comprova
o fluxo testado, não certifica todos os cenários de todos os cadastros.

O planejamento distingue formato de conteúdo solicitado. O campo booleano
`discriminar_descontos` vale somente para composição no turno atual. Não integra
o estado enviado ao modelo e não é herdado na pergunta seguinte.

Ao pedir quais descontos foram aplicados, a resposta inclui imposto, rateio e
glosa com valores registrados, mesmo em formato direto. “Agora resume” continua
agregado. Nenhum cálculo, consulta financeira, regra de competência ou acesso mudou.

## Validação

- Base original: 745 aprovados.
- Tentativa ampla anterior: 753 aprovados e um conflito com o resumo antigo.
- Após ajuste autorizado: 754 aprovados, sem modificar o teste antigo para acomodar
  a mudança. Nove novas regressões cobrem três formatos, glosa zero, isolamento,
  setembro como pagamento de junho e sequência conferência/conclusão/descontos/resumo.
- Suíte em diretório isolado, SQLite sintético, rede bloqueada e mesmas exclusões
  da CI para os três scripts `test_bot_completo*.py` opt-in.
- Sete chamadas adicionais ao planejador real, com contexto sintético de composição
  de junho e formato direto: todas corretas. Perguntas de identificação (“Agora
  explique quais descontos foram aplicados nesse repasse”, “Quais descontos tiraram
  do meu repasse”, “O que foi descontado do meu repasse”, “Resuma os descontos do meu
  repasse”) produziram discriminação. “Agora resume”, “Mais curto” e “Só o total dos
  descontos” produziram formato direto sem discriminação.

Os testes de webhook acima usam transporte e modelo simulados; as sete chamadas
reais avaliam somente planejamento, não entrega de WhatsApp. Essa preparação foi
feita antes da publicação registrada no início do documento.
