"""
Testa calcular() e calcular_variacao() de db/import_repasses.py.
"""
import pytest
from db.import_repasses import calcular, calcular_variacao


# ---------------------------------------------------------------------------
# calcular()
# ---------------------------------------------------------------------------

def test_caso_normal():
    calc = calcular(4800.00, 7200.00, 1100.00, 810.81, 0)
    assert calc["vlr_bruto"]   == 10700.00
    assert calc["vlr_imposto"] == 2140.00
    assert calc["vlr_rateio"]  == 810.81
    assert calc["vlr_glosa"]   == 0
    assert calc["vlr_liquido"] == 7749.19


def test_com_glosa():
    sem = calcular(4800.00, 7200.00, 1100.00, 810.81, 0)
    com = calcular(4800.00, 7200.00, 1100.00, 810.81, 200.00)
    assert com["vlr_glosa"]   == 200.00
    assert abs(com["vlr_liquido"] - (sem["vlr_liquido"] - 200.00)) < 0.01


def test_tudo_zero():
    calc = calcular(0, 0, 0, 0, 0)
    assert calc["vlr_bruto"]   == 0
    assert calc["vlr_imposto"] == 0
    assert calc["vlr_liquido"] == 0


def test_so_produtividade():
    # prod=5000 → bruto = 5000/2 = 2500; imposto = 500; liquido = 2500-500-500 = 1500
    calc = calcular(5000.00, 0, 0, 500.00, 0)
    assert calc["vlr_bruto"]   == 2500.00
    assert calc["vlr_imposto"] == 500.00
    assert calc["vlr_liquido"] == 1500.00


def test_so_consulta():
    # Caso de exemplo: médica, jan/2026 — só consulta, líquido negativo
    calc = calcular(0, 0, 926.25, 810.81, 0)
    assert calc["vlr_bruto"]   == 926.25
    assert calc["vlr_imposto"] == 185.25
    assert calc["vlr_liquido"] == -69.81


def test_bruto_zero_liquido_negativo():
    # Caso real da auditoria: médico sem receita, só rateio subtraído
    calc = calcular(0, 0, 0, 810.81, 0)
    assert calc["vlr_bruto"]   == 0
    assert calc["vlr_imposto"] == 0
    assert calc["vlr_liquido"] == -810.81


def test_arredondamento_2_casas():
    calc = calcular(100.333, 200.666, 50.111, 0, 0)
    assert calc["vlr_bruto"]   == 300.94
    assert calc["vlr_imposto"] == 60.19
    assert calc["vlr_liquido"] == 240.75
    # Todos os valores têm no máximo 2 casas decimais
    for key, val in calc.items():
        assert val == round(val, 2), f"{key}={val} tem mais de 2 casas decimais"


def test_liquido_negativo_permitido():
    # Líquido negativo não deve levantar exceção — é um valor válido
    try:
        calc = calcular(0, 0, 100.00, 500.00, 0)
        assert calc["vlr_liquido"] < 0
    except Exception as e:
        pytest.fail(f"calcular() levantou exceção inesperada: {e}")


# ---------------------------------------------------------------------------
# calcular_variacao()
# ---------------------------------------------------------------------------

def test_variacao_sem_historico(conn_memoria):
    result = calcular_variacao(conn_memoria, "12345", "2026-01", 5000.0)
    assert result is None


def test_variacao_mes_anterior_zero(conn_memoria):
    conn_memoria.execute("INSERT INTO repasses VALUES (?, ?, ?)", ("12345", "2025-12", 0.0))
    result = calcular_variacao(conn_memoria, "12345", "2026-01", 5000.0)
    assert result is None


def test_variacao_positiva(conn_memoria):
    conn_memoria.execute("INSERT INTO repasses VALUES (?, ?, ?)", ("12345", "2025-12", 4000.0))
    result = calcular_variacao(conn_memoria, "12345", "2026-01", 5000.0)
    assert result == 25.0


def test_variacao_negativa(conn_memoria):
    conn_memoria.execute("INSERT INTO repasses VALUES (?, ?, ?)", ("12345", "2025-12", 5000.0))
    result = calcular_variacao(conn_memoria, "12345", "2026-01", 4000.0)
    assert result == -20.0


def test_variacao_virada_de_ano(conn_memoria):
    # jan/2026 deve comparar com dez/2025
    conn_memoria.execute("INSERT INTO repasses VALUES (?, ?, ?)", ("99999", "2025-12", 3000.0))
    result = calcular_variacao(conn_memoria, "99999", "2026-01", 6000.0)
    assert result == 100.0
