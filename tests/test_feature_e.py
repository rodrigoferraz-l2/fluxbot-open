"""
Testes Feature E — perfil completo do paciente.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.responder import _formatar_perfil_paciente


def _proc(paciente, tipo, data, procedimento, convenio, valor):
    return {
        "paciente": paciente,
        "tipo": tipo,
        "data_realizacao": data,
        "procedimento": procedimento,
        "convenio": convenio,
        "vlr_repasse": valor,
        "competencia": "2025-12",
    }


# ---------------------------------------------------------------------------
# 1. Perfil único — resposta completa
# ---------------------------------------------------------------------------

def test_perfil_unico_paciente():
    resultados = [
        _proc("PACIENTE DEMO 01", "cirurgia", "2026-01-08", "ARTROSCOPIA DE JOELHO", "UNIMED", 3200.0),
        _proc("PACIENTE DEMO 01", "cirurgia", "2026-01-15", "ARTROSCOPIA DE OMBRO",  "SULAMERICA", 2600.0),
        _proc("PACIENTE DEMO 01", "consulta", "2026-01-18", "CONSULTA ORClínica ExemploDIA",    "BRADESCO SAUDE", 1500.0),
    ]
    resultado = _formatar_perfil_paciente(resultados, "PACIENTE DEMO 01")

    assert "PACIENTE DEMO 01" in resultado or "Paciente Demo 01" in resultado
    assert "3 atendimentos" in resultado
    assert "3 visitas" in resultado
    assert "7.300" in resultado          # total 3200+2600+1500
    assert "ARTROSCOPIA DE JOELHO" in resultado
    assert "UNIMED" in resultado


def test_perfil_unico_contagem_visitas():
    resultados = [
        _proc("JOAO SILVA", "cirurgia", "2026-01-08", "ARTROSCOPIA", "UNIMED", 3000.0),
        _proc("JOAO SILVA", "cirurgia", "2026-01-08", "ENXERTO",     "UNIMED", 2000.0),  # mesma data
        _proc("JOAO SILVA", "consulta", "2026-02-10", "CONSULTA",    "UNIMED", 500.0),
    ]
    resultado = _formatar_perfil_paciente(resultados, "JOAO SILVA")
    assert "2 visitas" in resultado   # 08/01 e 10/02 = 2 datas únicas
    assert "3 atendimentos" in resultado
    assert "5.500" in resultado


def test_perfil_exibe_todos_procedimentos():
    resultados = [
        _proc("MARIA TESTE", "cirurgia", f"2026-01-{i:02d}", "PROC", "UNIMED", 1000.0)
        for i in range(1, 12)  # 11 procedimentos
    ]
    resultado = _formatar_perfil_paciente(resultados, "MARIA TESTE")
    assert "11 atendimentos" in resultado
    assert "e mais" not in resultado


# ---------------------------------------------------------------------------
# 2. Múltiplos pacientes — pede clareza
# ---------------------------------------------------------------------------

def test_multiplos_pacientes_pede_escolha():
    resultados = [
        _proc("JOAO SILVA JUNIOR",  "cirurgia", "2026-01-05", "ARTROSCOPIA", "UNIMED", 3000.0),
        _proc("JOAO SILVA NETO",    "consulta", "2026-01-10", "CONSULTA",    "BRADESCO SAUDE", 500.0),
    ]
    resultado = _formatar_perfil_paciente(resultados, "JOAO SILVA")
    assert "mais de um paciente" in resultado
    assert "JOAO SILVA JUNIOR".title() in resultado or "Joao Silva Junior" in resultado
    assert "JOAO SILVA NETO".title() in resultado or "Joao Silva Neto" in resultado
    assert "nome mais completo" in resultado
