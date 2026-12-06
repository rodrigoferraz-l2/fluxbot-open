"""Cálculo canônico, compartilhado sem dependências de importação.

The repasse (payout) math is deterministic code, never model output:
gross = productivity / split_factor + surgery + consultation
tax   = gross * tax_rate
net   = gross - tax - apportionment - glosa

Per-clinic rules come from ``db.clinic_config.ClinicConfig``; the legacy
module constants in ``db.constants`` are the example-clinic defaults.
"""
from db.clinic_config import DEFAULT_CONFIG, ClinicConfig
from db.constants import FATOR_SPLIT_MR, ALIQUOTA_IMPOSTO


def calcular(vlr_prod: float, vlr_cir: float, vlr_cons: float,
             rateio: float, glosa: float,
             config: ClinicConfig | None = None) -> dict:
    cfg = config or DEFAULT_CONFIG
    split = cfg.split_factor if cfg.split_factor else FATOR_SPLIT_MR
    taxa = cfg.tax_rate if cfg.tax_rate is not None else ALIQUOTA_IMPOSTO
    bruto = (vlr_prod / split) + vlr_cir + vlr_cons
    imposto = round(bruto * taxa, 2)
    liquido = round(bruto - imposto - rateio - glosa, 2)
    return {'vlr_bruto': round(bruto, 2), 'vlr_imposto': imposto,
            'vlr_rateio': rateio, 'vlr_glosa': round(glosa, 2), 'vlr_liquido': liquido}
