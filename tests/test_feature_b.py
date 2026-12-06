"""
Testes Feature B — F5/F7 com total_geral.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.intent_regex import classificar_regex
from bot.responder import _formatar_top_procedimentos_total, _formatar_procedimentos_total


# ---------------------------------------------------------------------------
# 1. Regex — F5/F7 agora vão para Haiku (regex retorna None)
#    total_geral é extraído pelo Haiku via prompt
# ---------------------------------------------------------------------------

def test_f5_top_historico_ativa_total_geral():
    # top_procedimentos agora vai para Haiku
    assert classificar_regex("top procedimentos histórico") is None


def test_f5_top_no_total_ativa_total_geral():
    assert classificar_regex("top procedimentos no total") is None


def test_f5_top_com_ano_nao_ativa_total_geral():
    assert classificar_regex("top procedimentos de 2026") is None


def test_f5_top_sem_modificador_nao_ativa_total_geral():
    assert classificar_regex("top procedimentos") is None


# ---------------------------------------------------------------------------
# 2. Regex — F7 com total_geral agora vai para Haiku
# ---------------------------------------------------------------------------

def test_f7_procedimentos_no_total_ativa_total_geral():
    assert classificar_regex("total de procedimentos histórico") is None


def test_f7_procedimentos_com_ano_nao_ativa_total_geral():
    r = classificar_regex("total de procedimentos 2026")
    assert r is None or r.get("intent") != "acumulado_ano"


# ---------------------------------------------------------------------------
# 3. Sem conflito com acumulado_historico
# ---------------------------------------------------------------------------

def test_top_historico_nao_vira_acumulado_historico():
    r = classificar_regex("top procedimentos histórico")
    assert r is None or r.get("intent") != "acumulado_historico"


# ---------------------------------------------------------------------------
# 4. Formatação F5 total
# ---------------------------------------------------------------------------

def test_formatar_top_total_com_dados():
    procs = [
        {"procedimento": "ARTROSCOPIA DE JOELHO", "total_valor": 9600.0,
         "qtd": 3, "tipo_principal": "cirurgia", "convenio_principal": "UNIMED"},
        {"procedimento": "CONSULTA ORClínica ExemploDIA", "total_valor": 5500.0,
         "qtd": 5, "tipo_principal": "consulta", "convenio_principal": "BRADESCO SAUDE"},
    ]
    resultado = _formatar_top_procedimentos_total(procs, 5)
    assert "histórico completo" in resultado
    assert "ARTROSCOPIA" in resultado
    assert "9.600" in resultado
    assert "5.500" in resultado
    assert "15.100" in resultado  # total dos top 2


def test_formatar_top_total_vazio():
    resultado = _formatar_top_procedimentos_total([], 5)
    assert "Nenhum" in resultado


# ---------------------------------------------------------------------------
# 5. Formatação F7 total
# ---------------------------------------------------------------------------

def test_formatar_procedimentos_total_com_dados():
    dados = {
        "total": 50,
        "cirurgias": 38,
        "consultas": 12,
        "meses_com_dados": 6,
        "mes_mais_forte": "2025-12",
        "qtd_mes_mais_forte": 11,
    }
    resultado = _formatar_procedimentos_total(dados)
    assert "histórico completo" in resultado
    assert "50" in resultado
    assert "38" in resultado
    assert "12" in resultado
    assert "Dezembro/2025" in resultado
    assert "11 atendimentos" in resultado


def test_formatar_procedimentos_total_vazio():
    dados = {"total": 0, "cirurgias": 0, "consultas": 0,
             "meses_com_dados": 0, "mes_mais_forte": None, "qtd_mes_mais_forte": 0}
    resultado = _formatar_procedimentos_total(dados)
    assert "Nenhum" in resultado
