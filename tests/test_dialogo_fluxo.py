"""Regressões do webhook até a resposta, com modelo simulado e SQLite sintético."""
import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from tests.test_procedimento_codigo import banco
from tests.test_analise_repasse import rep
from bot import dialogo_semantico as d


@pytest.fixture
def fluxo(banco, monkeypatch):
    from bot import webhook as wh, estado
    monkeypatch.setenv('DIALOGO_SEMANTICO', '1')
    monkeypatch.setenv('DIALOGO_SEMANTICO_CRMS', '11111')
    monkeypatch.setattr(wh, '_verificar_ou_registrar_jid', lambda *a: False)
    monkeypatch.setattr(wh, '_enviar_digitando', lambda *a: None)
    monkeypatch.setattr(wh, 'classificar_completo', Mock(side_effect=AssertionError('rota semântica escapou para legado')))
    saidas, chamadas, planos = [], [], []
    monkeypatch.setattr(wh, 'enviar', lambda jid, texto, **kw: saidas.append(texto))
    def api(**kw):
        chamadas.append(json.loads(kw['messages'][0]['content']))
        return SimpleNamespace(content=[SimpleNamespace(type='tool_use', name='decidir', input=planos.pop(0))])
    monkeypatch.setattr(d, '_get_client', lambda: SimpleNamespace(messages=SimpleNamespace(create=api)))
    with banco.get_conn() as conn:
        rep(conn, '11111', '2026-01', '2026-04')
        rep(conn, '11111', '2026-02', '2026-05', cirurgia=50, imposto=50, rateio=30)
        rep(conn, '22222', '2026-02', '2026-05', cirurgia=9999)
    def enviar(texto, plano=None):
        if plano is not None:
            planos.append(plano)
        antes = len(saidas)
        wh._processar_webhook({'event':'messages.upsert','data':{
            'key':{'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,'id':f'fluxo-{antes}'},
            'message':{'conversation':texto}}})
        assert len(saidas) == antes + 1
        assert not planos, 'o plano esperado não foi consumido pela rota'
        out = saidas[-1]
        assert 'EXCLUSIVO B' not in out and '9.999' not in out
        return out
    return enviar, chamadas, estado, banco


RANKINGS = [
 'Quais pacientes eu mais atendi até hoje?',
 'Quais os pacientes que eu mais atendi?',
 'Mostre os pacientes mais frequentes nos meus registros.',
 'Quero o ranking dos meus pacientes.',
 'Liste meus pacientes com mais procedimentos.',
 'Quais pacientes aparecem mais no histórico?',
 'Quem aparece mais nos meus registros?',
 'Quero saber quem aparece mais nos meus registros de procedimentos, no histórico inteiro.',
 'Me diga quem tem mais registros no histórico.',
 'Quem está mais presente nos registros de procedimentos?',
]


@pytest.mark.parametrize('texto', [
    'Agora explique quais descontos foram aplicados nesse repasse.',
    'Quais descontos tiraram do meu repasse?',
    'Resuma os descontos do meu repasse.',
])
def test_composicao_apos_conclusao_curta_nao_omite_itens(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    enviar('Confira meu repasse da competência fevereiro de 2026.',
           {'acao': 'conferencia', 'mes': '2026-02', 'escopo': 'mes'})
    enviar('E então, está tudo certo?', {'acao': 'retomar_conclusao'})
    out = enviar(texto, {'acao': 'composicao', 'referencia': 'bruto', 'formato': 'direto',
                        'discriminar_descontos': True})
    assert 'impostos de R$ 50,00' in out
    assert 'rateio de R$ 30,00' in out
    assert 'glosas de R$ 10,00' in out
    assert 'Competência: 2026-02' in out and 'R$ 160,00' in out
    assert chamadas[-1]['estado']['formato'] == 'direto'
    assert estado.get_contexto('5581999990001')['params']['objetivo'] == 'composicao'
    out = enviar('Agora resume', {'acao': 'composicao', 'formato': 'direto'})
    assert 'Os descontos são' not in out
    assert 'R$ 160,00' in out and 'R$ 90,00' in out
    assert 'discriminar_descontos' not in chamadas[-1]['estado']


@pytest.mark.parametrize('texto', RANKINGS)
def test_ranking_do_webhook_ao_texto_sem_vazamento(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    estado.set_contexto('5581999990001', 'analise_repasse', {'mes':'2026-02'})
    out = enviar(texto, {'acao':'ranking_pacientes','escopo':'historico'})
    assert 'PACIENTE SINTETICO A0: 2 registros' in out
    assert 'histórico disponível' in out and 'atendimentos únicos' in out
    assert 'Você quis dizer' not in out
    assert 'mes' not in estado.get_contexto('5581999990001')['params']
    assert all('PACIENTE SINTETICO' not in t['content'] for t in estado.get_historico('5581999990001'))
    with banco.get_conn() as conn:
        logs = conn.execute('SELECT conteudo FROM mensagens_log').fetchall()
        assert all(texto != row[0] for row in logs)
    assert len(chamadas) == 1


@pytest.mark.parametrize('texto', [
 'Explique meu repasse', 'Explica meu repasse', 'Consegue explicar meu repasse?',
 'Quero entender meu repasse', 'Me ajuda a entender os descontos do repasse',
 'Como chegou ao meu líquido?', 'Explique meus descontos', 'Como calcularam meu repasse?',
 'Quero entender meu resultado', 'Pode explicar de onde veio meu líquido?',
])
def test_composicao_e_troca_de_mes(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    out = enviar(texto, {'acao':'composicao','referencia':'bruto','mes':'2026-02'})
    assert 'R$ 160,00' in out and 'Competência: 2026-02' in out
    out = enviar('E na competência janeiro de 2026?', {'acao':'composicao','mes':'2026-01','escopo':'mes'})
    assert 'R$ 210,00' in out and 'Competência: 2026-01' in out
    assert chamadas[1]['estado']['mes'] == '2026-02'
    assert estado.get_contexto('5581999990001')['params']['mes'] == '2026-01'


@pytest.mark.parametrize('texto', [
 'Por que recebi tão pouco?', 'Achei meu repasse baixo', 'Meu líquido veio baixo',
 'Quero entender por que recebi pouco', 'Por que meu repasse foi baixo?',
 'Como explicar esse repasse baixo?', 'Por que ganhei pouco?',
 'Quero entender meu líquido baixo', 'Meu resultado foi baixo, me explica?',
 'Recebi pouco, pode explicar?',
])
def test_esclarecimento_e_continuacao_sem_repeticao(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    estado.set_contexto('5581999990001', 'analise_repasse', {'mes':'2026-02'})
    out = enviar(texto, {'acao':'esclarecer_referencia'})
    assert 'descontos sobre o bruto' in out and 'R$' not in out
    out = enviar('Quero entender os descontos', {'acao':'composicao','referencia':'bruto'})
    assert 'R$ 160,00' in out and 'Você quer entender' not in out
    assert chamadas[1]['estado']['pendencia'] == 'esclarecer_referencia'
    assert 'pendencia' not in estado.get_contexto('5581999990001')['params']


@pytest.mark.parametrize('texto', [
 'Por que recebi menos que no mês anterior?', 'Meu repasse veio menor que no mês passado',
 'Explique a queda do meu repasse em relação ao mês anterior',
 'Quero entender a mudança do meu repasse comparado com o mês anterior',
 'Como meu líquido mudou em relação ao mês passado?',
 'Meu repasse ficou maior que no mês anterior, explique',
 'Meu repasse ficou menor que o anterior, por quê?',
 'Explique meu resultado contra o mês passado',
 'Quero entender meu líquido comparado ao mês anterior',
 'Por que meu repasse diminuiu frente ao mês passado?',
])
def test_variacao_calculada_nao_adota_premissa_do_usuario(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    out = enviar(texto, {'acao':'variacao','referencia':'mes_anterior','mes':'2026-02'})
    assert 'diminuiu R$ 50,00' in out
    assert 'Anterior: R$ 210,00. Atual: R$ 160,00' in out
    assert 'Cirurgias: −R$ 50,00' in out
    assert 'não comprovam causas' in out


@pytest.mark.parametrize('texto', [
 'Quais médicos eu mais atendi?', 'Quais médicos eu mais atendi até hoje?',
 'Mostre os médicos que eu atendi mais', 'Ranking dos médicos que atendi',
 'Quais médicos aparecem mais nos meus atendimentos?',
])
def test_correcao_de_palavra_persiste_entre_turnos(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    assert 'Você quis dizer' in enviar(texto, {'acao':'confirmar_pacientes'})
    out = enviar('Isso, pacientes', {'acao':'ranking_pacientes','escopo':'historico'})
    assert 'PACIENTE SINTETICO A0' in out
    assert chamadas[1]['estado']['pendencia'] == 'confirmar_pacientes'


@pytest.mark.parametrize('texto', [
 'Explique meu repasse só do hospital X', 'Explique meu líquido somente na clínica X',
 'Quero entender meu repasse pelo convênio X', 'Explique meu repasse excluindo a cirurgia',
 'Explique meu repasse exceto os descontos',
])
def test_filtro_nao_vira_total_geral_entre_turnos(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    assert 'Não consigo aplicar esse filtro' in enviar(texto)
    assert 'Não consigo aplicar esse filtro' in enviar('E no mês anterior?')
    assert chamadas == []
    out = enviar('sem filtros adicionais')
    assert 'R$ 160,00' in out
    assert not estado.get_contexto('5581999990001')['params'].get('restricao_pendente')


@pytest.mark.parametrize('texto', [
    'Explique meu repasse', 'Explica meu repasse', 'Consegue explicar meu repasse?',
    'Pode explicar o meu líquido?', 'Quero entender meu repasse',
])
def test_modelo_pede_referencia_sem_necessidade_fluxo_corrige(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    out = enviar(texto, {'acao':'esclarecer_referencia','referencia':'indefinida'})
    assert 'R$ 160,00' in out
    assert 'Você quer entender' not in out
    assert 'pendencia' not in estado.get_contexto('5581999990001')['params']


@pytest.mark.parametrize('texto', [
    'Por que recebi pouco?', 'Explique meu repasse baixo',
    'Quero entender meu repasse comparado com minha expectativa',
])
def test_correcao_nao_supoe_base_para_pedido_relativo(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    out = enviar(texto, {'acao':'esclarecer_referencia','referencia':'indefinida'})
    assert 'descontos sobre o bruto' in out and 'R$' not in out


@pytest.mark.parametrize('pergunta', ['Quanto a clínica ganhou no geral?', 'Qual o faturamento total da clínica?', 'Quanto a clínica faturou?'])
def test_escopo_institucional_nao_vira_filtro_do_medico(fluxo, pergunta):
    enviar, chamadas, estado, banco = fluxo
    enviar('Explique meu repasse', {'acao':'composicao'})
    out=enviar(pergunta)
    assert 'resultados individuais' in out and 'Não disponibilizo o total da clínica' in out and 'R$' not in out
    assert not estado.get_contexto('5581999990001')['params'].get('restricao_pendente')
    assert len(chamadas)==1


def test_faturamento_para_pacientes_mantem_codigo_periodo_convenio(fluxo):
    enviar, chamadas, estado, banco = fluxo
    enviar('Quanto faturei com o código 30717027 em abril de 2026 pelo convênio UNIMED?')
    out=enviar('Quais pacientes realizaram esse código?')
    params=estado.get_contexto('5581999990001')['params']
    assert estado.get_contexto('5581999990001')['intent']=='pacientes_por_codigo'
    assert params['cod_proc']=='30717027' and params['mes']=='2026-04'
    assert params['convenio']=='unimed' or params['convenio']=='UNIMED'
    assert 'PACIENTE SINTETICO' in out
    assert chamadas==[]


@pytest.mark.parametrize('texto', ['3. “Quais pacientes aparecem mais nos meus registros?”', 'Quais pacientes aparecem mais nos meus registros?', 'Quais pacientes eu mais atendi até hoje?'])
def test_ranking_sem_periodo_nao_adota_mes_do_modelo(fluxo, texto):
    enviar, chamadas, estado, banco = fluxo
    enviar('Explique meu repasse', {'acao':'composicao'})
    out=enviar(texto, {'acao':'ranking_pacientes','mes':'2026-02','escopo':'contexto'})
    assert 'histórico disponível' in out and 'PACIENTE SINTETICO' in out
    assert 'mes' not in estado.get_contexto('5581999990001')['params']


def test_ranking_mensal_explicito_preservado(fluxo):
    enviar, chamadas, estado, banco = fluxo
    out=enviar('Quais pacientes aparecem mais nos meus registros na competência julho de 2026?', {'acao':'ranking_pacientes','mes':'2026-07','escopo':'mes'})
    assert 'competência 2026-07' in out
    assert estado.get_contexto('5581999990001')['params']['mes']=='2026-07'


def test_explicacao_detalhe_resumo_mantem_periodo_e_nao_duplica_totais(fluxo):
    enviar, chamadas, estado, banco = fluxo
    out = enviar('Explique meu repasse', {'acao':'composicao','mes':'2026-02','formato':'explicacao'})
    assert 'impostos de R$ 50,00; rateio de R$ 30,00; glosas de R$ 10,00' in out
    assert out.count('R$ 160,00') == 1
    out = enviar('Detalha os descontos', {'acao':'composicao','formato':'detalhado'})
    assert 'Impostos: R$ 50,00' in out and 'Rateio: R$ 30,00' in out and 'Glosas: R$ 10,00' in out
    assert 'Composição do bruto' in out and 'Competência: 2026-02' in out
    out = enviar('Agora resume', {'acao':'composicao','formato':'direto'})
    assert 'R$ 160,00' in out and 'R$ 250,00' in out and 'R$ 90,00' in out
    assert 'Composição do bruto' not in out and 'Os descontos são' not in out
    assert chamadas[2]['estado']['formato'] == 'detalhado'
    assert len(chamadas) == 3
    assert estado.get_contexto('5581999990001')['params']['mes'] == '2026-02'


@pytest.mark.parametrize('rateio,liquido', [(250,'R$ -60,00'),(190,'R$ 0,00')])
def test_formato_nao_chama_saldo_negativo_de_divida(fluxo, rateio, liquido):
    enviar, chamadas, estado, banco = fluxo
    with banco.get_conn() as c:
        c.execute('DELETE FROM repasses WHERE crm=? AND competencia=?',('11111','2026-02'))
        rep(c,'11111','2026-02','2026-05',cirurgia=50,imposto=50,rateio=rateio)
    out=enviar('Explique meu repasse',{'acao':'composicao','formato':'detalhado'})
    assert liquido in out
    assert not any(w in out.lower() for w in ('dívida','devendo','vai receber','pagamento realizado'))


def test_composicao_detalhada_inconsistente_bloqueada(fluxo):
    enviar, chamadas, estado, banco=fluxo
    with banco.get_conn() as c:
        c.execute("UPDATE repasses SET vlr_liquido=999 WHERE crm='11111' AND competencia='2026-02'")
    out=enviar('Detalha meu repasse',{'acao':'composicao','formato':'detalhado'})
    assert 'não reconciliam' in out and 'R$' not in out


def test_variacao_detalhe_resumo_e_retorno_composicao(fluxo):
    enviar,chamadas,estado,banco=fluxo
    out=enviar('Por que meu repasse caiu em relação ao mês anterior?',{'acao':'variacao','referencia':'mes_anterior','mes':'2026-02'})
    assert 'diminuiu R$ 50,00' in out and 'Maiores contribuições' in out
    out=enviar('Detalha a diferença',{'acao':'variacao','referencia':'mes_anterior','formato':'detalhado'})
    assert 'Rateio: −R$ 10,00' in out and 'Impostos: +R$ 10,00' in out
    out=enviar('Agora resume',{'acao':'variacao','referencia':'mes_anterior','formato':'direto'})
    assert 'diminuiu R$ 50,00' in out and 'Contribuição de cada' not in out
    assert chamadas[-1]['estado']['objetivo']=='variacao'
    out=enviar('Agora explique a composição do meu repasse',{'acao':'composicao','formato':'explicacao'})
    assert 'líquido apurado ficou em R$ 160,00' in out and 'em relação' not in out
