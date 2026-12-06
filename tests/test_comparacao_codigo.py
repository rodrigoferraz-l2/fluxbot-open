from decimal import Decimal
from unittest.mock import Mock
import pytest
from tests.test_procedimento_codigo import banco
from bot.procedimento_codigo import classificar_codigo, responder_faturamento_codigo

CTX = {'intent': 'faturamento_por_codigo', 'params': {
    'cod_proc': '30717027', 'mes': '2026-05', 'convenio': 'BRADESCO'}}


@pytest.mark.parametrize('texto,alvo,base', [
    ('e comparado com abril?', '2026-05', '2026-04'),
    ('compare com o mês anterior', '2026-05', '2026-04'),
    ('compare maio de 2025 com abril de 2025', '2025-05', '2025-04'),
    ('compare 2026-05 com 2026-04', '2026-05', '2026-04'),
    ('compare 05/2026 com 04/2026', '2026-05', '2026-04'),
    ('compare janeiro de 2026 com dezembro de 2025', '2026-01', '2025-12'),
])
def test_classifica_preservando_filtros(texto, alvo, base):
    out = classificar_codigo(texto, CTX)
    assert not out.get('erro_periodo')
    assert out['mes'] == alvo and out['mes_base'] == base
    assert out['convenio'] == 'BRADESCO' and out['cod_proc'] == '30717027'


def test_janeiro_anterior():
    ctx = {'intent': 'faturamento_por_codigo', 'params': {'cod_proc': '30717027', 'mes': '2026-01'}}
    assert classificar_codigo('compare com o mês anterior', ctx)['mes_base'] == '2025-12'


def test_codigo_explicito_dois_meses():
    out = classificar_codigo('compare o código 30717027 em maio de 2026 com abril de 2026 pelo convênio BRADESCO')
    assert out['mes'] == '2026-05' and out['mes_base'] == '2026-04'
    assert out['convenio'] == 'bradesco'


@pytest.mark.parametrize('texto', [
    'compare junho julho agosto', 'compare 2025 com 2026', 'compare maio de 26 com abril de 26',
    'compare entre abril e maio', 'compare 10/04/2026 com 12/05/2026',
    'compare o líquido de maio com abril', 'compare a quantidade de pacientes em maio com abril',
])
def test_ambiguo_nao_calcula(texto):
    assert classificar_codigo(texto, CTX).get('erro_periodo')


def test_filtro_nao_suportado_persistente():
    ctx = {'intent': CTX['intent'], 'params': {**CTX['params'], 'erro_filtro': 'hospital'}}
    assert classificar_codigo('compare com abril', ctx).get('erro_filtro')
    assert classificar_codigo('compare com abril somente no hospital X', CTX).get('erro_filtro')


def test_sem_contexto_nao_inventa_codigo():
    assert classificar_codigo('compare com abril') is None
    assert classificar_codigo('/parar', CTX) is None


def inserir(conn, mes, valor, convenio='BRADESCO', crm='11111', codigo='30717027'):
    conn.execute('''INSERT INTO procedimentos
        (crm, competencia, tipo, data_realizacao, paciente, convenio, cod_proc, procedimento, qtd, vlr_repasse)
        VALUES (?, '2026-07', 'cirurgia', ?, 'PACIENTE PRIVADO', ?, ?, 'TESTE', 10, ?)''',
        (crm, mes + '-10', convenio, codigo, valor))


def test_totais_duplicatas_isolamento_e_nao_multiplica_qtd(banco):
    with banco.get_conn() as conn:
        inserir(conn, '2026-05', 200)
        inserir(conn, '2026-05', 200)
        inserir(conn, '2026-05', 9999, crm='22222')
        inserir(conn, '2026-05', 8888, convenio='REAL BRADESCO')
        inserir(conn, '2026-05', 7777, codigo='10101039')
        out = responder_faturamento_codigo(conn, '11111', classificar_codigo('compare com abril', CTX))
    assert 'R$ 400,00' in out and 'R$ 246,90' in out
    assert '+R$ 153,10' in out and '+62,01%' in out
    assert 'PACIENTE' not in out and '9999' not in out


@pytest.mark.parametrize('valor,trecho', [(0, 'base é zero ou negativo'), (-10, 'base é zero ou negativo'), ('valor inválido', 'falta uma base completa')])
def test_bases_sem_percentual_enganoso(banco, valor, trecho):
    with banco.get_conn() as conn:
        inserir(conn, '2026-02', valor)
        inserir(conn, '2026-03', 20)
        out = responder_faturamento_codigo(conn, '11111', {'cod_proc': '30717027', 'mes': '2026-03', 'mes_base': '2026-02'})
    assert trecho in out
    assert '%' not in out


def test_mes_sem_registros_nao_vira_zero(banco):
    with banco.get_conn() as conn:
        out = responder_faturamento_codigo(conn, '11111', classificar_codigo('compare com abril', CTX))
    assert '2026-05): sem registros' in out
    assert 'Não calculei a diferença' in out


def test_convenio_resolvido_na_uniao_nao_troca_por_mes(banco):
    with banco.get_conn() as conn:
        inserir(conn, '2026-05', 999, convenio='REAL BRADESCO')
        out = responder_faturamento_codigo(conn, '11111', classificar_codigo('compare com abril', CTX))
    assert '2026-05): sem registros' in out
    assert 'Convênio: BRADESCO' in out


def test_ambiguidade_convenio_mantem_comparacao(banco):
    with banco.get_conn() as conn:
        inserir(conn, '2026-02', 20, convenio='UNIMED RECIFE')
        inserir(conn, '2026-03', 30, convenio='UNIMED NACIONAL')
        intent = classificar_codigo('compare código 30717027 em março de 2026 com fevereiro de 2026 pelo convênio unimed')
        out = responder_faturamento_codigo(conn, '11111', intent)
        assert 'mais de um convênio' in out
        ctx = {'intent': 'faturamento_por_codigo', 'params': intent}
        escolha = classificar_codigo('UNIMED RECIFE', ctx)
        assert escolha['mes_base'] == '2026-02' and escolha['mes'] == '2026-03'
        out = responder_faturamento_codigo(conn, '11111', escolha)
        assert '2026-03): sem registros' in out and 'R$ 20,00' in out


def test_webhook_consulta_compara_e_volta_a_lista(banco, monkeypatch):
    from bot import webhook as wh, estado
    with banco.get_conn() as conn:
        inserir(conn, '2026-05', 400)
    tel = '5581999990001'
    monkeypatch.setattr(wh, '_verificar_ou_registrar_jid', lambda *a: False)
    monkeypatch.setattr(wh, '_enviar_digitando', lambda *a: None)
    monkeypatch.setattr(wh, 'filtrar_cross_tenant', lambda resposta, crm: (resposta, []))
    monkeypatch.setattr(wh, '_crm_autenticado', lambda *a: '11111')
    modelo = Mock(side_effect=AssertionError('fluxo deterministico'))
    monkeypatch.setattr(wh, 'classificar_completo', modelo)
    enviados = []
    monkeypatch.setattr(wh, 'enviar', lambda jid, texto, **kw: enviados.append(texto))
    for i, texto in enumerate(['quanto faturei no código 30717027 em maio de 2026 pelo convênio bradesco',
                                'e comparado com abril?', 'listar pacientes']):
        wh._processar_webhook({'event': 'messages.upsert', 'data': {
            'key': {'remoteJid': tel + '@s.whatsapp.net', 'fromMe': False, 'id': f'comparacao-{i}'},
            'message': {'conversation': texto}}})
    assert len(enviados) == 3
    assert 'R$ 400,00' in enviados[0]
    assert '+R$ 153,10' in enviados[1]
    assert 'PACIENTE PRIVADO' in enviados[2]
    assert '2026-05' in enviados[2]
    assert all('PACIENTE PRIVADO' not in t['content'] for t in estado.get_historico(tel))
    modelo.assert_not_called()
