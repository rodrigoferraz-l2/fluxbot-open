"""Regressões de liberação com dados sintéticos e transporte simulado."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from tests.test_procedimento_codigo import banco
from tests.test_analise_repasse import rep
from bot.conferencia_repasse import conferir, responder_conferencia


def preparar_repasses(conn, detalhes=True):
    rep(conn, '11111', '2026-05', '2026-08')
    rep(conn, '11111', '2026-06', '2026-09')
    rep(conn, '22222', '2026-06', '2026-09', cirurgia=9999)
    if detalhes:
        conn.execute("UPDATE procedimentos SET competencia='2026-06' WHERE crm='11111'")


@pytest.mark.parametrize('entrada', ['', '1', '01', '001', '10001', '00001', '0001abc', 'celular 0001', '٠٠٠١'])
def test_identidade_exige_exatamente_quatro_digitos(banco, monkeypatch, entrada):
    from bot import webhook as wh
    salvar = Mock()
    monkeypatch.setattr(wh, 'salvar_lid', salvar)
    assert wh._verificar_ultimos_digitos('lid-teste', '11111', entrada) is None
    salvar.assert_not_called()


def test_identidade_quatro_digitos_corretos(banco, monkeypatch):
    from bot import webhook as wh
    salvar = Mock()
    monkeypatch.setattr(wh, 'salvar_lid', salvar)
    assert wh._verificar_ultimos_digitos('lid-teste', '11111', ' 0001 ') == '5581999990001'
    salvar.assert_called_once()


def test_jid_bloqueia_apos_tres_tentativas_curtas(banco, monkeypatch):
    from bot import webhook as wh, estado
    tel = '5581999990001'
    monkeypatch.setattr(wh, 'enviar', Mock())
    estado.iniciar_verificacao(tel)
    estado.avancar_verificacao_para_telefone(tel, '11111')
    for _ in range(3):
        assert wh._verificar_ou_registrar_jid(tel, tel, '1')
    assert estado.verificacao_bloqueada(tel) is not None
    with banco.get_conn() as conn:
        assert not conn.execute("SELECT whatsapp_jid FROM medicos WHERE crm='11111'").fetchone()[0]


@pytest.mark.parametrize('texto', ['cancelar essa análise', 'cancele a comparação', 'para essa consulta'])
def test_cancelamento_nao_descadastra(texto):
    from bot.controle_conversa import classificar_controle
    assert classificar_controle(texto)['intent'] == 'cancelar_consulta'


def test_cancelamento_limpa_contexto_no_webhook(banco, monkeypatch):
    from bot import webhook as wh, estado
    tel = '5581999990001'
    monkeypatch.setattr(wh, '_verificar_ou_registrar_jid', lambda *a: False)
    monkeypatch.setattr(wh, '_enviar_digitando', lambda *a: None)
    enviar = Mock()
    monkeypatch.setattr(wh, 'enviar', enviar)
    estado.set_contexto(tel, 'dialogo_semantico', {'mes': '2026-06', 'objetivo': 'conferencia'})
    wh._processar_webhook({'event': 'messages.upsert', 'data': {
        'key': {'remoteJid': tel + '@s.whatsapp.net', 'id': 'cancelar-teste', 'fromMe': False},
        'message': {'conversation': 'cancelar essa análise'}}})
    assert estado.get_contexto(tel) is None
    with banco.get_conn() as conn:
        assert conn.execute("SELECT ativo FROM medicos WHERE crm='11111'").fetchone()[0] == 1
    assert 'Cancelei esta consulta' in enviar.call_args.args[1]


@pytest.mark.parametrize('sucesso', [True, False])
def test_frustracao_so_confirma_envio_validado(banco, monkeypatch, sucesso):
    from bot import estado, responder
    import requests
    monkeypatch.setenv('NUMERO_GESTAO', '5581000000000')
    estado.adicionar_turno('5581999990001', 'user', 'Não entendi')
    retorno = Mock()
    if not sucesso:
        retorno.raise_for_status.side_effect = requests.HTTPError('simulado')
    monkeypatch.setattr(requests, 'post', Mock(return_value=retorno))
    out = responder.processar('5581999990001', {'intent': 'frustracao'}, 'ativo')
    assert ('Enviei um aviso' in out) == sucesso
    assert ('Não consegui confirmar' in out) != sucesso
    assert 'em breve alguém' not in out


def test_conferencia_estavel_limitada_ao_que_foi_verificado(banco):
    with banco.get_conn() as conn:
        preparar_repasses(conn)
        intent = {'mes': '2026-09', 'base_periodo': 'pagamento'}
        resultado = conferir(conn, '11111', **intent)
        out = responder_conferencia(conn, '11111', intent)
    assert resultado.status == 'conferida'
    assert resultado.competencia == '2026-06'
    assert resultado.diferenca == 0
    assert 'Não encontrei divergência' in out
    assert 'não mudou' in out
    assert 'Não posso garantir ausência de outros problemas' in out
    assert intent['mes'] == '2026-06'
    assert '9.999' not in out


def test_queda_nao_e_erro_e_desconto_tem_sinal_correto(banco):
    with banco.get_conn() as conn:
        preparar_repasses(conn)
        conn.execute("UPDATE repasses SET vlr_rateio=40, vlr_liquido=190 WHERE crm='11111' AND competencia='2026-06'")
        out = responder_conferencia(conn, '11111', {})
    assert 'diminuiu R$ 20,00' in out
    assert 'Rateio: −R$ 20,00 no líquido (aumento do valor registrado)' in out
    assert 'não comprova erro' in out


@pytest.mark.parametrize('alteracao', ['vlr_liquido=999', 'vlr_imposto=30,vlr_liquido=240'])
def test_detecta_divergencia_aritmetica_e_regra_tributaria(banco, alteracao):
    with banco.get_conn() as conn:
        preparar_repasses(conn)
        conn.execute("UPDATE repasses SET " + alteracao + " WHERE crm='11111' AND competencia='2026-06'")
        resultado = conferir(conn, '11111')
        out = responder_conferencia(conn, '11111', {})
    assert resultado.status == 'divergencia'
    assert 'Encontrei uma divergência' in out
    assert 'Não encontrei divergência' not in out


def test_ausencia_nao_vira_normalidade(banco):
    with banco.get_conn() as conn:
        preparar_repasses(conn, detalhes=False)
        assert conferir(conn, '11111').status == 'limitada'
        assert 'Falta o detalhamento' in responder_conferencia(conn, '11111', {})
        conn.execute("DELETE FROM repasses WHERE crm='11111' AND competencia='2026-05'")
        assert conferir(conn, '11111').motivo == 'sem_base'
        out = responder_conferencia(conn, '11111', {'mes': '2020-01'})
        assert 'Não é possível concluir que está tudo normal' in out


def test_pagamento_nao_escolhe_competencia_homonima(banco):
    from bot.responder import processar
    with banco.get_conn() as conn:
        preparar_repasses(conn)
        rep(conn, '11111', '2026-09', '2026-12', cirurgia=500)
    intent = {'intent': 'mes_especifico', 'mes': '2026-09'}
    out = processar('5581999990001', intent, 'ativo', 'quanto recebi em setembro de 2026?')
    assert intent['mes'] == '2026-06'
    assert '210,00' in out


def test_anomalia_chega_ao_planejador_e_resposta_no_webhook(banco, monkeypatch):
    from bot import webhook as wh, dialogo_semantico as d, estado
    monkeypatch.setenv('DIALOGO_SEMANTICO', '1')
    monkeypatch.setenv('DIALOGO_SEMANTICO_CRMS', '11111')
    monkeypatch.setattr(wh, '_verificar_ou_registrar_jid', lambda *a: False)
    monkeypatch.setattr(wh, '_enviar_digitando', lambda *a: None)
    legado = Mock(side_effect=AssertionError('Não cair no relatório padrão'))
    monkeypatch.setattr(wh, 'classificar_completo', legado)
    api = Mock(return_value=SimpleNamespace(content=[SimpleNamespace(
        type='tool_use', name='decidir', input={'acao': 'conferencia'})]))
    monkeypatch.setattr(d, '_get_client', lambda: SimpleNamespace(messages=SimpleNamespace(create=api)))
    enviados = []
    monkeypatch.setattr(wh, 'enviar', lambda jid, texto, **kw: enviados.append(texto))
    with banco.get_conn() as conn:
        preparar_repasses(conn)
    for i, texto in enumerate(['Tem algo anormal no meu repasse?', 'E então, está tudo certo?']):
        wh._processar_webhook({'event': 'messages.upsert', 'data': {
            'key': {'remoteJid': '5581999990001@s.whatsapp.net', 'fromMe': False, 'id': f'conferencia-{i}'},
            'message': {'conversation': texto}}})
    assert len(enviados) == 2
    assert all('Não encontrei divergência' in out for out in enviados)
    assert estado.get_contexto('5581999990001')['params']['resultado_conferencia'] == 'conferida'
    legado.assert_not_called()


def _plano_simulado(monkeypatch, dados):
    from bot import dialogo_semantico as d
    monkeypatch.setenv('DIALOGO_SEMANTICO', '1')
    api = Mock(return_value=SimpleNamespace(content=[SimpleNamespace(
        type='tool_use', name='decidir', input=dados)]))
    monkeypatch.setattr(d, '_get_client', lambda: SimpleNamespace(messages=SimpleNamespace(create=api)))
    return d


def test_retomar_conclusao_preserva_objetivo_e_nao_repete_relatorio(banco, monkeypatch):
    d = _plano_simulado(monkeypatch, {'acao': 'retomar_conclusao', 'referencia': 'mes_anterior'})
    ctx = {'intent': 'dialogo_semantico', 'params': {'mes': '2026-06', 'objetivo': 'conferencia',
                                                 'base_periodo': 'competencia'}}
    intent = d.classificar_dialogo('E então, está tudo certo?', ctx)
    assert intent['objetivo'] == 'conferencia' and intent['formato'] == 'direto'
    with banco.get_conn() as conn:
        preparar_repasses(conn)
        out = d.responder_dialogo(conn, '11111', intent)
    assert 'Não encontrei divergência' in out and 'Não posso garantir' in out
    assert 'Competência: 2026-06' in out and 'R$' not in out


@pytest.mark.parametrize('plano,objetivo,mes', [
    ({'acao': 'variacao', 'referencia': 'mes_anterior'}, 'variacao', '2026-06'),
    ({'acao': 'composicao'}, 'composicao', '2026-06'),
    ({'acao': 'conferencia', 'mes': '2026-05', 'escopo': 'mes'}, 'conferencia', '2026-05'),
])
def test_novo_objetivo_nao_fica_preso_a_conferencia(monkeypatch, plano, objetivo, mes):
    d = _plano_simulado(monkeypatch, plano)
    ctx = {'intent': 'dialogo_semantico', 'params': {'mes': '2026-06', 'objetivo': 'conferencia'}}
    intent = d.classificar_dialogo('Novo pedido sobre meu repasse', ctx)
    assert intent['objetivo'] == objetivo and intent['mes'] == mes


@pytest.mark.parametrize('params,extra', [({}, {}),
    ({'objetivo': 'variacao', 'mes': '2026-06'}, {}),
    ({'objetivo': 'conferencia', 'mes': '2026-06'}, {'mes': '2026-05'}),
    ({'objetivo': 'conferencia', 'mes': '2026-06'}, {'escopo': 'historico'}),
])
def test_retomada_invalida_nao_inventa_conclusao(monkeypatch, params, extra):
    d = _plano_simulado(monkeypatch, {'acao': 'retomar_conclusao', **extra})
    intent = d.classificar_dialogo('Está tudo certo?', {'intent': 'dialogo_semantico', 'params': params})
    assert intent['objetivo'] == 'fora_escopo'


def test_conclusao_reconsulta_dados_e_preserva_limitacoes(banco):
    with banco.get_conn() as conn:
        preparar_repasses(conn, detalhes=False)
        intent = {'mes': '2026-06', 'formato': 'direto', 'resultado_conferencia': 'conferida'}
        out = responder_conferencia(conn, '11111', intent)
        assert 'conferência está limitada' in out
        conn.execute("UPDATE repasses SET vlr_liquido=999 WHERE crm='11111' AND competencia='2026-06'")
        out = responder_conferencia(conn, '11111', intent)
        assert 'Encontrei uma divergência' in out
        assert 'Não encontrei divergência' not in out
