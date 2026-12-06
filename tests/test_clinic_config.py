"""Tests for per-clinic configuration (db/clinic_config.py)."""
from db.calculo_repasse import calcular
from db.clinic_config import ClinicConfig, load_config


def test_default_config_is_the_example_clinic():
    cfg = ClinicConfig()
    assert cfg.split_factor == 2.0
    assert cfg.tax_rate == 0.20
    assert cfg.payment_offset_months == 3


def test_calcular_uses_default_config():
    # prod 4800 / 2 + cir 7200 + cons 1100 = 10700 gross; tax 20% = 2140
    out = calcular(4800, 7200, 1100, rateio=810.81, glosa=0)
    assert out["vlr_bruto"] == 10700.00
    assert out["vlr_imposto"] == 2140.00
    assert out["vlr_liquido"] == 7749.19


def test_calcular_uses_custom_clinic_config():
    # Same inputs, different clinic: 60% to the doctor (factor 1/0.6) and 10% tax.
    # prod 4800 * 0.6 = 2880; gross = 2880 + 7200 + 1100 = 11180; tax 1118.
    cfg = ClinicConfig(split_factor=1.6666666667, tax_rate=0.10)
    out = calcular(4800, 7200, 1100, rateio=0, glosa=0, config=cfg)
    assert out["vlr_bruto"] == 11180.00
    assert out["vlr_imposto"] == 1118.00
    assert out["vlr_liquido"] == 10062.00


def test_load_config_without_file_falls_back_to_defaults(tmp_path, monkeypatch):
    monkeypatch.delenv("CLINIC_CONFIG", raising=False)
    cfg = load_config(str(tmp_path / "missing.yaml"))
    assert cfg.clinic_name == "Clínica Exemplo"
    assert cfg.split_factor == 2.0
