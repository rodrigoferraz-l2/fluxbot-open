"""
Testes para F4: convênios que mais pagaram.
Cobre helper _top_convenios, _formatar_convenios e regex.
"""
import sys
import os
import sqlite3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from bot.responder import _top_convenios, _formatar_convenios
from bot.intent_regex import classificar_regex


# ---------------------------------------------------------------------------
# Fixture (mesmo padrão de test_top_procedimentos — patcha 'schema', não 'db.schema')
# ---------------------------------------------------------------------------

@pytest.fixture
def banco_com_procedimentos(monkeypatch, tmp_path):
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE procedimentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            crm TEXT, competencia TEXT, tipo TEXT,
            data_realizacao TEXT, cod_paciente TEXT, paciente TEXT,
            atendimento TEXT, convenio TEXT, cod_proc TEXT,
            procedimento TEXT, qtd INTEGER, vlr_repasse REAL
        )
    """)

    dados = [
        ("12345", "2026-01", "cirurgia", "PROC A", 10000, "UNIMED"),
        ("12345", "2026-01", "cirurgia", "PROC A",  8000, "UNIMED"),
        ("12345", "2026-01", "cirurgia", "PROC B",  5000, "BRADESCO"),
        ("12345", "2026-01", "consulta", "PROC C",   150, "AMIL"),
        ("12345", "2026-01", "consulta", "PROC C",   150, "AMIL"),
        ("12345", "2026-01", "cirurgia", "PROC D",  3000, "BRADESCO"),
        ("12345", "2026-01", "cirurgia", "PROC E",   None, None),   # sem convênio
    ]
    for crm, comp, tipo, proc, vlr, conv in dados:
        conn.execute("""
            INSERT INTO procedimentos
            (crm, competencia, tipo, procedimento, vlr_repasse, convenio, qtd)
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (crm, comp, tipo, proc, vlr, conv))
    conn.commit()
    conn.close()

    import sys as _sys
    db_dir = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "db"))
    if db_dir not in _sys.path:
        _sys.path.insert(0, db_dir)
    import schema as schema_mod
    monkeypatch.setattr(schema_mod, "DB_PATH", str(db_path))
    return str(db_path)


# ---------------------------------------------------------------------------
# Testes de _top_convenios
# ---------------------------------------------------------------------------

def test_top_convenios_ordenacao(banco_com_procedimentos):
    convs = _top_convenios("12345", "2026-01")
    assert len(convs) == 3  # UNIMED, BRADESCO, AMIL (sem-convênio excluído)
    assert convs[0]["convenio"] == "UNIMED"
    assert convs[0]["total_valor"] == 18000  # 10000 + 8000
    assert convs[0]["qtd"] == 2


def test_top_convenios_exclui_sem_convenio(banco_com_procedimentos):
    convs = _top_convenios("12345", "2026-01")
    nomes = [c["convenio"] for c in convs]
    assert None not in nomes
    assert "" not in nomes


def test_top_convenios_mes_vazio(banco_com_procedimentos):
    convs = _top_convenios("12345", "2099-12")
    assert convs == []


def test_top_convenios_crm_inexistente(banco_com_procedimentos):
    convs = _top_convenios("99999", "2026-01")
    assert convs == []


def test_top_convenios_bradesco_soma(banco_com_procedimentos):
    convs = _top_convenios("12345", "2026-01")
    bradesco = [c for c in convs if c["convenio"] == "BRADESCO"][0]
    assert bradesco["total_valor"] == 8000  # 5000 + 3000
    assert bradesco["qtd"] == 2


# ---------------------------------------------------------------------------
# Testes de _formatar_convenios
# ---------------------------------------------------------------------------

def test_formatar_convenios_vazio():
    msg = _formatar_convenios([], "2026-01")
    assert "Nenhum procedimento" in msg
    assert "Janeiro/2026" in msg


def test_formatar_convenios_com_dados():
    convs = [
        {"convenio": "UNIMED RECIFE",  "total_valor": 27500, "qtd": 32},
        {"convenio": "BRADESCO SAUDE", "total_valor": 18200, "qtd": 18},
        {"convenio": "AMIL",           "total_valor":  5500, "qtd":  8},
    ]
    msg = _formatar_convenios(convs, "2026-01")
    assert "Convênios que mais pagaram" in msg
    assert "Janeiro/2026" in msg
    assert "UNIMED RECIFE" in msg
    assert "27.500" in msg
    assert "54%" in msg   # 27500 / 51200 = 53.7% → arredonda para 54%
    assert "Total:" in msg


def test_formatar_convenios_percentual_soma_100():
    convs = [
        {"convenio": "A", "total_valor": 75, "qtd": 3},
        {"convenio": "B", "total_valor": 25, "qtd": 1},
    ]
    msg = _formatar_convenios(convs, "2026-03")
    assert "75%" in msg
    assert "25%" in msg


# ---------------------------------------------------------------------------
# Testes de regex
# ---------------------------------------------------------------------------

def test_regex_convenios_bare():
    # top_convenios agora vai para Haiku — regex retorna None
    assert classificar_regex("convênios") is None


def test_regex_convenios_quais():
    assert classificar_regex("quais convênios mais pagaram") is None


def test_regex_top_convenios():
    assert classificar_regex("top convênios") is None


def test_regex_convenios_com_mes_nome():
    r = classificar_regex("convênios de janeiro 2026")
    assert r is None or r.get("intent") != "mes_especifico"


def test_regex_convenios_com_mes_iso():
    r = classificar_regex("convênios em 2026-01")
    assert r is None or r.get("intent") != "mes_especifico"


def test_regex_convenios_nao_conflita_mes_especifico():
    r = classificar_regex("convênios de janeiro 2026")
    assert r is None or r.get("intent") != "mes_especifico"
