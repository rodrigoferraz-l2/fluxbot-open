# Proteção de repasses comunicados

Os importadores `importar_tudo` e `import_repasses` calculam primeiro o lote da
competência e verificam registros com `mensagem_enviada=1` antes de gravá-lo. A
transação de escrita bloqueia concorrência durante a verificação e a gravação.
Alteração de qualquer componente financeiro em centavos, mês de referência ou
contagem de procedimentos bloqueia o lote inteiro. Ausência na nova fonte também
exige revisão. Reimportação idêntica é permitida e preserva o indicador de envio.

O erro informa o caminho de um JSON privado em `revisoes_repasses/`, ao lado do
SQLite. Contém valores anterior/proposto, campos divergentes e SHA-256 dos XLSX.
Diretório criado com modo 700 e arquivo 600. Repetir a mesma proposta gera o mesmo
nome de arquivo. Não copiar esse conteúdo para logs, Brain ou repositórios.

O bloqueio interrompe o caminho normal antes do sync posterior; não executa sync,
reimportação ou envio por conta própria. Competências anteriores do mesmo comando
podem já ter sido processadas, pois a unidade transacional existente é a competência.

## Revisão legítima

Conferir fonte e proposta; preservar backup; preparar correção específica versionada
com valores esperados e justificativa; validar em cópia isolada e reconciliar bot e
painel antes de qualquer comunicação. Não limpar `mensagem_enviada` para contornar a
trava. Esta entrega não implementa aprovação automática ou tela de revisões.

## Limites

Protege os agregados nas duas entradas de importação citadas. Não substitui auditoria
por linha de procedimentos, nem impede SQL manual ou scripts de migração. Variação
percentual derivada continua no cálculo existente e não participa desta comparação.
A revisão completa do pipeline permanece pendente, incluindo atomicidade entre meses,
trilha de aprovação e integração da fila com o gestor. Não há alteração em cálculos,
valores, duplicatas ou status preliminar como parte do deploy desta proteção.
