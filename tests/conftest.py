import sys
import os
import sqlite3
import pytest

# Garante que o root do projeto está no sys.path para imports tipo "from db.xxx import ..."
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def medico_exemplo():
    """Médico padrão para testes de mensagem."""
    return {
        "crm": "12345",
        "nome": "DR TESTE SILVA",
        "telefone": "5581999990000",
        "link_powerbi": "https://app.powerbi.com/test",
        "rateio_fixo": 0,
        "ativo": 1,
    }


@pytest.fixture
def repasse_normal():
    """Repasse com valores positivos, sem glosa, líquido positivo."""
    return {
        "competencia": "2026-01",
        "mes_referencia": "2025-11",
        "vlr_produtividade": 4800.00,
        "vlr_cirurgia": 7200.00,
        "vlr_consulta": 1100.00,
        "vlr_bruto": 10700.00,
        "vlr_imposto": 2140.00,
        "vlr_rateio": 810.81,
        "vlr_glosa": 0,
        "vlr_liquido": 7749.19,
        "num_procedimentos": 45,
        "variacao_pct": 5.2,
    }


@pytest.fixture
def repasse_liquido_negativo():
    """Caso de exemplo: médica, só consulta, líquido negativo."""
    return {
        "competencia": "2026-01",
        "mes_referencia": "2025-11",
        "vlr_produtividade": 0,
        "vlr_cirurgia": 0,
        "vlr_consulta": 926.25,
        "vlr_bruto": 926.25,
        "vlr_imposto": 185.25,
        "vlr_rateio": 810.81,
        "vlr_glosa": 0,
        "vlr_liquido": -69.81,
        "num_procedimentos": 12,
        "variacao_pct": None,
    }


@pytest.fixture
def conn_memoria():
    """SQLite em memória com schema mínimo de repasses."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE repasses (
            crm TEXT,
            competencia TEXT,
            vlr_liquido REAL,
            PRIMARY KEY (crm, competencia)
        )
    """)
    yield conn
    conn.close()
