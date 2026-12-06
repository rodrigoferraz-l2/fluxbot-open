"""Regressões da análise da conversa real de 2026-08-09 (Dr. Wagner).

Achado 1 — "mande todas as cirurgias" (histórico, detalhado) respondia com o
           resumo agregado (procedimentos_total), duas vezes seguidas.
Achado 2 — texto do previsao_pagamento dizia "mês subsequente" mas o exemplo
           usava a regra real (+3 meses) — médico gastou 3 turnos confuso.
Achado 3 — "será pago em agosto?" caía em "Não encontrei repasse para agosto"
           porque o mes_referencia da competência 2026-05 foi importado sem o
           offset +3 (e o fallback 2 de mês futuro não existia).
Achado 4 — "top convênios do ano" ignorava o ano e devolvia o histórico geral.
Achado 5 — convênio "nan" (NaN do pandas) aparecia no ranking de convênios.
"""
import os
import sqlite3
import tempfile
import pytest
from unittest.mock import patch


def _open(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    return c


@pytest.fixture
def db_path():
    """Banco temp com medicos + repasses + procedimentos de 2 anos."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE medicos (
            crm TEXT PRIMARY KEY, nome TEXT NOT NULL, telefone TEXT,
            link_powerbi TEXT, rateio_fixo REAL DEFAULT 0, ativo INTEGER DEFAULT 1,
            whatsapp_jid TEXT, sexo TEXT DEFAULT 'M', notas TEXT
        );
        CREATE TABLE repasses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, crm TEXT NOT NULL,
            competencia TEXT NOT NULL, mes_referencia TEXT NOT NULL,
            vlr_produtividade REAL DEFAULT 0, vlr_cirurgia REAL DEFAULT 0,
            vlr_consulta REAL DEFAULT 0, vlr_bruto REAL DEFAULT 0,
            vlr_imposto REAL DEFAULT 0, vlr_rateio REAL DEFAULT 0,
            vlr_glosa REAL DEFAULT 0, vlr_liquido REAL DEFAULT 0,
            num_procedimentos INTEGER DEFAULT 0, variacao_pct REAL,
            mensagem_enviada INTEGER DEFAULT 0, data_envio TEXT
        );
        CREATE TABLE procedimentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, crm TEXT NOT NULL,
            competencia TEXT NOT NULL, tipo TEXT NOT NULL,
            data_realizacao TEXT, cod_paciente TEXT, paciente TEXT,
            atendimento TEXT, convenio TEXT, cod_proc TEXT, procedimento TEXT,
            qtd INTEGER NOT NULL DEFAULT 1, vlr_repasse REAL NOT NULL DEFAULT 0
        );
        """
    )
    conn.execute(
        "INSERT INTO medicos (crm, nome, telefone) VALUES ('26588', 'WAGNER TESTE COSTA', '5581999990000')"
    )
    # Último repasse fechado: competência 2026-05, paga em 2026-08 (+3)
    conn.execute(
        "INSERT INTO repasses (crm, competencia, mes_referencia, vlr_bruto, vlr_imposto, vlr_rateio, vlr_liquido) "
        "VALUES ('26588', '2026-05', '2026-08', 7500.72, 1500.14, 706.48, 5294.10)"
    )
    # Cirurgias em 2 anos + consultas + convênio 'nan' herdado de import antigo
    conn.executemany(
        "INSERT INTO procedimentos (crm, competencia, tipo, data_realizacao, paciente, convenio, procedimento, vlr_repasse) "
        "VALUES ('26588', ?, ?, ?, ?, ?, ?, ?)",
        [
            ("2025-11", "cirurgia", "2025-10-31", "PAC A", "AMIL", "LIGAMENTO C", 1401.33),
            ("2026-01", "cirurgia", "2026-01-06", "PAC B", "SELECT", "OSTEOTOMIA", 826.43),
            ("2026-03", "cirurgia", "2025-12-09", "PAC C", "CASSI", "FRATURA TIBIA", 1476.60),
            ("2026-01", "consulta", "2026-01-20", "PAC D", "BRADESCO SAUDE", "CONSULTA", 130.00),
            ("2025-12", "consulta", "2025-12-23", "PAC E", "SULAMERICA S/A", "CONSULTA", 130.00),
            ("2026-02", "produtividade", "2026-01-18", "PAC F", "nan", "PRODUTIVIDADE MR", 95.10),
        ],
    )
    conn.commit()
    conn.close()
    yield path
    os.unlink(path)


def _processar(db_path, intent, texto=""):
    from bot import responder
    with patch("bot.responder.get_conn", side_effect=lambda: _open(db_path)), \
         patch.object(responder, "_humanizar", side_effect=lambda nome, resposta, *a, **k: resposta):
        return responder.processar("5581999990000", intent, "ativo", texto)


def _intent_base(**kw):
    base = {
        "intent": None, "mes": None, "ano": None, "limite": None,
        "paciente": None, "tipo": None, "inverter": None, "ordenar_por": None,
        "mes_a": None, "mes_b": None, "total_geral": None, "detalhado": None,
        "campo": None, "resposta_direta": None,
    }
    base.update(kw)
    return base


# ── Achado 1: "mande todas as cirurgias" → lista linha-a-linha, todos os anos ──

def test_todas_cirurgias_historico_lista_linha_a_linha(db_path):
    intent = _intent_base(intent="procedimentos_ano", tipo="cirurgia",
                          total_geral=True, detalhado=True)
    resp = _processar(db_path, intent)
    # As 3 cirurgias (2025 e 2026) aparecem com paciente e valor
    assert "Pac A" in resp and "Pac B" in resp and "Pac C" in resp
    assert "1.401,33" in resp and "826,43" in resp and "1.476,60" in resp
    assert "histórico completo" in resp
    # Não é o resumo agregado
    assert "Média mensal" not in resp


def test_total_geral_sem_detalhado_segue_agregado(db_path):
    intent = _intent_base(intent="procedimentos_ano", total_geral=True)
    resp = _processar(db_path, intent)
    assert "histórico completo" in resp
    assert "Média mensal" in resp


# ── Achado 2: previsao_pagamento com a regra +3 explícita ──

def test_previsao_pagamento_regra_3_meses(db_path):
    intent = _intent_base(intent="previsao_pagamento")
    resp = _processar(db_path, intent)
    assert "subsequente" not in resp
    assert "3 meses após a competência" in resp
    # Personalização com o último repasse fechado (2026-05 → pago até 10/agosto)
    assert "Maio/2026" in resp
    assert "Agosto/2026" in resp


# ── Achado 3: mês de pagamento resolve pra competência (ou explica pendência) ──

def test_mes_pagamento_resolve_competencia(db_path):
    # "será pago em agosto?" → mes_especifico 2026-08 → mes_referencia da comp 2026-05
    intent = _intent_base(intent="mes_especifico", mes="2026-08")
    resp = _processar(db_path, intent)
    assert "Não encontrei" not in resp
    assert "pagamento" in resp.lower()
    assert "maio/2026" in resp.lower()
    assert "5.294,10" in resp


def test_mes_pagamento_futuro_explica_pendencia(db_path):
    # setembro/2026 pagaria junho/2026, que ainda não fechou
    intent = _intent_base(intent="mes_especifico", mes="2026-09")
    resp = _processar(db_path, intent)
    assert "Não encontrei" not in resp
    assert "junho/2026" in resp.lower()
    assert "ainda não" in resp.lower()


# ── Achado 4: top convênios do ano filtra o ano ──

def test_top_convenios_do_ano_filtra(db_path):
    intent = _intent_base(intent="top_convenios", ano=2026)
    resp = _processar(db_path, intent)
    assert "2026" in resp
    assert "Histórico geral" not in resp
    assert "SELECT" in resp and "CASSI" in resp and "BRADESCO SAUDE" in resp
    assert "AMIL" not in resp        # cirurgia de 2025 fica fora
    assert "SULAMERICA" not in resp  # consulta de 2025 fica fora


def test_top_convenios_sem_ano_segue_historico(db_path):
    intent = _intent_base(intent="top_convenios")
    resp = _processar(db_path, intent)
    assert "Histórico geral" in resp
    assert "AMIL" in resp and "SULAMERICA S/A" in resp


# ── Achado 5: convênio "nan" não entra em ranking ──

def test_convenio_nan_fora_do_ranking(db_path):
    for intent in (_intent_base(intent="top_convenios"),
                   _intent_base(intent="top_convenios", ano=2026)):
        resp = _processar(db_path, intent)
        assert " nan " not in resp and " nan —" not in resp and "\nnan" not in resp


def test_txt_helper_nan_vira_vazio():
    import pandas as pd
    from db.importar_procedimentos import _txt
    assert _txt(float("nan")) == ""
    assert _txt(None) == ""
    assert _txt(pd.NA) == ""
    assert _txt("  AMIL  ") == "AMIL"


# ── Regressão do offset: importar_tudo/atualizar_db default +3 ──

def test_offset_default_3():
    import argparse
    from db.importar_tudo import avancar_mes
    assert avancar_mes(2026, 5, 3) == (2026, 8)
    assert avancar_mes(2025, 11, 3) == (2026, 2)
    # o default do argparse nos dois entrypoints é 3
    import re
    for path in ("db/importar_tudo.py", "bot/atualizar_db_sharepoint.py",
                 "db/atualizar_db_sharepoint.py"):
        src = open(os.path.join(os.path.dirname(__file__), "..", path)).read()
        m = re.search(r'"--offset",\s*type=int,\s*default=(\d+)', src)
        assert m and m.group(1) == "3", f"{path}: default offset != 3"
