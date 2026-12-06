"""
Utilitários compartilhados entre os scripts de importação.
"""


def normalizar_crm(valor) -> str:
    """
    Normaliza CRM vindo de Excel/string para sempre retornar string limpa.

    Transformações:
    - float 25517.0 → "25517"
    - int 25517 → "25517"
    - str "25517" → "25517"
    - str "25517.0" → "25517"
    - str "  25517 " → "25517"
    - NaN / None / "" / pd.NA → ""

    Não valida dígitos, não adiciona UF, não remove zeros à esquerda.
    Só limpa formato.
    """
    import pandas as pd

    if valor is None:
        return ""
    try:
        if pd.isna(valor):
            return ""
    except (ValueError, TypeError):
        pass
    s = str(valor).strip()
    if not s or s.lower() == "nan":
        return ""
    # Remove sufixo '.0' típico de float
    if "." in s:
        s = s.split(".")[0]
    return s
