"""Códigos de procedimento vindos de planilhas e do histórico SQLite."""
import re


def normalizar_cod_proc(valor) -> str:
    """Remove apenas a parte decimal nula, preservando zeros à esquerda."""
    if valor is None:
        return ""
    texto = str(valor).strip()
    if len(texto) >= 2 and texto[0] == texto[-1] and texto[0] in "\"'":
        texto = texto[1:-1].strip()
    match = re.fullmatch(r"([0-9]+)(?:\.0+)?", texto)
    return match.group(1) if match else ""
