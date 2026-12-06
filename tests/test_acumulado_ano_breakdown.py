"""
Testes para _formatar_acumulado_ano — total + breakdown mensal por ano de pagamento.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.responder import _formatar_acumulado_ano, _comp_para_mes_pagamento


def _fake_meses_pagamento(crm, ano):
    if ano == 2026:
        # Competência out/2025 → pago jan/2026; competência jan/2026 → pago abr/2026
        return [
            {"competencia": "2025-10", "vlr_liquido": 9800.0,  "vlr_imposto": 1960.0, "num_procedimentos": 6},
            {"competencia": "2026-01", "vlr_liquido": 16200.0, "vlr_imposto": 3240.0, "num_procedimentos": 11},
        ]
    return []


def test_formatar_acumulado_ano_com_dados(monkeypatch):
    monkeypatch.setattr("bot.responder._meses_do_ano_pagamento", _fake_meses_pagamento)

    resultado = _formatar_acumulado_ano("99999", 2026)
    assert "26.000" in resultado        # total 9800 + 16200
    assert "2026" in resultado
    assert "9.800" in resultado
    assert "16.200" in resultado
    assert "6 proc." in resultado
    assert "11 proc." in resultado
    assert "Meses com pagamento: 2" in resultado
    # Exibe mês de pagamento, não competência
    assert "Jan/2026" in resultado      # 2025-10 + 3 = jan/2026
    assert "Abr/2026" in resultado      # 2026-01 + 3 = abr/2026
    # Mostra referência da competência
    assert "25/10" in resultado
    assert "26/01" in resultado


def test_formatar_acumulado_ano_sem_dados(monkeypatch):
    monkeypatch.setattr("bot.responder._meses_do_ano_pagamento", lambda crm, ano: [])

    resultado = _formatar_acumulado_ano("99999", 2025)
    assert "Não encontrei" in resultado
    assert "2025" in resultado


def test_comp_para_mes_pagamento_sem_virada():
    assert _comp_para_mes_pagamento("2026-01") == "Abr/2026"
    assert _comp_para_mes_pagamento("2026-09") == "Dez/2026"


def test_comp_para_mes_pagamento_com_virada_ano():
    assert _comp_para_mes_pagamento("2025-10") == "Jan/2026"
    assert _comp_para_mes_pagamento("2025-11") == "Fev/2026"
    assert _comp_para_mes_pagamento("2025-12") == "Mar/2026"
