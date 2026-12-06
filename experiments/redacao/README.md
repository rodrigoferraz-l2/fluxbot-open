# Prova de redação com Pydantic AI

Experimento isolado, sem import pelo webhook e sem alteração no requirements de
produção. Pydantic AI slim 2.42.0 + Anthropic Haiku, mantendo o modelo do bot.
O SDK novo requer Anthropic >=1.3 e HTTPX2; produção usa SDK 0.96. Não instalar
este requirements no venv de produção sem avaliação de compatibilidade.

A entrada é um conjunto de fatos agregados já reconciliados e um objetivo curto.
Não recebe cadastro, nomes de pacientes, SQL nem credenciais de banco. A saída é
uma redação estruturada com marcadores; código insere valores e referência temporal.
Validação de marcadores, números literais, fatos obrigatórios e erros semânticos
conhecidos. Máximo duas requisições e timeout total de 15s; falha retorna texto
conferido anterior. Nenhuma ferramenta de consulta institucional ou de terceiros.

Isso NÃO prova consistência semântica universal: o modelo ainda pode descrever um
fato de maneira errada usando números corretos. A revisão manual encontrou esse
problema nas primeiras rodadas e motivou ajustes. Não ativar no piloto só porque
validação estrutural passou. Não migrar o planejador para este SDK nesta prova.

Para reproduzir em ambiente isolado: instalar requirements.txt, preparar fatos.json
com agregados autorizados no formato Fatos + objetivo (não versionar dados reais),
definir ANTHROPIC_API_KEY via ambiente privado e rodar `python avaliar.py`.
Testes locais: `python -m unittest -v test_validacao`.

A comparação mede redação sobre fatos idênticos; não testa resolução de intent,
conversa multi-turn completa, preço por clínica, Promptfoo ou Langfuse. Ganho não
pode ser atribuído exclusivamente ao framework: também mudaram prompt e formato.

## Segunda prova: composição controlada

`composicao_controlada.py` elimina prosa financeira livre: o modelo escolhe um de
três formatos revisados e o aplicativo renderiza valores com Decimal, reconciliação
exata em centavos e referência fornecida pelo chamador. Não muda cálculos do bot.
A escolha é limitada por Literal e não aceita texto adicional. Falha ou composição
fora do escopo retorna o texto anterior. Comparações permanecem fora desta prova.

Essa abordagem troca variedade aberta por segurança semântica na composição. Não
é evidência de que Pydantic AI, sozinho, melhora conversação. Um seletor simples pode
ser suficiente; custo e ganho de escolher via IA ainda precisam ser justificados.
O seletor não é um roteador nem uma barreira de autorização: integração futura deve
executar autenticação, escopo individual e resolução de intenção ANTES dele. Casos
adversariais aqui só verificam que não é possível injetar prosa no resultado; não
provam que um pedido institucional recebe a recusa correta no fluxo completo.
O experimento usa pedidos sintéticos sem dados pessoais; não passar mensagens reais
sem minimização. Não importado pelo webhook, não ativado em produção.

Executar `python -m unittest -v test_validacao test_composicao_controlada` e
`python avaliar_controlada.py` no mesmo venv isolado. Os 12 casos sintéticos são
fixados no arquivo antes da primeira execução, sem adaptação posterior ao resultado.
