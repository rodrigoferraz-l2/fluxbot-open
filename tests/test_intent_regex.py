"""
Testes para bot/intent_regex.py — classificador de intent por regex.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.intent_regex import classificar_regex


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def intent(msg):
    r = classificar_regex(msg)
    return r["intent"] if r else None


def mes(msg):
    r = classificar_regex(msg)
    return r["mes"] if r else None


def is_none(msg):
    return classificar_regex(msg) is None


def resposta_direta(msg):
    r = classificar_regex(msg)
    return r["resposta_direta"] if r else None


# ---------------------------------------------------------------------------
# 1. Saudação
# ---------------------------------------------------------------------------

def test_saudacao_oi():
    assert intent("oi") == "saudacao"

def test_saudacao_ola():
    assert intent("olá") == "saudacao"

def test_saudacao_bom_dia():
    assert intent("Bom dia!") == "saudacao"

def test_saudacao_boa_tarde():
    assert intent("Boa tarde") == "saudacao"

def test_saudacao_tudo_bem():
    assert intent("tudo bem") == "saudacao"


# ---------------------------------------------------------------------------
# 2. Agradecimento → resposta_direta
# ---------------------------------------------------------------------------

def test_agradecimento_valeu():
    assert classificar_regex("valeu!") == {"intent": "encerramento"}

def test_agradecimento_obrigado():
    assert classificar_regex("Obrigado") == {"intent": "encerramento"}

def test_agradecimento_ok():
    r = classificar_regex("ok")
    assert r["intent"] == "desconhecido"
    assert r["resposta_direta"] is not None


# ---------------------------------------------------------------------------
# 3. Ajuda
# ---------------------------------------------------------------------------

def test_ajuda_keyword():
    assert intent("ajuda") == "ajuda"

def test_ajuda_o_que_voce_faz():
    assert intent("o que você faz?") == "ajuda"

def test_ajuda_menu():
    assert intent("menu") == "ajuda"


# ---------------------------------------------------------------------------
# 4. Acumulado do ano
# ---------------------------------------------------------------------------

def test_acumulado_ano():
    assert intent("quanto acumulei em 2026") == "acumulado_ano"

def test_acumulado_total_ano():
    assert intent("total do ano") == "acumulado_ano"


# ---------------------------------------------------------------------------
# 5. Melhor mês (deve vir ANTES de ultimo_mes nos testes)
# ---------------------------------------------------------------------------

def test_melhor_mes_simples():
    assert intent("meu melhor mês") == "melhor_mes"

def test_melhor_periodo():
    assert intent("qual meu melhor período?") == "melhor_mes"

def test_melhor_nao_vira_ultimo():
    # Garante que "melhor mês" não casa com ultimo_mes
    assert intent("qual foi meu melhor mes") == "melhor_mes"


# ---------------------------------------------------------------------------
# 6. Mês específico
# ---------------------------------------------------------------------------

def test_mes_especifico_por_nome():
    assert intent("me manda fevereiro de 2025") == "mes_especifico"
    assert mes("me manda fevereiro de 2025") == "2025-02"

def test_mes_especifico_iso():
    assert intent("2025-03") == "mes_especifico"
    assert mes("2025-03") == "2025-03"

def test_mes_especifico_mmyyyy():
    assert intent("03/2025") == "mes_especifico"
    assert mes("03/2025") == "2025-03"

def test_mes_especifico_abreviado():
    assert intent("mar 2025") == "mes_especifico"
    assert mes("mar 2025") == "2025-03"

def test_mes_especifico_jan_25():
    assert intent("jan/25") == "mes_especifico"
    assert mes("jan/25") == "2025-01"

def test_mes_especifico_dezembro():
    assert mes("dezembro de 2024") == "2024-12"


# ---------------------------------------------------------------------------
# 7. Último mês
# ---------------------------------------------------------------------------

def test_ultimo_mes_qual_repasse():
    assert intent("qual meu repasse?") == "ultimo_mes"

def test_ultimo_mes_ver_extrato():
    assert intent("quero ver meu extrato") == "ultimo_mes"

def test_ultimo_mes_quanto_ganhei():
    assert intent("quanto ganhei?") == "ultimo_mes"

def test_ultimo_mes_repasse_sozinho():
    assert intent("repasse") == "ultimo_mes"


# ---------------------------------------------------------------------------
# 8. Retorna None para mensagens não reconhecidas
# ---------------------------------------------------------------------------

def test_nao_reconhece_pergunta_generica():
    assert is_none("o que aconteceu com meu paciente?") is True

def test_nao_reconhece_texto_aleatorio():
    assert is_none("isso é muito estranho mesmo") is True
