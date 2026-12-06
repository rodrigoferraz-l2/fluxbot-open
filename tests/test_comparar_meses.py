"""
Testes para intent comparar_meses — extração regex e formatação.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.intent_regex import classificar_regex, _extrair_todos_meses, _norm
from bot.responder import _formatar_comparacao


# ---------------------------------------------------------------------------
# 1. Extração regex
# ---------------------------------------------------------------------------

def test_regex_compara_com():
    r = classificar_regex("compara novembro com dezembro")
    assert r is not None
    assert r["intent"] == "comparar_meses"
    assert r["mes_a"].endswith("-11")
    assert r["mes_b"].endswith("-12")


def test_regex_vs():
    r = classificar_regex("novembro vs dezembro")
    assert r is not None
    assert r["intent"] == "comparar_meses"
    assert r["mes_a"].endswith("-11")
    assert r["mes_b"].endswith("-12")


def test_regex_versus():
    r = classificar_regex("novembro versus dezembro")
    assert r is not None
    assert r["intent"] == "comparar_meses"


def test_regex_compara_e():
    r = classificar_regex("compara outubro e novembro")
    assert r is not None
    assert r["intent"] == "comparar_meses"
    assert r["mes_a"].endswith("-10")
    assert r["mes_b"].endswith("-11")


def test_regex_com_ano_explicito():
    r = classificar_regex("compara novembro de 2025 com dezembro de 2025")
    assert r is not None
    assert r["intent"] == "comparar_meses"
    assert r["mes_a"] == "2025-11"
    assert r["mes_b"] == "2025-12"


def test_regex_um_mes_nao_ativa():
    r = classificar_regex("compara novembro")
    assert r is None or r.get("intent") != "comparar_meses"


def test_regex_sem_comparar_nao_ativa():
    r = classificar_regex("novembro dezembro")
    assert r is None or r.get("intent") != "comparar_meses"


# ---------------------------------------------------------------------------
# 2. Formatação
# ---------------------------------------------------------------------------

def _make_repasse(mes_ref, liq, bruto, procs):
    return {
        "mes_referencia": mes_ref,
        "vlr_liquido": liq,
        "vlr_bruto": bruto,
        "num_procedimentos": procs,
    }


def test_formatar_comparacao_novembro_vence(monkeypatch):
    rep_nov = _make_repasse("2025-11", 14300.0, 18100.0, 10)
    rep_dez = _make_repasse("2025-12", 12500.0, 15800.0, 8)

    def fake_resolver(crm, mes_ref):
        if mes_ref == "2025-11":
            return rep_nov, "2025-11"
        if mes_ref == "2025-12":
            return rep_dez, "2025-12"
        return None, mes_ref

    monkeypatch.setattr("bot.responder._resolver_mes_ref", fake_resolver)

    resultado = _formatar_comparacao("99999", "2025-11", "2025-12")
    assert "Novembro/2025" in resultado
    assert "Dezembro/2025" in resultado
    assert "Novembro/2025* foi mais forte" in resultado
    assert "▼" in resultado


def test_formatar_comparacao_segundo_vence(monkeypatch):
    rep_a = _make_repasse("2025-11", 9800.0, 12300.0, 6)
    rep_b = _make_repasse("2025-12", 16200.0, 20450.0, 11)

    def fake_resolver(crm, mes_ref):
        if mes_ref == "2025-11":
            return rep_a, "2025-11"
        if mes_ref == "2025-12":
            return rep_b, "2025-12"
        return None, mes_ref

    monkeypatch.setattr("bot.responder._resolver_mes_ref", fake_resolver)

    resultado = _formatar_comparacao("99999", "2025-11", "2025-12")
    assert "Dezembro/2025* foi mais forte" in resultado
    assert "▲" in resultado


def test_formatar_mes_nao_encontrado(monkeypatch):
    def fake_resolver(crm, mes_ref):
        return None, mes_ref

    monkeypatch.setattr("bot.responder._resolver_mes_ref", fake_resolver)

    resultado = _formatar_comparacao("99999", "2025-11", "2025-12")
    assert "Não encontrei" in resultado
