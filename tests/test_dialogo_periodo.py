"""Continuidade real do webhook; somente a interpretação pelo provedor é simulada."""
from unittest.mock import Mock

import pytest

from bot import dialogo_semantico as d
from tests.test_procedimento_codigo import banco
from tests.test_dialogo_fluxo import fluxo


@pytest.mark.parametrize('pergunta', [
    'Isso é competência ou pagamento?',
    'Esse mês é de competência ou de pagamento?',
    'Qual a competência desse repasse?',
    'Qual o mês de pagamento desse repasse?',
])
def test_esclarecer_periodo_preserva_analise_e_permite_continuar(fluxo, pergunta):
    enviar, chamadas, estado, _ = fluxo
    out = enviar('Explique meu repasse pago em maio de 2026', {
        'acao': 'composicao', 'mes': '2026-05', 'base_periodo': 'pagamento',
    })
    assert 'Competência: 2026-02' in out and 'R$ 160,00' in out
    out = enviar(pergunta)
    assert 'Competência: 2026-02' in out
    assert 'pagamento de referência: 2026-05' in out
    assert 'não confirma' in out and 'bancário' in out
    assert 'R$' not in out
    assert len(chamadas) == 1, 'esclarecimento factual não precisa de nova inferência'
    ctx = estado.get_contexto('5581999990001')['params']
    assert ctx['mes'] == '2026-02' and ctx['objetivo'] == 'composicao'
    assert 'esclarecer_periodo' not in ctx

    out = enviar('Compare com a competência anterior', {
        'acao': 'variacao', 'referencia': 'mes_anterior',
    })
    assert 'diminuiu R$ 50,00' in out
    out = enviar('Agora resume', {
        'acao': 'variacao', 'referencia': 'mes_anterior', 'formato': 'direto',
    })
    assert 'Anterior: R$ 210,00. Atual: R$ 160,00' in out
    assert chamadas[-1]['estado']['objetivo'] == 'variacao'


def test_esclarecimento_nao_apaga_conclusao_da_conferencia(fluxo):
    enviar, chamadas, estado, _ = fluxo
    enviar('Confira meu repasse da competência fevereiro de 2026', {
        'acao': 'conferencia', 'mes': '2026-02',
    })
    anterior = estado.get_contexto('5581999990001')['params']
    out = enviar('Isso é competência ou pagamento?')
    assert 'Competência: 2026-02' in out
    atual = estado.get_contexto('5581999990001')['params']
    assert atual['objetivo'] == 'conferencia'
    assert atual.get('resultado_conferencia') == anterior.get('resultado_conferencia')
    enviar('E então, está tudo certo?', {'acao': 'retomar_conclusao'})
    assert chamadas[-1]['estado']['objetivo'] == 'conferencia'


def test_esclarecimento_nao_remove_restricao_pendente(fluxo):
    enviar, _, estado, _ = fluxo
    estado.set_contexto('5581999990001', d.INTENT, {
        'mes': '2026-02', 'objetivo': 'composicao', 'restricao_pendente': True,
    })
    out = enviar('Isso é competência ou pagamento?')
    assert 'não consigo aplicar esse filtro' in out.lower()
    assert estado.get_contexto('5581999990001')['params']['restricao_pendente']


@pytest.mark.parametrize('pergunta', [
    'Isso é competência ou pagamento do outro médico?',
    'Isso é competência ou pagamento? Compare com junho.',
    'Qual o mês de pagamento desse repasse do hospital X?',
])
def test_pedido_misto_nao_vira_esclarecimento_incompleto(monkeypatch, pergunta):
    monkeypatch.setenv('DIALOGO_SEMANTICO', '1')
    decidir = Mock(return_value=d.Plano(acao='fora_escopo'))
    monkeypatch.setattr(d, 'decidir', decidir)
    ctx = {'intent': d.INTENT, 'params': {'mes': '2026-02', 'objetivo': 'composicao'}}
    result = d.classificar_dialogo(pergunta, ctx)
    assert not result.get('esclarecer_periodo')
    decidir.assert_called_once()


def test_esclarecimento_nao_inventa_periodo_sem_contexto(monkeypatch):
    monkeypatch.setenv('DIALOGO_SEMANTICO', '1')
    modelo = Mock(side_effect=AssertionError('não há contexto analítico'))
    monkeypatch.setattr(d, '_get_client', modelo)
    assert d.classificar_dialogo('Isso é competência ou pagamento?') is None
    modelo.assert_not_called()


def test_contexto_analitico_legado_preserva_variacao(monkeypatch, banco):
    monkeypatch.setenv('DIALOGO_SEMANTICO', '1')
    modelo = Mock(side_effect=AssertionError('não chamar modelo'))
    monkeypatch.setattr(d, '_get_client', modelo)
    ctx = {'intent': 'analise_repasse', 'params': {
        'mes': '2026-02', 'modo_analise': 'variacao', 'base_periodo': 'competencia',
    }}
    intent = d.classificar_dialogo('Isso é competência ou pagamento?', ctx)
    assert intent['objetivo'] == 'variacao' and intent['esclarecer_periodo']
    with banco.get_conn() as conn:
        # O contexto não autoriza inventar um registro que não existe na origem.
        out = d.responder_dialogo(conn, '11111', intent)
    assert 'Não encontrei repasse consolidado' in out
    modelo.assert_not_called()


def test_esclarecimento_respeita_flag_e_cadastro_do_piloto(monkeypatch):
    ctx = {'intent': d.INTENT, 'params': {'mes': '2026-02', 'objetivo': 'composicao'}}
    monkeypatch.setenv('DIALOGO_SEMANTICO', '0')
    assert d.classificar_dialogo('Isso é competência ou pagamento?', ctx) is None
    monkeypatch.setenv('DIALOGO_SEMANTICO', '1')
    monkeypatch.setenv('DIALOGO_SEMANTICO_CRMS', '11111')
    assert d.classificar_dialogo_piloto('Isso é competência ou pagamento?', ctx, '22222') is None


def test_mes_pagamento_ambiguo_nao_escolhe_competencia(banco):
    from tests.test_analise_repasse import rep
    with banco.get_conn() as conn:
        rep(conn, '11111', '2026-01', '2026-05')
        rep(conn, '11111', '2026-02', '2026-05')
        out = d.responder_dialogo(conn, '11111', {
            'objetivo': 'composicao', 'esclarecer_periodo': True,
            'mes': '2026-05', 'base_periodo': 'pagamento',
        })
    assert 'mais de uma competência' in out and 'Informe a competência' in out
    assert 'R$' not in out


def test_esclarecimento_sem_cadastro_nao_consulta_banco():
    conn = Mock()
    assert 'identificar seu cadastro' in d.responder_dialogo(conn, None, {
        'objetivo': 'composicao', 'esclarecer_periodo': True, 'mes': '2026-02',
    })
    conn.execute.assert_not_called()
