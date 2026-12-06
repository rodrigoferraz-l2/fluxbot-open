# Sync analítico v1 (P2)

Depende do contrato P1/PR #18 e da migração `20261019172118_analytics_projection.sql`
no FluxBoard. Não ativado em produção. O caminho existente continua padrão;
somente `analytics=True` usa a RPC transacional. Não há flag global que amplie
automaticamente uma carga histórica.

## Uso e ordem

1. Validar/aplicar schema aditivo no ambiente escolhido e conferir os testes RLS.
2. Disponibilizar leitor tolerante (legado sem projeção → indisponível).
3. Executar prévia com SQLite explicitamente pertencente à clínica de destino:

```text
python scripts/sync_analytics.py --clinic UUID --sqlite CAMINHO --competencia 2026-07
```

4. Revisar escopo/erros. Aplicação exige `--apply` e credenciais server-side no
   ambiente (`SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`). O script não carrega `.env`,
   não envia WhatsApp e não publica no Board por padrão.
5. Readback da RPC confere identidade, períodos, valores, projeção e contagem dos
   detalhes na mesma transação. Um timeout é resultado desconhecido, não sucesso;
   não há retry automático. Repetição por chave única não duplica pais/detalhes.

Uma competência é obrigatória; `limit` e status preliminar são rejeitados. O SQLite
atual é de clínica única; cabe ao operador selecionar o arquivo correto. Não há
descoberta de clínica por linha nem autorização derivada do texto do médico.

## Consistência

Uma transação de leitura SQLite fixa repasses, mês anterior e detalhes. O digest
SHA-256 cobre versão, clínica/CRM, competência, referência, valores financeiros de
entrada e contagem de procedimentos. Não é hash de PDF ou de pacientes. Valores
são normalizados como strings Decimal antes do JSON canônico. Alteração de valores,
referência ou contagem muda a versão; rótulos de pacientes não participam do digest.

`analytics` contém versão, digest atual, digest da base e os resultados P1 de
composição/variação. A base pode faltar ou não reconciliar: não apresentar uma
comparação válida nesse caso. Um valor atual inválido/reconciliação divergente impede
a gravação desse repasse. Os outros repasses da competência podem concluir; o resumo
informa sucesso/erro por registro, sem alegar atomicidade da competência inteira.

A RPC `sync_analytics_repasse` é SECURITY INVOKER e executável apenas por service_role.
Grava pai, substitui detalhes e publica projeção dentro de uma única transação.
Lock por clínica/CRM/competência serializa chamadas opt-in concorrentes. Falha nos
detalhes reverte também o pai. Metadados de PDF existentes não são sobrescritos;
doctor_id só é alterado se resolvido pelo adaptador.

Triggers invalidam a projeção quando um escritor legado muda valores/período/status
ou detalhes. O leitor compara o digest da base com o repasse-base atualmente
sincronizado e validado. Se a base mudou ou não foi sincronizada, suprime a variação.
O timestamp identifica a sincronização, sem prometer atualização instantânea.

Datas ausentes (`null`, vazia ou só espaços) viram `null`. Datas não vazias inválidas
são erro, inclusive na prévia. A validação acontece antes da chamada de gravação.

## Verificação e limites

`tests/test_analytics_sync.py` cobre prévia sem cliente, escopo, datas, falha da RPC,
readback divergente e reprodução da fixture. A prova real de rollback/RLS fica no
pgTAP do PR correspondente do Board. Mocks não comprovam transação PostgreSQL.
Fixtures `analytics-v1.json` e `analytics-sync-v1.json` são cópias idênticas nos dois
repos; a segunda é reproduzida pelo teste Python e consumida pelo parser TypeScript.

Sem migração produtiva, resync histórico, mudança de modelo, alertas ou telas nesta
unidade. Voltar ao caminho legado desativa o escritor novo; as colunas nullable
podem permanecer. Escrita legada invalida projeções modificadas até nova carga.
