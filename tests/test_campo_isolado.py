"""Testes do handler campo_isolado."""
import os
import sys

_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _root)
sys.path.insert(0, os.path.join(_root, "db"))

import pytest


@pytest.fixture
def fake_rep():
    return {
        "competencia": "2026-02",
        "vlr_bruto": 15000.0,
        "vlr_liquido": 12345.67,
        "vlr_glosa": 500.0,
        "vlr_imposto": 1500.0,
        "vlr_rateio": 0.0,
        "variacao_pct": 8.5,
    }


def test_campo_liquido_formata_brl(fake_rep):
    from bot.responder import _formatar_campo_isolado
    out = _formatar_campo_isolado("liquido", fake_rep)
    assert "Líquido" in out
    assert "fevereiro/2026" in out.lower()
    assert "12.345,67" in out


def test_campo_glosa_formata_brl(fake_rep):
    from bot.responder import _formatar_campo_isolado
    out = _formatar_campo_isolado("glosa", fake_rep)
    assert "Glosa" in out
    assert "500,00" in out


def test_campo_bruto(fake_rep):
    from bot.responder import _formatar_campo_isolado
    out = _formatar_campo_isolado("bruto", fake_rep)
    assert "Bruto" in out
    assert "15.000,00" in out


def test_campo_variacao_positiva(fake_rep):
    from bot.responder import _formatar_campo_isolado
    out = _formatar_campo_isolado("variacao", fake_rep)
    assert "📈" in out
    assert "+8.5%" in out


def test_campo_variacao_negativa():
    from bot.responder import _formatar_campo_isolado
    rep = {"competencia": "2026-02", "variacao_pct": -3.2}
    out = _formatar_campo_isolado("variacao", rep)
    assert "📉" in out
    assert "-3.2%" in out


def test_campo_valor_none_mensagem_sem_registro():
    from bot.responder import _formatar_campo_isolado
    rep = {"competencia": "2026-02", "vlr_glosa": None}
    out = _formatar_campo_isolado("glosa", rep)
    assert "Não tenho registro" in out
    assert "fevereiro/2026" in out.lower()


def test_campo_invalido_no_intent_retorna_pedido_reformula(monkeypatch):
    """processar() com campo_isolado mas campo inválido retorna msg amigável."""
    import bot.responder as resp
    monkeypatch.setattr(resp, "_medico_por_telefone", lambda t: {
        "crm": "999001", "nome": "RODRIGO", "sexo": "M",
    })
    out = resp.processar("5581", {"intent": "campo_isolado", "campo": "foo_bar"}, "ativo")
    assert "Não entendi" in out


def test_intents_db_contem_campo_isolado():
    from bot.webhook import _INTENTS_DB
    assert "campo_isolado" in _INTENTS_DB


def test_ctx_herdaveis_contem_campo():
    from bot.webhook import _CTX_HERDAVEIS
    assert "campo" in _CTX_HERDAVEIS


def test_sugestoes_tem_campo_isolado():
    from bot.sugestoes import sugestoes_para
    out = sugestoes_para("campo_isolado")
    assert "💡" in out


def test_heranca_descarta_mes_quando_total_geral():
    """webhook._herdar_params_contexto: se intent novo tem total_geral=True,
    NÃO herda 'mes' do contexto anterior (ano todo descarta o mês)."""
    from bot.webhook import _herdar_params_contexto
    novo = {"intent": "campo_isolado", "total_geral": True, "campo": "rateio"}
    _herdar_params_contexto(novo, {"mes": "2026-02", "campo": "rateio"})
    assert novo.get("mes") in (None, "")
    assert novo.get("campo") == "rateio"


def test_heranca_descarta_mes_quando_ano_explicito():
    from bot.webhook import _herdar_params_contexto
    novo = {"intent": "campo_isolado", "ano": 2025, "campo": "imposto"}
    _herdar_params_contexto(novo, {"mes": "2026-02", "campo": "imposto"})
    assert novo.get("mes") in (None, "")
    assert novo.get("ano") == 2025


def test_handler_anual_quando_total_geral(monkeypatch):
    """Handler campo_isolado: total_geral=True usa _formatar_campo_isolado_ano."""
    import bot.responder as resp
    monkeypatch.setattr(resp, "_medico_por_telefone", lambda t: {
        "crm": "999001", "nome": "RODRIGO", "sexo": "M",
    })
    monkeypatch.setattr(resp, "_acumulado_campo_ano", lambda crm, ano, col: 12345.0)
    out = resp.processar("5581", {
        "intent": "campo_isolado",
        "campo": "rateio",
        "ano": 2026,
        "total_geral": True,
        "mes": "2026-02",  # Haiku pode mandar isso herdado — handler deve ignorar
    }, "ativo")
    assert "2026" in out
    assert "12.345,00" in out
    assert "fevereiro" not in out.lower()
