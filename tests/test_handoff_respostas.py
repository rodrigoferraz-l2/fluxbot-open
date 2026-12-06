"""Pergunta até resposta final: critério, direção, período e referente."""
from unittest.mock import Mock
import pytest
from tests.test_procedimento_codigo import banco
from bot.ranking_consulta import classificar
from bot.procedimento_codigo import classificar_codigo
from bot.responder import processar


@pytest.fixture
def ranking_db(banco):
    with banco.get_conn() as c:
        c.execute('DELETE FROM procedimentos')
        for crm, nome, codigo, convenio, mes, valor, quantidade in [
            ('11111', 'FREQUENTE', '10101012', 'CONVENIO A', '2026-04', 10, 5),
            ('11111', 'RENTAVEL', '30717027', 'CONVENIO B', '2026-04', 100, 1),
            ('11111', 'ANTIGO', '99999999', 'CONVENIO C', '2025-04', 999, 8),
            ('22222', 'OUTRO MEDICO', '88888888', 'CONVENIO D', '2026-04', 9999, 12),
        ]:
            for _ in range(quantidade):
                c.execute('''INSERT INTO procedimentos
                    (crm,procedimento,cod_proc,convenio,competencia,data_realizacao,vlr_repasse,tipo)
                    VALUES (?,?,?,?,?,?,?,?)''', (crm,nome,codigo,convenio,mes,mes+'-10',valor,'consulta'))
    return banco


@pytest.mark.parametrize('pergunta,primeiro', [
    ('Quais procedimentos eu mais realizei em abril de 2026?', 'FREQUENTE'),
    ('Qual procedimento eu menos realizei em abril de 2026?', 'RENTAVEL'),
    ('Qual procedimento mais rendeu em abril de 2026?', 'RENTAVEL'),
    ('Qual procedimento menos rendeu em abril de 2026?', 'FREQUENTE'),
    ('Qual convênio tem o maior ticket médio em abril de 2026?', 'CONVENIO B'),
    ('Qual código eu mais faturei em abril de 2026?', '30717027'),
])
def test_pergunta_resposta_ordem_escopo_e_crm(ranking_db, pergunta, primeiro):
    intent = classificar(pergunta)
    out = processar('5581999990001', intent, 'ativo')
    assert f'1. {primeiro}:' in out
    assert '2026-04' in out
    assert 'ANTIGO' not in out and '99999999' not in out
    assert 'OUTRO MEDICO' not in out and '88888888' not in out
    if 'realizei' in pergunta:
        assert 'por quantidade de registros' in out
    if 'menos' in pergunta:
        assert 'menor para maior' in out
    if pergunta.startswith('Qual '):
        assert '\n2. ' not in out


@pytest.mark.parametrize('ano', [None, 2026])
@pytest.mark.parametrize('inverter', [False, True])
@pytest.mark.parametrize('criterio', ['contagem', 'valor'])
def test_dispatch_respeita_criterio_sem_mes(ranking_db, ano, inverter, criterio):
    out = processar('5581999990001', {'intent':'top_procedimentos','ano':ano,
        'ordenar_por':criterio,'inverter':inverter,'limite':2}, 'ativo')
    esperado = ('RENTAVEL' if criterio == 'contagem' else 'FREQUENTE') if inverter else ('ANTIGO' if not ano else 'FREQUENTE' if criterio=='contagem' else 'RENTAVEL')
    assert f'1. {esperado}:' in out
    assert '\n3. ' not in out and 'OUTRO MEDICO' not in out


def test_codigo_pendente_mantem_faturamento_periodo(ranking_db):
    pedido = classificar_codigo('Quanto faturei com o código em abril de 2026?')
    assert pedido['cod_proc'] is None
    novo = classificar_codigo('10101012', {'intent':pedido['intent'],'params':pedido})
    out = processar('5581999990001', novo, 'ativo')
    assert novo['intent']=='faturamento_por_codigo' and novo['mes']=='2026-04'
    assert 'R$ 50,00' in out and '5 registros' in out


def test_qual_codigo_nao_reutiliza_codigo_anterior(ranking_db):
    ctx={'intent':'faturamento_por_codigo','params':{'cod_proc':'10101012','mes':'2026-04'}}
    texto='Qual código eu mais faturei?'
    assert classificar_codigo(texto,ctx) is None
    out=processar('5581999990001',classificar(texto,ctx),'ativo')
    assert '1. 30717027:' in out and '2026-04' in out


def test_mes_no_mesmo_codigo_nao_some(ranking_db):
    ctx={'intent':'faturamento_por_codigo','params':{'cod_proc':'10101012','mes':'2026-04'}}
    novo=classificar_codigo('Quanto faturei com o código 10101012?',ctx)
    assert novo['mes']=='2026-04'


@pytest.mark.parametrize('texto', ['Esquece','Deixa pra lá','Não, outros códigos'])
def test_cancelamento_nao_descadastra(banco,monkeypatch,texto):
    from bot import webhook as wh, estado
    estado.set_contexto('5581999990001','faturamento_por_codigo',{'cod_proc':'10101012','mes':'2026-04'})
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'classificar_completo',Mock(side_effect=AssertionError('controle sem modelo')))
    enviados=[]
    monkeypatch.setattr(wh,'enviar',lambda jid,texto,**kw:enviados.append(texto))
    wh._processar_webhook({'event':'messages.upsert','data':{'key':{'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,'id':'cancelamento-natural'},'message':{'conversation':texto}}})
    assert len(enviados)==1 and 'Cancelei' in enviados[0]
    assert estado.get_contexto('5581999990001') is None
    with banco.get_conn() as c:
        assert c.execute("SELECT ativo FROM medicos WHERE crm='11111'").fetchone()[0]==1


def test_link_painel_requer_cadastro(banco):
    i=classificar('Me manda o link do meu Dashboard')
    assert 'https://fluxboard.example.com/medico' in processar('5581999990001',i,'ativo')
    assert 'https://' not in processar('000000000',i,'ativo')


@pytest.mark.parametrize('pergunta,entidade', [
    ('Qual código mais rendeu em abril de 2026?', 'ranking_codigos'),
    ('Qual convênio tem o maior ticket médio em abril de 2026?', 'top_convenios'),
    ('Qual procedimento menos realizei em abril de 2026?', 'top_procedimentos'),
])
def test_webhook_ranking_link_e_mudanca_de_mes(ranking_db, monkeypatch, pergunta, entidade):
    from bot import webhook as wh, estado
    monkeypatch.setattr(wh, '_verificar_ou_registrar_jid', lambda *a: False)
    monkeypatch.setattr(wh, '_enviar_digitando', lambda *a: None)
    monkeypatch.setattr(wh, 'classificar_dialogo_piloto', lambda *a: None)
    monkeypatch.setattr(wh, 'classificar_completo', Mock(side_effect=AssertionError('sequência determinística')))
    monkeypatch.setattr(wh, 'ADMIN_NUMBER', '')
    enviados = []
    monkeypatch.setattr(wh, 'enviar', lambda jid, texto, **kw: enviados.append(texto))
    for n, texto in enumerate([pergunta, 'Me manda o link do painel', 'e em maio?']):
        wh._processar_webhook({'event':'messages.upsert','data':{'key':{
            'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,
            'id':f'ranking-sequencia-{n}'},'message':{'conversation':texto}}})
    assert len(enviados) == 3
    assert '2026-04' in enviados[0]
    assert 'https://fluxboard.example.com/medico' in enviados[1]
    assert 'Não encontrei registros' in enviados[2] and '2026-05' in enviados[2]
    ctx = estado.get_contexto('5581999990001')
    assert ctx['intent'] == entidade and ctx['params']['mes'] == '2026-05'


@pytest.mark.parametrize('palavra', ['cdigo', 'cdigos', 'código', 'codigo'])
def test_webhook_variante_codigo_nao_responde_repasse(ranking_db, monkeypatch, palavra):
    from bot import webhook as wh
    monkeypatch.setattr(wh, '_verificar_ou_registrar_jid', lambda *a: False)
    monkeypatch.setattr(wh, '_enviar_digitando', lambda *a: None)
    monkeypatch.setattr(wh, 'classificar_completo', Mock(side_effect=AssertionError('ranking determinístico')))
    monkeypatch.setattr(wh, 'ADMIN_NUMBER', '')
    enviados = []
    monkeypatch.setattr(wh, 'enviar', lambda jid, texto, **kw: enviados.append(texto))
    wh._processar_webhook({'event':'messages.upsert','data':{'key':{
        'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,'id':'codigo-variante'},
        'message':{'conversation':f'Qual {palavra} eu mais faturei em abril de 2026?'}}})
    assert len(enviados) == 1
    assert 'Ranking de códigos' in enviados[0]
    assert '1. 30717027:' in enviados[0] and 'Realização: 2026-04' in enviados[0]


@pytest.mark.parametrize('criterio', ['contagem', 'valor', 'media'])
@pytest.mark.parametrize('inverter', [False, True])
def test_agregado_nao_e_procedimento_sem_apagar_financeiro(ranking_db, criterio, inverter):
    with ranking_db.get_conn() as c:
        c.executemany('''INSERT INTO procedimentos
            (crm,procedimento,cod_proc,competencia,tipo,vlr_repasse)
            VALUES ('11111', ?, ?, '2026-04', ?, ?)''', [
            ('PRODUTIVIDADE MR', '', 'produtividade', 99999),
            ('SEM DETALHAMENTO', '', 'produtividade', 99999),
            ('PRODUTIVIDADE IDENTIFICADA', '12345678', 'produtividade', 1),
        ])
        antes = c.execute('SELECT COUNT(*), SUM(vlr_repasse) FROM procedimentos').fetchone()
    out = processar('5581999990001', {'intent':'top_procedimentos',
        'mes':'2026-04','ordenar_por':criterio,'inverter':inverter,'limite':25}, 'ativo')
    assert 'PRODUTIVIDADE MR:' not in out and 'SEM DETALHAMENTO:' not in out
    assert 'PRODUTIVIDADE IDENTIFICADA:' in out
    assert 'continua no repasse' in out
    with ranking_db.get_conn() as c:
        depois = c.execute('SELECT COUNT(*), SUM(vlr_repasse) FROM procedimentos').fetchone()
        assert tuple(antes) == tuple(depois)
