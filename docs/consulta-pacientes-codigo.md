# Pacientes do médico por código de procedimento

O médico pode consultar os registros de seus pacientes por código de procedimento.
O CRM usado na consulta vem do cadastro ativo resolvido pelo servidor. Um CRM ou
uma alegação de acesso administrativo na mensagem não altera esse escopo.

Exemplos:

- `quais pacientes meus fizeram o código 30717027?`
- `30717027 em abril de 2026`
- `pacientes do 30717027 em 2025`
- `ver mais`
- `pacientes do código 1010` (código local explícito)

A resposta mostra cinco registros por página, com paciente, data de realização,
descrição do procedimento e convênio. Informa o número de registros e de pacientes
identificados distintos. Uma linha não é tratada como uma cirurgia única.

Sem período explícito, a consulta cobre todo o histórico disponível do médico.
Mês e ano filtram `data_realizacao`, não competência nem pagamento. Mês sem ano
usa o ano atual, informado no cabeçalho. Intervalos e datas diárias não são
suportados nesta etapa; o bot pede um único mês ou ano de realização.

## Implementação

- `db/codigos.py`: normalização de inteiros, floats integrais e textos com sufixo
  decimal nulo; preserva zeros à esquerda em códigos textuais.
- `db/importar_procedimentos.py`: normaliza o código nas importações de cirurgias
  e consultas, preservando os valores e a quantidade.
- `bot/procedimento_codigo.py`: classificação determinística, SQL parametrizado
  com CRM obrigatório, formatação e paginação estável por data, paciente e ID.
- `bot/intent_regex.py`: reconhece a nova intent `pacientes_por_codigo` sem modelo.
- `bot/responder.py`: resolve o médico ativo e passa apenas o CRM desse cadastro.
- `bot/webhook.py`: trata continuação antes da classificação geral, conserva o
  filtro de saída `filtrar_cross_tenant` e guarda código, período e página no
  contexto existente, por telefone e com validade de dez minutos.
- `bot/estado.py`: omite o conteúdo desta intent no log de mensagens.
- `tests/test_procedimento_codigo.py`: testes de classificação, SQL, importação,
  autorização, contexto e privacidade no fluxo do webhook.

Uma consulta nova por código começa na primeira página e não herda períodos de
outras perguntas. O contexto desta busca também não é herdado pelas outras
intents. Sem contexto válido, `ver mais` pede que o médico envie o código novamente.

## Dados e privacidade

As consultas leem `procedimentos` sem restringir a cirurgia. Registros históricos
com `.0` são comparados usando a mesma normalização das importações futuras. Não
há migração, reimportação nem atualização do banco para ativar essa compatibilidade.

Pacientes distintos são contados por `cod_paciente`; na ausência dele, pelo nome
normalizado com trim e maiúsculas. Registros sem ambos não entram nessa contagem.
Isso não faz deduplicação clínica: um paciente registrado ora com código, ora sem
código, pode ser contado duas vezes, e homônimos sem código podem ser agrupados.

A lista é um template determinístico. Entrada e saída desta consulta são
substituídas por um marcador sem nomes no histórico conversacional; o conteúdo da
resposta também é omitido no log de mensagens. Assim, perguntas posteriores não
reenviam esta lista ao modelo por meio do histórico. O contexto contém parâmetros,
sem nomes de pacientes. Telemetria do modelo não é chamada neste fluxo.

O comportamento existente de resolução de identidade permanece. Esta mudança não
cria acesso global nem usa `NUMERO_GESTAO` para conceder privilégios.

## Escopo

Não inclui consulta administrativa global, acomodação, papel na equipe ou valor
pago pelo convênio. Não altera cálculo ou semântica do repasse. A investigação das
fontes para esses campos não fez parte do escopo final aprovado.

A ativação no WhatsApp usa deploy dos arquivos de classificação, resposta, contexto e consulta. Não requer migração nem reimportação do banco.

## Validação em 2026-09-08

`/usr/bin/python3 -m pytest tests/ -v`: 371 testes passaram antes da mudança;
426 passaram depois, incluindo 55 novos. Ambos os resultados têm o mesmo aviso
preexistente de compatibilidade entre urllib3 e LibreSSL no Python local.

Os testes usam dados sintéticos e conexões locais isoladas, incluindo dois médicos
consultando o mesmo código, histórico `.0`, zeros à esquerda, valor zero,
normalização na importação, data de realização diferente da competência, expiração
de contexto, paginação pelo webhook e omissão de nomes em logs e histórico.


## Integração em 2026-09-09

Integrada à versão com normalização TUSS22. A consulta tolera o sufixo histórico
`.0`; códigos locais curtos exigem o marcador explícito `código` ou `cód. proc.`.
O importador mantém nomes originais e referência TUSS, e preserva o texto recebido
quando um código não pode ser normalizado.

441 testes passaram na cópia isolada do repositório, incluindo 59 desta consulta.
Os três scripts manuais `test_bot_completo*.py` ficam fora da coleta porque chamam
serviços externos durante o carregamento. Os testes do webhook usam envio simulado;
nenhuma mensagem real a médicos é necessária para validar o fluxo.


## Faturamento por código

Perguntas como `qual meu faturamento do código 30717027 em abril de 2026?`
retornam a soma de `vlr_repasse` dos registros do médico identificado, por data de
realização. Sem período, usa todo o histórico disponível. A resposta informa o
número de registros e o total antes de impostos, rateio e glosas. Não calcula
líquido por procedimento nem multiplica o valor pela quantidade.

A soma usa Decimal, conserva duplicidades, zeros e valores negativos. Se houver
valor inválido, não apresenta uma soma incompleta como total confirmado. Código
sem registros recebe resposta de ausência, distinta de um total de zero.

Depois de listar pacientes, `e o total?` conserva o código e o período. Depois do
total, `listar pacientes` começa a listagem na primeira página. O contexto expira
em dez minutos. CRM sempre vem do cadastro ativo, nunca da mensagem.

A consulta financeira usa template e não chama o modelo. Conteúdo omitido dos
logs e histórico conversacional, como na listagem. Nenhuma migração financeira
ou reimportação é necessária. O preliminar permanece fora da base ativa do bot.

Validação: 451 testes passaram na cópia isolada, incluindo cenários financeiros,
isolamento por médico, contexto e webhook com envio simulado. O cenário de valor
inválido usa texto não numérico no SQLite de teste, preservando a restrição NOT NULL.

## Prioridade e contexto, revisão de 09/09/2026

Parar, falar com gestão e menu têm prioridade sobre códigos presentes na mensagem.
Parada e encaminhamento encerram o contexto da consulta. O encaminhamento só
confirma envio após resposta HTTP bem-sucedida; em falha informa o contato sem
prometer retorno da equipe.

Pedidos de pacientes com “total” no nome do procedimento permanecem listagens.
“E em maio?” conserva código, operação e ano do período anterior, reiniciando a
paginação. Um ano explícito substitui o período anterior.

Filtros adicionais detectados, como convênio, hospital ou paciente específico,
bloqueiam a execução. O bot explica a limitação e não apresenta um total geral
como se estivesse filtrado. A pendência persiste nas continuações. “Sem filtros
adicionais” permite consultar todos os registros do código/período; uma nova
consulta com código explícito inicia novo escopo. Respostas informam que abrangem
todos os convênios. Esta revisão não implementa o filtro de convênio.

475 testes passaram na cópia isolada, incluindo as regressões da auditoria,
continuidade de filtros pendentes e encaminhamento com sucesso/erro/timeout.
Nenhum envio real é usado nos testes.

## Convênio implementado em 09/09/2026

A etapa seguinte implementa o filtro efetivo por um convênio, substituindo a
limitação descrita na revisão anterior. Exemplos:

- `faturamento do código 30717027 só da Unimed em abril de 2026`
- `pacientes do código 30717027 pelo convênio Bradesco Saúde em 2026`
- `só Unimed` após uma consulta por código
- `todos os convênios` para remover o filtro atual

O filtro vale para total, contagem, pacientes e paginação. Continua ativo em
`e o total?`, `listar pacientes`, `ver mais` e troca de período. Uma nova consulta
com código explícito inicia novo escopo.

Os nomes são resolvidos exclusivamente entre os registros do médico autenticado,
para aquele código e período. Correspondência exata ignora caixa, acentos e
pontuação. Um nome parcial com uma única opção usa essa opção e mostra seu nome
completo. Havendo várias, o bot pede escolha antes de calcular, sem somá-las.
A escolha pode ser o nome oferecido ou `convênio NOME COMPLETO`. REAL BRADESCO
continua separado de BRADESCO SAUDE. Não há aliases globais ou edição na origem.

Convênio não encontrado não remove silenciosamente o filtro. Pedidos com múltiplos
convênios, exclusões, hospital ou paciente específico continuam bloqueados quando
detectados. A consulta não altera valores ou status, e junho preliminar permanece
fora da base ativa do bot.

483 testes passaram na cópia isolada, incluindo soma filtrada, duplicidades,
convênio exclusivo de outro médico, escolha de nomes ambíguos e preservação de
contexto pelo webhook com envio simulado.
