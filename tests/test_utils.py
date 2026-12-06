"""
Testa normalizar_crm() de db/utils.py.
"""
import pandas as pd
from db.utils import normalizar_crm


def test_float_com_zero_decimal():
    assert normalizar_crm(25517.0) == "25517"


def test_int_puro():
    assert normalizar_crm(25517) == "25517"


def test_string_limpa():
    assert normalizar_crm("25517") == "25517"


def test_string_com_zero_decimal():
    assert normalizar_crm("25517.0") == "25517"


def test_string_com_espaco():
    assert normalizar_crm("  25517 ") == "25517"


def test_nan_float():
    assert normalizar_crm(float("nan")) == ""


def test_none():
    assert normalizar_crm(None) == ""


def test_string_vazia():
    assert normalizar_crm("") == ""


def test_pandas_na():
    assert normalizar_crm(pd.NA) == ""


def test_string_nan():
    # Excel às vezes retorna a string 'nan' literal
    assert normalizar_crm("nan") == ""


def test_preserva_zeros_a_esquerda():
    # Importante: não remove zeros à esquerda
    assert normalizar_crm("00123") == "00123"


def test_caso_real_bug_float_do_excel():
    """
    Simula o bug encontrado: Excel retorna CRM como float 25517.0.
    Antes da correção, isso não casava com '25517' no banco.
    """
    crm_do_excel     = 25517.0   # float64 do pandas
    crm_normalizado  = normalizar_crm(crm_do_excel)
    crm_do_banco     = "25517"
    assert crm_normalizado == crm_do_banco
