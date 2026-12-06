"""
Testes para intent acumulado_historico — regex e formatação.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.intent_regex import classificar_regex
from bot.responder import _formatar_acumulado_historico


# ---------------------------------------------------------------------------
# 1. Regex — acumulado_historico agora vai para Haiku (regex retorna None)
# ---------------------------------------------------------------------------

def test_regex_todos_os_meses():
    assert classificar_regex("em todos os meses") is None


def test_regex_historico_completo():
    assert classificar_regex("histórico completo") is None


def test_regex_desde_o_comeco():
    assert classificar_regex("desde o começo") is None


def test_regex_desde_sempre():
    assert classificar_regex("desde sempre") is None


def test_regex_acumulado_geral():
    assert classificar_regex("acumulado geral") is None


def test_regex_no_total():
    assert classificar_regex("quanto recebi no total?") is None


def test_regex_total_geral():
    assert classificar_regex("meu total geral") is None


# ---------------------------------------------------------------------------
# 2. Regex — não conflita com acumulado_ano (que ainda fica no regex)
# ---------------------------------------------------------------------------

def test_total_no_ano_vai_para_acumulado_ano():
    r = classificar_regex("total no ano")
    assert r is None or r.get("intent") == "acumulado_ano"


def test_total_de_2026_nao_ativa_historico():
    r = classificar_regex("total de 2026")
    assert r is None or r.get("intent") != "acumulado_historico"


def test_acumulado_em_2026_nao_ativa_historico():
    r = classificar_regex("acumulado em 2026")
    assert r is None or r.get("intent") != "acumulado_historico"


def test_esse_ano_no_total_nao_ativa_historico():
    r = classificar_regex("esse ano no total")
    assert r is None or r.get("intent") != "acumulado_historico"


def test_total_historico_sem_ano_ativa():
    # Sem ano explícito → Haiku decide entre acumulado_historico e acumulado_ano
    r = classificar_regex("total histórico")
    assert r is None or r.get("intent") != "acumulado_ano"


# ---------------------------------------------------------------------------
# 3. Formatação
# ---------------------------------------------------------------------------

def test_formatar_historico(monkeypatch):
    dados = {
        "total": 74800.0,
        "num_meses": 6,
        "mes_ini": "2025-09",
        "mes_fim": "2026-02",
    }

    monkeypatch.setattr("bot.responder._acumulado_historico", lambda crm: dados)

    resultado = _formatar_acumulado_historico("99999")
    assert "74.800" in resultado
    assert "Setembro/2025" in resultado
    assert "Fevereiro/2026" in resultado
    assert "6" in resultado
    assert "12.466" in resultado or "12.467" in resultado  # média ~12.466,67


def test_formatar_historico_sem_dados(monkeypatch):
    monkeypatch.setattr("bot.responder._acumulado_historico", lambda crm: {})

    resultado = _formatar_acumulado_historico("99999")
    assert "Não encontrei" in resultado
