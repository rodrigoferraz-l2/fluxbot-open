"""Continuações curtas das consultas mensais, sem inferir novos filtros."""
import re
import unicodedata
from datetime import datetime

CAMPOS_POR_INTENT = {
    "ultimo_mes": ("mes",),
    "mes_especifico": ("mes",),
    "campo_isolado": ("mes", "ano", "campo"),
    "top_convenios": ("mes", "ano", "tipo", "limite", "inverter", "ordenar_por", "_escopo_resolvido"),
    "ranking_codigos": ("mes", "ano", "tipo", "limite", "inverter", "ordenar_por", "_escopo_resolvido"),
    "top_procedimentos": ("mes", "ano", "tipo", "limite", "inverter", "ordenar_por"),
    "procedimentos_mes": ("mes", "tipo"),
    "glosas_detalhadas": ("mes", "ano"),
}
_MESES = {nome: f"{i:02d}" for i, nome in enumerate(
    "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split(), 1)}


def continuacao_mensal(texto, contexto):
    if not contexto or contexto.get("intent") not in CAMPOS_POR_INTENT:
        return None
    normalizado = "".join(c for c in unicodedata.normalize("NFD", texto.lower())
                          if unicodedata.category(c) != "Mn").strip()
    match = re.fullmatch(r"(?:e\s+)?(?:em\s+)?(" + "|".join(_MESES) +
                         r")(?:\s+(?:de\s+)?(20\d{2}))?\s*[?.!]?", normalizado)
    if not match:
        return None
    anterior = contexto.get("params") or {}
    ano = match[2] or str(anterior.get("mes") or anterior.get("ano") or datetime.now().year)[:4]
    intt = contexto["intent"]
    resultado = {k: anterior[k] for k in CAMPOS_POR_INTENT[intt]
                 if k in anterior and k not in ("mes", "ano")}
    resultado.update(intent="mes_especifico" if intt == "ultimo_mes" else intt,
                     mes=f"{ano}-{_MESES[match[1]]}")
    return resultado
