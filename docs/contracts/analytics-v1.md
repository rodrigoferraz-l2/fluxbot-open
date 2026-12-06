# Resultado analítico v1

Implementação da extração P1 do plano integrado, sobre o PR #17 (`c45d2be`).
O consumidor atual é `bot/analise_repasse.py`. O futuro sincronizador pode chamar
`db.analise_repasse.analisar_repasse()` e serializar `ResultadoAnalise.to_dict()`
sem importar configuração, `.env`, LLM, webhook ou transporte.

## Fronteira e identidade

O domínio recebe mappings de registros **finais e já autorizados**, não uma conexão
ou texto de usuário. O chamador resolve identidade, clínica e período antes de chamá-lo.
A fachada `responder_analise(conn, crm, intent)` continua consultando `repasses` pelo
CRM autenticado. Não consulta `repasses_preliminar`. Pagamento ambíguo continua pedindo
competência; a ausência do mês anterior não autoriza usar outro mês disponível.

O resultado não é credencial de acesso. Não inclui CRM, clínica, nome, pacientes,
token ou campos extras do registro. O adaptador futuro precisa vincular o resultado
ao repasse autorizado e aplicar os guards/RLS; o módulo puro não substitui autorização.
A comparação rejeita CRM diferente e competência que não seja o mês anterior.
O SQLite atual não tem clínica por linha de repasse; isolamento multi-clínica do Board
continua sendo responsabilidade de P2/P3, sem validação nova nesta unidade.

## Campos de saída

| Campo | Significado |
|---|---|
| `versao_contrato` | Inteiro `1`; consumidores futuros devem rejeitar versões incompatíveis |
| `metrica`, `versao_metrica`, `moeda` | `repasse_liquido`, `tope-legado-v1`, `BRL` |
| `operacao` | `composicao`, `variacao`, `cobertura` ou `periodo` |
| `competencia`, `pagamento_referencia` | Períodos distintos; referência ausente é `null`, nunca derivada |
| `disponibilidade` | `disponivel`, `ausente`, `divergente`, `invalido`, `base_ausente`, `base_divergente` ou `base_incompativel` |
| `reconciliacao` | `conferida`, `nao_avaliada`, `divergente` ou `invalida` |
| `atual`, `base` | Valores reconciliados e períodos, ou `null` |
| `competencia_base`, `delta` | Mês anterior esperado e diferença absoluta de líquido; `null` sem comparação válida |
| `quantidade_registros` | Lançamentos detalhados, nunca atendimentos únicos; `null` quando não consultado |
| `avisos` | Códigos sem narrativa gerada por modelo |

`atual` e `base` contêm `competencia`, `pagamento_referencia`, `bruto`, `liquido`
e `componentes`. Cada componente tem `id` estável, `rotulo` e `valor` com sinal:
receitas positivas, descontos negativos e ajustes de arredondamento quando comprovados.
IDs: `produtividade_medico`, `cirurgias`, `consultas`, `impostos`, `rateio`, `glosas`,
`arredondamento_bruto`, `arredondamento_liquido`. Não inferir o ID pelo rótulo.

Valores monetários são strings decimais com duas casas, preservando precisão no JSON.
Zero e negativo são válidos; não significam ausência nem dívida. Não há percentual
de variação, evitando divisão por base zero. Na comparação, `atual` pode existir
quando a base falha, mas `base` e `delta` ficam nulos e `disponibilidade` informa o erro.
O consumidor não deve apresentar essa situação como comparação concluída.

`conferida` significa apenas que componentes somam aos totais do registro. Não é
conciliação de procedimentos, validação da origem, confirmação bancária ou reprodução
integral da regra de importação. `cobertura` e `periodo` não avaliam valores financeiros
e retornam `reconciliacao=nao_avaliada`, com `atual/base/delta` nulos.

Avisos: `pagamento_nao_confirma_credito`, `cobertura_nao_avaliada`, `sem_detalhamento`,
`registros_nao_sao_atendimentos`, `causas_operacionais_nao_comprovadas`.
Ausência do registro retorna `ausente`, sem valores. Dados monetários inválidos não
produzem resultado parcial. Domínio e dataclasses são uma API interna tipada, não um
parser de JSON não confiável; a validação do escritor/leitor externo entra em P2.

## Regras preservadas

As funções de componentes e conferência foram movidas sem alterar a aritmética.
`db/calculo_repasse.py` permanece intacto: float/round canônicos continuam sendo a
referência para identificar ajustes. Decimal é usado na composição/apresentação,
como antes; não substitui silenciosamente o arredondamento do importador.
Só ajustar centavos quando todos os valores reproduzem o cálculo original.

O estado conversacional continua carregando somente a competência resolvida e os
parâmetros existentes. Não adicionamos cópia de valores financeiros ao estado.
A renderização mantém os textos e os avisos anteriores.

## Evidências reproduzíveis

- `tests/fixtures/analytics-v1.json`: três competências sintéticas, incluindo centavo.
  Valores esperados explícitos; canônica para o futuro consumidor Board.
  SHA-256 dos bytes UTF-8/LF:
  `e35d6fc5666d94018ad2cd946d634be5974e0017dc3a4be4e650ccd766d9dac5`.
- `tests/test_analise_contrato.py`: 18 casos de valores, base ausente/zero/negativa,
  identidade/período incompatíveis, erros, cobertura e import sem dependências externas.
- `tests/fixtures/analytics-texto-v1.json`: 22 respostas e estados capturados de
  `c45d2be` antes da extração. `test_analise_compatibilidade.py` exige igualdade exata.
- Regressões existentes de webhook, semântica, replay e arredondamento continuam aplicáveis.

O teste de cobertura desconhecida falhou inicialmente (`0` em vez de `None`), depois
passou com o contrato corrigido. Os snapshots passaram antes e depois; não são uma
alegação de falha prévia do produto.

## Sequência restante

P0 foi executado para o Bot; baseline, fixtures multi-clínica/perfil duplo e checks do
Board ainda não foram executados. A fixture só será copiada ao Board quando houver
um consumidor que a valide. P1 extrai composição/variação e a conferência de soma;
o fluxo separado `bot/conferencia_repasse.py` mantém seu comportamento.

P2 ainda precisa adicionar projeção opcional, digest das entradas e das duas bases,
instante de sincronização, validação de schema, tratamento de defasagem e migração.
P3 inclui apresentação e links autenticados. Não existe endpoint novo, sync de
projeção, migração, ativação no Board ou deploy nesta entrega. Reversão apenas de
código, sem restauração de dados. A validação com LLM e WhatsApp reais não foi feita.
