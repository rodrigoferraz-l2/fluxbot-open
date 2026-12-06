# Normalização de procedimentos por código

O importador de consulta/cirurgia e o sync usam correspondência exata com os 224 códigos auditados da TUSS 22, versão ANS 202605. A referência versionada contém a origem e o hash do arquivo oficial. Nomes equivalentes em caixa, acentos e pontuação são preservados. Não há aproximação de códigos ou inferência pelo texto.

O campo original e a versão da referência acompanham os nomes normalizados. Códigos locais, ausentes, fora de vigência e tipos diferentes de consulta/cirurgia permanecem como recebidos. O código `1010` é contextual e não recebe mapeamento global. Novos códigos precisam de revisão da referência.

## Migração aprovada

- Histórico SQLite: 8.348 nomes.
- Cópia preliminar de junho: 1.136 nomes, sem importar os procedimentos para o banco ativo do bot.
- FluxBoard: 9.484 nomes, que correspondem aos mesmos atendimentos das duas fontes.
- Os 38 casos pendentes do FluxBoard e os nomes já equivalentes não são atualizados pelo lote. O código no destino é preenchido neste lote apenas para os registros corrigidos. Importações/sync futuros transportam os códigos reconhecidos.
- Nenhum atendimento é excluído ou deduplicado. Repasses, valores, quantidades, IDs e status são preservados. Junho continua preliminar.

## Execução

Aplicar primeiro as migrations `0018_procedure_provenance.sql` e `0019_fix_procedure_manifest_validation.sql` do FluxBoard. Os dois scripts versionados em `scripts/migracao_2026_09_09_*tuss.py` executam validação por padrão e exigem `--apply` para gravar.

O script SQLite exige `--expected 8348` no banco histórico ou `--expected 1136 --competencia 2026-06` na cópia preliminar. Cria backup privado antes de gravar, mantém auditoria por ID, usa transação e compara todos os demais campos de todas as tabelas, além do líquido por médico. Reaplicação não modifica nomes novamente.

O script FluxBoard recebe o manifesto privado aprovado, com fingerprints de ligação, código, nome e quantidade por grupo. O manifesto não deve ser publicado no Git. A função exige correspondência e cardinalidade exatas, bloqueia corridas com o sync e compara IDs, campos financeiros, repasses completos e todos os registros fora do lote. Originais são guardados em tabelas privadas sem acesso de médicos/gestores. Não executar sync completo para aplicar esta migração.

## Reversão

SQLite: mesmo comando com `--rollback --apply`, antes de qualquer reimportação. O script recusa restaurar linhas modificadas após a migração. Alternativa operacional: restaurar o backup com o serviço parado, após avaliar alterações posteriores.

FluxBoard: executar `select public.rollback_procedure_normalization('tope_tuss22_202605_20260909');` somente como administrador/service role. A função verifica cada ID e conteúdo, recusa conflitos e restaura apenas os quatro campos de identificação. Não exclui atendimentos.

## Validação e limites

Suite isolada: 382 testes passaram, incluindo duplicidade preservada, exceções, vigência, reaplicação, rollback e aborto ao detectar alteração de um centavo. Os três scripts manuais `test_bot_completo*.py` foram excluídos da coleta por executarem chamadas externas no carregamento.

A referência por código não comprova que todos os códigos foram extraídos corretamente dos PDFs históricos. O filtro visual por código no FluxBoard é uma entrega separada; esta mudança prepara a persistência.
