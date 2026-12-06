"""
Testa parse_valor() de db/import_repasses.py.
Inclui casos reais identificados na auditoria: 76 linhas de cirurgia com
valores em formato BR string ("2.243,06") misturados com floats.
"""
import pandas as pd
from db.import_repasses import parse_valor


def test_floats_puros():
    s = pd.Series([1000.0, 2500.50, 0.99])
    result = parse_valor(s)
    assert list(result) == [1000.0, 2500.50, 0.99]


def test_string_formato_br():
    """Caso real: 76 linhas da cirurgia têm valores como '2.243,06'."""
    s = pd.Series(["2.243,06", "1.995,79", "225,51"])
    result = parse_valor(s)
    assert abs(result.iloc[0] - 2243.06) < 0.01
    assert abs(result.iloc[1] - 1995.79) < 0.01
    assert abs(result.iloc[2] - 225.51)  < 0.01


def test_mix_float_string_int():
    s = pd.Series([1000.0, "2.500,50", 300])
    result = parse_valor(s)
    assert abs(result.iloc[0] - 1000.0)  < 0.01
    assert abs(result.iloc[1] - 2500.50) < 0.01
    assert abs(result.iloc[2] - 300.0)   < 0.01


def test_nan_vira_zero():
    s = pd.Series([1000.0, None, float("nan")])
    result = parse_valor(s)
    assert result.iloc[0] == 1000.0
    assert result.iloc[1] == 0.0
    assert result.iloc[2] == 0.0


def test_serie_vazia():
    s = pd.Series([], dtype=float)
    result = parse_valor(s)
    assert len(result) == 0
