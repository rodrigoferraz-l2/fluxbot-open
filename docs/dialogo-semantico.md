# Interpretação semântica de conversas

A camada é ativada por `DIALOGO_SEMANTICO=1`. A configuração padrão é desligada.
A triagem encaminha perguntas analíticas, pacientes e continuações do próprio
fluxo para a API do modelo já configurado; controle de conversa, autenticação e
consultas por código continuam com precedência. Não troca modelo, transporte,
banco ou links.

A ferramenta `decidir` recebe apenas mensagem atual e estado curado: objetivo,
período, pendência e aviso de cobertura já dado. Não recebe resultados de
pacientes, valores financeiros ou histórico bruto. Retorna um plano validado
por Pydantic, sem campos de CRM, SQL ou valores. O aplicativo injeta o CRM
autenticado ao executar a operação. Respostas e cálculos financeiros continuam
renderizados por código; esta entrega não gera explicações financeiras livres.

A referência (bruto, mês anterior ou indefinida) é distinta da ação. Quando ela
já foi resolvida, o aplicativo não repete pergunta de esclarecimento. “Recebi
pouco” não presume uma queda. Uma correção de “médicos” para “pacientes” mantém a
pendência e permite ranking, sem exigir o nome de um paciente individual.

Filtros de hospital/clínica/convênio/exclusões identificados na triagem são
bloqueados antes do modelo. A restrição persiste até remoção explícita, evitando
retornar um total mais amplo silenciosamente. Essa validação lexical não cobre
todas as formas possíveis de restrição em linguagem livre; a avaliação deve
continuar incluindo paráfrases. A ferramenta estruturada valida formato, não
prova compreensão semântica universal.

Ranking usa registros de procedimentos do médico autenticado, por competência
ou histórico. Não é contagem de atendimentos únicos. Sem código do paciente,
usa nome, com ressalva de homônimos. Registros sem nome não entram no ranking e
são informados. Não passa os nomes retornados ao modelo e omite o conteúdo nos
novos logs/histórico do FluxBot. Busca por nome e outros fluxos antigos continuam
com seu comportamento e telemetria próprios, fora de uma auditoria geral.

Não há preenchimento do cadastro sintético em produção. Se ele não tem detalhes,
a resposta informa que não pode produzir o ranking. Suprime sugestões automáticas
que desviam da conversa após ausência de dados ou pedido de esclarecimento.

## Validação e operação

`tests/test_dialogo_semantico.py` usa a flag explicitamente, API simulada e SQLite
temporário. A suíte geral roda com `DIALOGO_SEMANTICO=0` para impedir que testes
legados façam chamadas reais. Isso não desliga os testes próprios da nova camada.

`python scripts/avaliar_dialogo.py --live --env-file CAMINHO_PRIVADO` é opt-in,
usa perguntas sintéticas, avalia o planejador e suas guardas, não envia WhatsApp.
Não equivale a uma avaliação completa com médicos. Uma execução não prova
estabilidade; repetir os cenários e observar novos casos em uso.

Rollback: desativar `DIALOGO_SEMANTICO` e reiniciar retorna ao roteamento anterior.
Para reverter também renderização/sugestões, restaurar os arquivos do backup de
código. Nunca restaurar o banco financeiro para reverter esta feature.

## Verificação de 10/09/2026

Baseline isolada: 570 testes passaram. A avaliação real reproduziu 14/15,
com confirmação redundante no pedido explícito de ranking de pacientes.
A instrução agora distingue a ambiguidade de “médicos” da limitação de contar
procedimentos; uma guarda restrita a pedidos completos inequívocos evita
reconfirmar “pacientes”. Não amplia frases com filtros, negações ou mês explícito.

Após a correção: 575 testes passaram; 17/17 casos sintéticos passaram na API real.
Esses 17 casos avaliam o planejador diretamente, não a elegibilidade de toda
paráfrase no webhook. A suíte inclui integração simulada de contexto e privacidade.
Falta avaliação ampliada do fluxo completo antes de ativar a camada em produção.
O arquivo não existia em produção nesta verificação; a flag continua desligada.

## Fluxo completo e composição — 10/09/2026

Acrescentados 58 cenários de webhook com API simulada e banco temporário: ranking,
contexto, composição, troca de mês, esclarecimento, variação, correção de palavra,
filtros persistentes e regressões de confirmação. A triagem agora aceita pedidos
com “quem” e “registros”, antes avaliados apenas pelo planejador isolado.

“Explique meu repasse” pede composição; não exige escolher um comparador. O prompt
explicita essa distinção e a guarda corrige somente pedidos completos, com
referência ainda indefinida. Uma comparação já resolvida permanece respeitada;
“recebi pouco” continua podendo exigir esclarecimento.

Validação final: 633 testes passaram. Diagnóstico real do webhook à resposta:
16/16 turnos em oito conversas sintéticas, com banco temporário e transporte de
WhatsApp bloqueado. Incluiu a frase que havia falhado, mudança de período,
comparação, filtros, controle e isolamento do segundo médico sintético. É uma
amostra limitada, não demonstração universal de compreensão. Ainda sem ativação
em produção ou alteração de banco financeiro/planilhas.

## Piloto por médico

O webhook exige simultaneamente `DIALOGO_SEMANTICO=1` e o CRM autenticado na lista
`DIALOGO_SEMANTICO_CRMS` (separada por vírgulas). Lista vazia, CRM ausente, prefixo
parcial ou `*` não habilitam ninguém. A identidade vem do cadastro resolvido pelo
webhook, nunca de um argumento fornecido pelo modelo. Desligar a chave geral
retorna ao fluxo anterior. O piloto inicial é restrito à conta de teste da gestão.

A nova apresentação da composição também fica restrita ao fluxo semântico; o
roteamento e as sugestões dos demais usuários permanecem no comportamento anterior.
Validação do controle: 640 testes passaram, incluindo seleção exata e chave geral.
Não dispara WhatsApp nem preenche dados sintéticos na base real.

## Continuidade e escopo individual — 10/09/2026

“Quais pacientes realizaram esse código?” após faturamento mantém código,
período e convênio e volta à primeira página da lista. Filtros não suportados
permanecem bloqueados. O FluxBot responde somente pelos resultados do médico:
recusa total da clínica e resultados de terceiros, sem sugerir que remover
filtros concederia acesso institucional. Não foi criada consulta institucional.

Pergunta completa de ranking sem período, inclusive copiada com “3.” e aspas,
não herda mês retornado indevidamente pelo modelo. Mês explícito é preservado.
