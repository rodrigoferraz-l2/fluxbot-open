# Prova de análise com ferramentas

`agente_anomalias.py` é experimento isolado, não integrado ao webhook. Usa Pydantic
AI 2.42.0 já instalado no venv experimental. Executar apenas no ambiente autorizado:
lê agregados da conta de teste 999001 em modo read-only, sem dados de pacientes,
e mantém fixtures sintéticas em memória. Reutiliza o cálculo do checkout isolado.
Credencial Anthropic deve chegar por ambiente, nunca por argumento ou código.

Oito turnos finais acertaram categoria, mas a revisão humana **reprovou a prosa**:
confusão competência/pagamento, efeito do rateio e suspeita indevida da defasagem
canônica. `status_correto` mede somente a categoria, não aprovação conversacional.
As primeiras rodadas falharam no contrato de evidências e na coleta de uso do SDK;
o código contém os ajustes. Não é teste reservado nem prova de ganho do framework.

Sem publicação. Para integração, faltam validação de afirmações, resolução temporal
completa, defesa de escopo ponta a ponta e teste de transporte. O comparativo com o
legado é qualitativo a partir do teste anterior, não A/B dos oito turnos.
