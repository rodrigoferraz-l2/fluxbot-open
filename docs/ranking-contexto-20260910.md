# Ranking e contexto: publicação de 10/09/2026

## Ajustes publicados às 21:58 BRT

8a00734: reconhecimento de cdigo/cdigos no ranking e exclusão de produtividade
agregada/não identificada do ranking de procedimentos, com aviso de cobertura.
Produtividade com código e procedimento identificado continua elegível.
Nenhuma mutação financeira, alteração de fórmula ou nova chamada de IA.
784 testes no baseline; dez novos; 794 passaram antes/depois em ambiente isolado
com as mesmas exclusões de integração abaixo. Import, hashes, startup e health OK.
Backup do módulo anterior: /opt/fluxbot/backups/ranking-ajustes-20260910-p6HN0LYW/.
Rollback restaura ranking_consulta.py, valida import e reinicia, sem restaurar DB.
Três turnos reais às 21:59 aprovados: cdigo→ranking abril; histórico mais realizados
245/12/7 sem agregado; setembro→junho com líquido preservado.
Limite: correção lexical específica, não tolerância geral a erros de digitação.

## Publicação anterior

Código: f21bd2b, branch fix/continuidade-pagamento-20260910, sem merge na main.
Publicação: 21:36 BRT. Oito módulos, hashes da base e artefatos conferidos, import,
startup e health DB/Evolution/modelo aprovados. Habilitação dos 47 cadastros inalterada.

784 testes aprovados antes e depois em cópia equivalente com banco sintético e rede
bloqueada. Excluídos test_bot_completo.py, test_bot_completo2.py e test_bot_completo3.py,
scripts de integração que acessam serviços externos, conforme suíte de CI.
As cinco regressões iniciais foram corrigidas sem remover asserções existentes.

Cobertura nova: critério, direção, limite, período e isolamento de ranking; código
pendente; troca do referente; cancelamento sem opt-out; painel; sequência real do
webhook ranking→painel→mês; sinais e cooldown de qualidade, fallback não idêntico.

Ranking por código usa realização; procedimento/convênio usam competência, explicitada
na resposta. Média é por registro, não por atendimento único. Valores não são o líquido
final. Fórmulas de repasse e relação pagamento/competência permanecem intactas.

Qualidade usa janela de 120 segundos e cooldown de 15 minutos por conta. Estado em
SQLite com hashes de tokens/resposta, sem nova transcrição; limpeza de contas inativas
há 30 dias. Isso não torna o estado anônimo. Aviso best-effort ao ADMIN_NUMBER quando
configurado; cooldown também é reservado se a entrega falhar. Possível reformulação
não comprova erro e não treina o modelo. Sem novas chamadas de IA.

Backup protegido de seis módulos e SQLite:
`/opt/fluxbot/backups/ranking-20260910-1wcah46y/`.
Rollback: restaurar apoio_conversa, controle_conversa, contexto_consultas,
procedimento_codigo, responder e webhook; retirar ranking_consulta/qualidade_conversa;
validar import antes de reiniciar. Não restaurar DB em rollback de código.

Teste real no WhatsApp pendente: Mac bloqueado, ferramenta requer desbloqueio manual.
Contato NUMERO_GESTAO ainda não informado. Entrega de alertas não comprovada em produção.
Gauntlet portátil, corpus revisado e TTL separado não alterados. Não representa
encerramento de todos os 13 achados nem aprovação geral do critério de conversa.
