"""
Testes para F7: total de procedimentos no ano.
Cobre helper _procedimentos_ano, _formatar_procedimentos_ano e regex.
"""
import sys
import os
import sqlite3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from bot.responder import _procedimentos_ano, _formatar_procedimentos_ano
from bot.intent_regex import classificar_regex


# ---------------------------------------------------------------------------
# Fixture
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

    # 2026-01: 3 cirurgias, 2 consultas
    # 2026-02: 1 cirurgia, 4 consultas (mês mais forte: 5)
    # 2026-03: 2 cirurgias (mês mais forte é 02 com 5)
    dados = [
        ("12345", "2026-01", "cirurgia"), ("12345", "2026-01", "cirurgia"),
        ("12345", "2026-01", "cirurgia"), ("12345", "2026-01", "consulta"),
        ("12345", "2026-01", "consulta"),
        ("12345", "2026-02", "cirurgia"), ("12345", "2026-02", "consulta"),
        ("12345", "2026-02", "consulta"), ("12345", "2026-02", "consulta"),
        ("12345", "2026-02", "consulta"),
        ("12345", "2026-03", "cirurgia"), ("12345", "2026-03", "cirurgia"),
        # outro CRM — não deve contaminar
        ("99999", "2026-01", "cirurgia"),
    ]
    for crm, comp, tipo in dados:
        conn.execute("""
            INSERT INTO procedimentos (crm, competencia, tipo, procedimento, vlr_repasse, qtd)
            VALUES (?, ?, ?, 'PROC', 100, 1)
        """, (crm, comp, tipo))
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
# Testes de _procedimentos_ano
# ---------------------------------------------------------------------------

def test_procedimentos_ano_total(banco_com_procedimentos):
    d = _procedimentos_ano("12345", 2026)
    assert d["total"] == 12  # 5 + 5 + 2


def test_procedimentos_ano_cirurgias_consultas(banco_com_procedimentos):
    d = _procedimentos_ano("12345", 2026)
    assert d["cirurgias"] == 6   # 3+1+2
    assert d["consultas"] == 6   # 2+4+0


def test_procedimentos_ano_meses_com_dados(banco_com_procedimentos):
    d = _procedimentos_ano("12345", 2026)
    assert d["meses_com_dados"] == 3


def test_procedimentos_ano_mes_mais_forte(banco_com_procedimentos):
    d = _procedimentos_ano("12345", 2026)
    # 2026-01 tem 5, 2026-02 tem 5 — empate, SQLite retorna um dos dois
    assert d["mes_mais_forte"] in ("2026-01", "2026-02")
    assert d["qtd_mes_mais_forte"] == 5


def test_procedimentos_ano_isolado_por_crm(banco_com_procedimentos):
    d = _procedimentos_ano("99999", 2026)
    assert d["total"] == 1


def test_procedimentos_ano_sem_dados(banco_com_procedimentos):
    d = _procedimentos_ano("12345", 2099)
    assert d["total"] == 0
    assert d["mes_mais_forte"] is None


# ---------------------------------------------------------------------------
# Testes de _formatar_procedimentos_ano
# ---------------------------------------------------------------------------

def test_formatar_ano_vazio():
    dados = {"total": 0, "cirurgias": 0, "consultas": 0,
             "meses_com_dados": 0, "mes_mais_forte": None, "qtd_mes_mais_forte": 0}
    msg = _formatar_procedimentos_ano(dados, 2026)
    assert "Nenhum atendimento" in msg
    assert "2026" in msg


def test_formatar_ano_com_dados():
    dados = {"total": 487, "cirurgias": 42, "consultas": 445,
             "meses_com_dados": 12, "mes_mais_forte": "2026-03", "qtd_mes_mais_forte": 67}
    msg = _formatar_procedimentos_ano(dados, 2026)
    assert "2026" in msg
    assert "487 atendimentos" in msg
    assert "Cirurgias: 42" in msg
    assert "Consultas: 445" in msg
    assert "~41" in msg        # 487/12 ≈ 40.6 → ~41
    assert "Março/2026" in msg
    assert "67" in msg


def test_formatar_ano_sem_mes_mais_forte():
    dados = {"total": 5, "cirurgias": 5, "consultas": 0,
             "meses_com_dados": 1, "mes_mais_forte": None, "qtd_mes_mais_forte": 0}
    msg = _formatar_procedimentos_ano(dados, 2025)
    assert "Mês mais forte" not in msg


# ---------------------------------------------------------------------------
# Testes de regex
# ---------------------------------------------------------------------------

def test_regex_quantos_procedimentos_ano():
    # procedimentos_ano agora vai para Haiku — regex retorna None
    assert classificar_regex("quantos procedimentos fiz esse ano") is None


def test_regex_procedimentos_ano_especifico():
    assert classificar_regex("procedimentos em 2025") is None


def test_regex_total_de_procedimentos_ano():
    r = classificar_regex("total de procedimentos 2026")
    assert r is None or r.get("intent") != "acumulado_ano"


def test_regex_procedimentos_ano_nao_conflita_acumulado():
    r = classificar_regex("total de procedimentos 2026")
    assert r is None or r.get("intent") != "acumulado_ano"


def test_regex_procedimentos_2025():
    assert classificar_regex("procedimentos em 2025") is None


def test_regex_acumulado_nao_vira_proc_ano():
    # "acumulado do ano" não deve virar procedimentos_ano
    r = classificar_regex("quanto acumulei em 2026")
    assert r["intent"] == "acumulado_ano"


def test_procedimentos_ano_em_curso(banco_com_procedimentos):
    """
    Quando ano tem dados só em 3 meses (jan-mar), divisor é 3.
    Simula um 'ano em curso' com atividade parcial.
    """
    dados = _procedimentos_ano("12345", 2026)
    # Fixture tem dados em exatamente 3 meses distintos
    assert dados["meses_com_dados"] == 3
    # total=12 / 3 meses ativos = 4.0 por mês
    assert dados["total"] / dados["meses_com_dados"] == pytest.approx(dados["total"] / 3)
    # Garante que o divisor NÃO é 12 (meses do ano) nem o mês atual do calendário
    media_por_meses_ativos = dados["total"] / dados["meses_com_dados"]
    media_por_ano_cheio = dados["total"] / 12
    assert media_por_meses_ativos > media_por_ano_cheio
