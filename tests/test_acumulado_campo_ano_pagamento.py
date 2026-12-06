"""
Regressão: campo_isolado anual (_acumulado_campo_ano) deve somar por ano de
PAGAMENTO (competência + 3 meses), não por ano de competência.

Bug observado em 2026-07-01: "quanto de imposto paguei esse ano" pelo caminho
campo_isolado retornava só as competências 2026-xx (2 meses), enquanto a resposta
detalhada (_formatar_imposto_anual, que usa ano de pagamento) somava os 5 repasses
recebidos no ano. Mesma pergunta, valores diferentes.
"""
import sqlite3
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bot.responder as resp


# Competências e seus meses de pagamento (competência + 3):
#   2025-10 → pago Jan/2026   (entra em "recebido 2026")
#   2025-12 → pago Mar/2026   (entra)
#   2026-01 → pago Abr/2026   (entra)
#   2026-09 → pago Dez/2026   (entra)
#   2026-10 → pago Jan/2027   (NÃO entra — competência 2026 mas pago em 2027)
#   2026-12 → pago Mar/2027   (NÃO entra)
_LINHAS = [
    ("999", "2025-10", 100.0),
    ("999", "2025-12", 200.0),
    ("999", "2026-01", 400.0),
    ("999", "2026-09", 800.0),
    ("999", "2026-10", 1600.0),
    ("999", "2026-12", 3200.0),
]


def _fake_get_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE repasses (crm TEXT, competencia TEXT, vlr_imposto REAL)"
    )
    conn.executemany(
        "INSERT INTO repasses (crm, competencia, vlr_imposto) VALUES (?,?,?)",
        _LINHAS,
    )
    conn.commit()
    return conn


def test_acumulado_campo_ano_soma_por_ano_de_pagamento(monkeypatch):
    monkeypatch.setattr(resp, "get_conn", _fake_get_conn)

    total = resp._acumulado_campo_ano("999", 2026, "vlr_imposto")

    # Recebido em 2026 = competências 2025-10..2026-09 = 100+200+400+800
    assert total == 1500.0
    # NÃO deve ser a soma por competência 2026-xx (400+800+1600+3200 = 6000)
    assert total != 6000.0
