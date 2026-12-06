"""Contratos de resposta derivados da auditoria, usando apenas dados sintéticos."""
from datetime import date
from unittest.mock import Mock
import pytest
from tests.test_handoff_respostas import ranking_db
from tests.test_procedimento_codigo import banco
from tests.test_analise_repasse import rep


@pytest.fixture
def conversa(banco, monkeypatch):
    from bot import webhook as wh
    monkeypatch.setattr(wh, '_verificar_ou_registrar_jid', lambda *a: False)
    monkeypatch.setattr(wh, '_enviar_digitando', lambda *a: None)
    monkeypatch.setattr(wh, 'ADMIN_NUMBER', '')
    monkeypatch.setattr(wh, 'classificar_completo', Mock(side_effect=AssertionError('rota determinística')))
    saidas=[]
    monkeypatch.setattr(wh, 'enviar', lambda jid, texto, **kw: saidas.append(texto))
    def enviar(texto):
        n=len(saidas)
        wh._processar_webhook({'event':'messages.upsert','data':{'key':{
            'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,'id':f'historico-{n}'},
            'message':{'conversation':texto}}})
        assert len(saidas)==n+1
        return saidas[-1]
    return enviar


@pytest.mark.parametrize('anterior', [None, 'historico', 'mensal'])
def test_do_ano_filtra_resposta_final(ranking_db, conversa, monkeypatch, anterior):
    import bot.procedimento_codigo as cod
    from bot import estado
    class Relogio(date):
        @classmethod
        def today(cls): return cls(2026,9,10)
    monkeypatch.setattr(cod,'date',Relogio)
    if anterior:
        estado.set_contexto('5581999990001','top_convenios',
            {'mes':'2025-04'} if anterior=='mensal' else {})
    out=conversa('Top convênios do ano')
    assert 'Competência: 2026.' in out and '1. CONVENIO B:' in out
    assert 'CONVENIO C' not in out and 'CONVENIO D' not in out
    assert 'Histórico geral' not in out and '2025' not in out


@pytest.mark.parametrize('pergunta,ano', [('Top convênios do ano passado',2025),('Top convênios do ano de 2024',2024)])
def test_ano_qualificado_nao_vira_atual(monkeypatch,pergunta,ano):
    import bot.procedimento_codigo as cod
    from bot.ranking_consulta import classificar
    class Relogio(date):
        @classmethod
        def today(cls): return cls(2026,9,10)
    monkeypatch.setattr(cod,'date',Relogio)
    assert classificar(pergunta)['ano']==ano


def test_baixas_reformulacao_e_correcao_sem_mutacao(banco, conversa):
    with banco.get_conn() as c:
        rep(c,'11111','2026-05','2026-08')
        antes=[tuple(r) for r in c.execute('SELECT * FROM repasses ORDER BY crm,competencia')]
    a=conversa('O que tenho de cirurgia faturada a receber?')
    b=conversa('O que ainda não recebi e devo receber nos próximos meses?')
    d=conversa('Esses eu já recebi')
    assert a!=b and b!=d
    assert 'você informa' in d and 'Não alterei' in d and 'baixa bancária' in d
    with banco.get_conn() as c:
        assert antes==[tuple(r) for r in c.execute('SELECT * FROM repasses ORDER BY crm,competencia')]


@pytest.mark.parametrize('texto', ['Esses eu já recebi?', 'Quanto eu já recebi?', 'Ainda não recebi'])
def test_pergunta_ou_negacao_nao_confirma_recebimento(texto):
    from bot.esclarecimentos import classificar
    assert classificar(texto)['assunto']!='recebimento_informado'


@pytest.mark.parametrize('escolha', ['valor','meses'])
def test_quando_pede_esclarecimento_e_resolve(banco, conversa, escolha):
    from bot import estado
    with banco.get_conn() as c:
        rep(c,'11111','2026-05','2026-08',cirurgia=150)
        rep(c,'22222','2025-01','2025-04',cirurgia=9999)
    estado.set_contexto('5581999990001','esclarecimento_financeiro',{'mes':'2026-05','assunto':'ciclo'})
    pergunta=conversa('Quando faturei por cirurgia?')
    assert 'valor' in pergunta and 'meses' in pergunta and 'R$' not in pergunta
    out=conversa(escolha)
    assert '2026-05' in out and '2025-01' not in out
    if escolha=='valor': assert 'R$ 150,00' in out
    else: assert 'Competências com faturamento' in out and 'não datas de realização' in out


@pytest.mark.parametrize('texto', [
    'liste pacientes que apresentaram o codigo 30717027',
    'nome do paciente com cod 30717027',
])
@pytest.mark.parametrize('com_dados', [True, False])
def test_historico_codigo_com_e_sem_resultados(banco, conversa, texto, com_dados):
    if not com_dados:
        with banco.get_conn() as conn:
            conn.execute("DELETE FROM procedimentos WHERE crm='11111'")
    out = conversa(texto)
    assert '30717027' in out
    assert 'EXCLUSIVO B' not in out and 'OUTRO CONVENIO' not in out
    if com_dados:
        assert 'PACIENTE SINTETICO A0' in out
        assert '7 registros vinculados ao seu CRM' in out
        assert '4 pacientes distintos' in out
    else:
        assert 'Não encontrei registros' in out
        assert 'vinculados ao seu CRM' in out


def test_historico_ciclo_nao_adota_mes_incorreto(banco, conversa):
    from bot import estado
    with banco.get_conn() as conn:
        rep(conn, '11111', '2026-06', '2026-09')
        rep(conn, '22222', '2026-07', '2026-10', cirurgia=9999)
    estado.set_contexto('5581999990001', 'mes_especifico', {'mes': '2026-06'})
    for texto in ['Será pago que mês ?', 'No caso esse será pago em agosto']:
        out = conversa(texto)
        assert 'competência 2026-06' in out
        assert 'referência 2026-09' in out and '2026-08' not in out
        assert 'Não tenho confirmação' in out and '9.999' not in out


def test_historico_ciclo_maio_agosto_com_ano_explicito(banco, conversa):
    # Ano explícito torna permanente a pergunta original, que não especificava ano.
    out = conversa('O repasse referente a produção de maio de 2026 é feito em agosto, correto?')
    assert '2026-05' in out and '2026-08' in out
    assert 'não confirma que o crédito já ocorreu' in out


def test_historico_participacao_e_numero_sem_menu(banco, conversa):
    out = conversa('Quando você fala participação, o que quer dizer? Explique melhor, por favor')
    assert 'porcentagem do seu bruto' in out
    assert 'produtividade, cirurgias e consultas' in out
    assert 'Não é uma comparação com outros médicos' in out
    numero = conversa('2')
    assert 'A que esse número se refere?' in numero
    assert 'R$' not in numero


@pytest.mark.parametrize('texto', ['Não, está tudo bem', 'Obrigado', 'vou falar contigo no teu'])
def test_historico_encerramento_preserva_cadastro(banco, conversa, texto):
    from bot import estado
    estado.set_contexto('5581999990001', 'mes_especifico', {'mes': '2026-06'})
    out = conversa(texto)
    assert 'Até mais' in out and 'R$' not in out
    assert estado.get_contexto('5581999990001') is None
    with banco.get_conn() as conn:
        assert conn.execute("SELECT ativo FROM medicos WHERE crm='11111'").fetchone()[0] == 1


def test_historico_teste_social_e_ajuda_codigo(banco, conversa):
    assert conversa('ok') == 'Certo.'
    teste = conversa('ia testar')
    assert 'Pode testar' in teste and 'R$' not in teste
    ajuda = conversa('se ele eh capaz de procurar um paciente atraves do codigo de procedimento')
    assert 'Informe o código' in ajuda and 'nos seus registros' in ajuda
    assert 'PACIENTE SINTETICO' not in ajuda


@pytest.mark.parametrize('glosas,total', [((0, 0), '0,00'), ((12.5, 27.5), '40,00')])
def test_historico_relatorio_glosas_continuacao_com_dados(banco, conversa, glosas, total):
    from bot import estado
    with banco.get_conn() as conn:
        rep(conn, '11111', '2025-01', '2025-04', glosa=glosas[0])
        rep(conn, '11111', '2025-06', '2025-09', glosa=glosas[1])
        rep(conn, '11111', '2026-01', '2026-04', glosa=800)
        rep(conn, '22222', '2025-06', '2025-09', glosa=900)
    # Contrato de continuação, não simulação da compreensão da primeira pergunta.
    estado.set_contexto('5581999990001', 'campo_isolado', {'ano': 2025, 'campo': 'glosa'})
    out = conversa('Um relatório de glosas')
    assert '2025' in out and f'R$ {total}' in out
    assert '800,00' not in out and '900,00' not in out and '2026' not in out
    assert 'glosa' in out.lower()
