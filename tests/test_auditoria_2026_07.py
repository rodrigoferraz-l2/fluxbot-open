"""
Regressões da auditoria de 2026-07-01.

A1 produtividade exibida em dobro | A2 %recorde com líquido negativo
A3 hardening de parsing (anti-500) | B1 glosa por ano de pagamento
B2 acumulado do ano por pagamento  | C1 herança não roda em intents sem contexto
"""
import os
import sys
import sqlite3

_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _root)
sys.path.insert(0, os.path.join(_root, "db"))

import bot.responder as resp
from mensagem import formatar_mensagem


# ---------------------------------------------------------------------------
# A1 — produtividade no breakdown de líquido negativo usa FATOR_SPLIT_MR (÷2)
# ---------------------------------------------------------------------------
def test_a1_produtividade_breakdown_usa_fator_split():
    rep = {
        "competencia": "2026-02",
        "vlr_produtividade": 4800.0,   # RAW → deve exibir 2.400,00 (÷2)
        "vlr_cirurgia": 1000.0,
        "vlr_consulta": 500.0,
        "vlr_bruto": 3900.0,           # 2400 + 1000 + 500
        "vlr_imposto": 3000.0,
        "vlr_rateio": 1000.0,
        "vlr_glosa": 0.0,
        "vlr_liquido": -100.0,         # dispara o breakdown "por que ficou negativo"
    }
    out = resp._formatar_campo_isolado("liquido", rep)
    assert "2.400,00" in out          # produtividade correta (metade do médico)
    assert "4.800,00" not in out      # não o valor RAW dobrado


# ---------------------------------------------------------------------------
# A2 — "% do recorde" não aparece quando o líquido do mês é negativo
# ---------------------------------------------------------------------------
def test_a2_pct_recorde_omitido_quando_negativo(medico_exemplo, repasse_liquido_negativo):
    melhor = {"competencia": "2025-06", "vlr_liquido": 5000.0}
    out = formatar_mensagem(medico_exemplo, repasse_liquido_negativo, melhor,
                            acumulado_ano=1000.0, liquido_anterior=None)
    assert "recorde" not in out


def test_a2_pct_recorde_presente_quando_positivo(medico_exemplo, repasse_normal):
    melhor = {"competencia": "2025-06", "vlr_liquido": 10000.0}
    out = formatar_mensagem(medico_exemplo, repasse_normal, melhor,
                            acumulado_ano=1000.0, liquido_anterior=None)
    assert "recorde" in out


# ---------------------------------------------------------------------------
# A3 — helpers de parsing seguro
# ---------------------------------------------------------------------------
def test_a3_parse_competencia_validos():
    assert resp._parse_competencia("2026-02") == (2026, 2)
    assert resp._parse_competencia("2026-12") == (2026, 12)


def test_a3_parse_competencia_invalidos_retornam_none():
    for bad in ["2026-13", "2026-00", "fevereiro", "", None, "2026", "26-02"]:
        assert resp._parse_competencia(bad) is None, bad


def test_a3_parse_competencia_aceita_mes_sem_zero():
    # robustez: "2026-2" é fevereiro (não deve crashar nem virar None)
    assert resp._parse_competencia("2026-2") == (2026, 2)


def test_a3_dia_mes_seguro():
    assert resp._dia_mes("2026-02-15") == "15/02"
    assert resp._dia_mes("2026") == ""       # sem crash (era IndexError)
    assert resp._dia_mes("") == ""
    assert resp._dia_mes(None) == ""


# ---------------------------------------------------------------------------
# B1/B2 — glosa e acumulado do ano filtram por ano de PAGAMENTO
# ---------------------------------------------------------------------------
_LINHAS = [
    # (crm, competencia, vlr_glosa, vlr_bruto, vlr_liquido)
    ("999", "2025-10", 50.0, 1000.0, 100.0),   # pago jan/2026 → entra
    ("999", "2026-01", 30.0, 1000.0, 200.0),   # pago abr/2026 → entra
    ("999", "2026-10", 999.0, 1000.0, 9999.0), # pago jan/2027 → NÃO entra
]


def _fake_get_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE repasses (crm TEXT, competencia TEXT, "
                 "vlr_glosa REAL, vlr_bruto REAL, vlr_liquido REAL)")
    conn.executemany(
        "INSERT INTO repasses (crm, competencia, vlr_glosa, vlr_bruto, vlr_liquido) "
        "VALUES (?,?,?,?,?)", _LINHAS)
    conn.commit()
    return conn


def test_b1_meses_com_glosa_por_ano_de_pagamento(monkeypatch):
    monkeypatch.setattr(resp, "get_conn", _fake_get_conn)
    meses = resp._meses_com_glosa("999", ano=2026)
    comps = {m["competencia"] for m in meses}
    assert comps == {"2025-10", "2026-01"}     # recebidos em 2026
    assert "2026-10" not in comps              # pago em 2027


def test_b2_acumulado_ano_por_pagamento(monkeypatch):
    monkeypatch.setattr(resp, "get_conn", _fake_get_conn)
    total = resp._acumulado_ano("999", 2026)
    assert total == 300.0                      # 100 + 200 (2026-10 fica de fora)


# ---------------------------------------------------------------------------
# C1 — guard de herança cobre os intents sem contexto
# ---------------------------------------------------------------------------
def test_c1_intents_sem_ctx_cobre_fallback_e_saudacao():
    from bot.webhook import _INTENTS_SEM_CTX
    for i in ("fallback_menu", "saudacao", "ajuda", "desconhecido"):
        assert i in _INTENTS_SEM_CTX
