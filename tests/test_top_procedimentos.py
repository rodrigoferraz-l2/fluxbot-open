"""
Testes para F5: top procedimentos mais rentáveis.
Cobre helper _top_procedimentos, _formatar_top_procedimentos e regex.
"""
import sys
import os
import sqlite3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from bot.responder import _top_procedimentos, _formatar_top_procedimentos
from bot.intent_regex import classificar_regex


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def banco_com_procedimentos(monkeypatch, tmp_path):
    """Popula um banco temporário com procedimentos de teste."""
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
    conn.execute("""
        CREATE TABLE repasses (
            crm TEXT, competencia TEXT, vlr_bruto REAL,
            PRIMARY KEY (crm, competencia)
        )
    """)

    # Procedimentos do CRM 12345 em 2026-01
    dados = [
        ("12345", "2026-01", "cirurgia", "ARTROPLASTIA JOELHO", 10000, "UNIMED"),
        ("12345", "2026-01", "cirurgia", "ARTROPLASTIA JOELHO",  8500, "UNIMED"),
        ("12345", "2026-01", "cirurgia", "ARTROPLASTIA JOELHO",  9000, "BRADESCO"),
        ("12345", "2026-01", "consulta", "CONSULTA CONSULTORIO",  150, "UNIMED"),
        ("12345", "2026-01", "consulta", "CONSULTA CONSULTORIO",  150, "AMIL"),
        ("12345", "2026-01", "cirurgia", "MENISCECTOMIA",         5000, "UNIMED"),
    ]
    for crm, comp, tipo, proc, vlr, conv in dados:
        conn.execute("""
            INSERT INTO procedimentos
            (crm, competencia, tipo, procedimento, vlr_repasse, convenio, qtd)
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (crm, comp, tipo, proc, vlr, conv))
    conn.execute("INSERT INTO repasses VALUES ('12345', '2026-01', 32800)")
    conn.commit()
    conn.close()

    # bot/responder.py importa get_conn via sys.path.insert no diretório db/,
    # então o módulo fica registrado em sys.modules como 'schema', não 'db.schema'.
    # Precisamos patchear o mesmo objeto de módulo que get_conn usa.
    import importlib
    import sys as _sys
    db_dir = os.path.join(os.path.dirname(__file__), "..", "db")
    db_dir = os.path.normpath(db_dir)
    if db_dir not in _sys.path:
        _sys.path.insert(0, db_dir)
    import schema as schema_mod
    monkeypatch.setattr(schema_mod, "DB_PATH", str(db_path))
    return str(db_path)


# ---------------------------------------------------------------------------
# Testes de _top_procedimentos
# ---------------------------------------------------------------------------

def test_top_procedimentos_ordenacao(banco_com_procedimentos):
    procs = _top_procedimentos("12345", "2026-01", 5)
    assert len(procs) == 3  # 3 procedimentos distintos
    assert procs[0]["procedimento"] == "ARTROPLASTIA JOELHO"
    assert procs[0]["total_valor"] == 27500  # 10000+8500+9000
    assert procs[0]["qtd"] == 3
    assert procs[0]["tipo_principal"] == "cirurgia"
    assert procs[0]["convenio_principal"] == "UNIMED"  # 2x UNIMED, 1x BRADESCO


def test_top_procedimentos_limite(banco_com_procedimentos):
    procs = _top_procedimentos("12345", "2026-01", 2)
    assert len(procs) == 2
    # Garante que os 2 primeiros são os mais caros
    assert procs[0]["procedimento"] == "ARTROPLASTIA JOELHO"
    assert procs[1]["procedimento"] == "MENISCECTOMIA"


def test_top_procedimentos_mes_vazio(banco_com_procedimentos):
    procs = _top_procedimentos("12345", "2099-12", 5)
    assert procs == []


def test_top_procedimentos_crm_inexistente(banco_com_procedimentos):
    procs = _top_procedimentos("99999", "2026-01", 5)
    assert procs == []


def test_top_procedimentos_convenio_empate(banco_com_procedimentos):
    # CONSULTA tem 1x UNIMED + 1x AMIL — empate no convênio
    # convenio_principal deve ser determinístico (um dos dois, consistente)
    procs = _top_procedimentos("12345", "2026-01", 5)
    consulta = [p for p in procs if p["procedimento"] == "CONSULTA CONSULTORIO"][0]
    assert consulta["convenio_principal"] in ["UNIMED", "AMIL"]


def test_top_procedimentos_tipo_consulta(banco_com_procedimentos):
    procs = _top_procedimentos("12345", "2026-01", 5)
    consulta = [p for p in procs if p["procedimento"] == "CONSULTA CONSULTORIO"][0]
    assert consulta["tipo_principal"] == "consulta"


# ---------------------------------------------------------------------------
# Testes de _formatar_top_procedimentos
# ---------------------------------------------------------------------------

def test_formatar_top_procedimentos_vazio():
    msg = _formatar_top_procedimentos([], "2026-01", 0)
    assert "Nenhum atendimento" in msg
    assert "Janeiro/2026" in msg


def test_formatar_top_procedimentos_com_dados():
    procs = [{
        "procedimento": "ARTROPLASTIA JOELHO",
        "total_valor": 27500,
        "qtd": 3,
        "tipo_principal": "cirurgia",
        "convenio_principal": "UNIMED",
    }]
    msg = _formatar_top_procedimentos(procs, "2026-01", 32800)
    assert "Atendimento mais rentável" in msg  # singular correto (Bug 4)
    assert "ARTROPLASTIA JOELHO" in msg
    assert "27.500" in msg
    assert "UNIMED" in msg
    assert "84%" in msg  # 27500/32800 ≈ 84%


def test_formatar_top_sem_bruto():
    procs = [{
        "procedimento": "CONSULTA",
        "total_valor": 1000,
        "qtd": 10,
        "tipo_principal": "consulta",
        "convenio_principal": "AMIL",
    }]
    msg = _formatar_top_procedimentos(procs, "2026-02", 0)
    assert "%" not in msg  # sem bruto, não mostra percentual
    assert "1.000" in msg


# ---------------------------------------------------------------------------
# Testes de regex
# ---------------------------------------------------------------------------

def test_regex_top_procedimentos():
    # top_procedimentos agora vai para Haiku — regex retorna None
    assert classificar_regex("top procedimentos") is None


def test_regex_top_com_limite():
    assert classificar_regex("top 10 procedimentos") is None


def test_regex_top_limite_clamp_maximo():
    assert classificar_regex("top 99 procedimentos") is None


def test_regex_top_limite_clamp_minimo():
    assert classificar_regex("top 0 procedimentos") is None


def test_regex_mais_rentaveis():
    # F5: o regex passou a classificar "mais rentáveis" como top_procedimentos
    # diretamente (antes caía no Haiku). Comportamento intencional do WIP.
    r = classificar_regex("meus procedimentos mais rentáveis")
    assert r is not None and r.get("intent") == "top_procedimentos"


def test_regex_top_com_mes_nome():
    # Haiku extrai mes e limite — regex só garante que não classifica como mes_especifico
    r = classificar_regex("top procedimentos de janeiro 2026")
    assert r is None or r.get("intent") != "mes_especifico"


def test_regex_top_com_mes_iso_inline():
    r = classificar_regex("top procedimentos de 2026-01")
    assert r is None or r.get("intent") != "mes_especifico"


def test_regex_top_sem_mes():
    assert classificar_regex("top procedimentos") is None


def test_regex_top_nao_conflita_com_mes_especifico():
    r = classificar_regex("top procedimentos de janeiro 2026")
    assert r is None or r.get("intent") != "mes_especifico"
