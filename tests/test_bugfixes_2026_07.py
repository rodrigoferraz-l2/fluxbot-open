"""Regressões da caça de bugs de 2026-07-07 (achados 1, 3, 5).

Achado 1 — filtro cross-tenant era pulado (sem log) quando o telefone batia só
           por formato BR alternativo (nono dígito) ou por whatsapp_jid.
Achado 3 — a 1ª pergunta do dia (estado="novo", >24h parado) era engolida pelo
           menu de boas-vindas em vez de respondida.
Achado 5 — glosa com motivo NULL estourava AttributeError no split, o except do
           webhook engolia e o médico não recebia nada.

O achado 4 (verificação LID em dobro) é um `return` faltando no handler async
do /webhook; verificado pela suíte + import-check, sem harness de fluxo próprio.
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
    """Banco temp com medicos + repasses (vazio).

    O médico é cadastrado com o nono dígito (13 dígitos): 5581 9 99990000.
    """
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
        INSERT INTO medicos (crm, nome, telefone, ativo, sexo)
        VALUES ('12345', 'DR TESTE SILVA', '5581999990000', 1, 'M');
        """
    )
    conn.commit()
    conn.close()
    yield path
    os.unlink(path)


# --- Achado 1: filtro cross-tenant não pode ser pulado por formato de telefone ---

def test_crm_autenticado_resolve_por_formato_alternativo(db_path):
    """Médico cadastrado com nono dígito (13); mensagem chega sem o nono (12).
    O CRM que ativa o filtro cross-tenant tem que ser resolvido mesmo assim —
    senão o guardrail de vazamento fica desligado justamente pros médicos com
    formato de telefone divergente."""
    with patch("bot.responder.get_conn", side_effect=lambda: _open(db_path)):
        from bot.webhook import _crm_autenticado
        crm = _crm_autenticado("558199990000")  # 12 dígitos, sem o nono
    assert crm == "12345"


def test_crm_autenticado_none_para_telefone_desconhecido(db_path):
    with patch("bot.responder.get_conn", side_effect=lambda: _open(db_path)):
        from bot.webhook import _crm_autenticado
        assert _crm_autenticado("5599000000000") is None


# --- Achado 3: pergunta real após 24h não pode ser engolida pelas boas-vindas ---

def test_estado_novo_com_pergunta_real_responde_a_pergunta(db_path):
    """Médico volta após 24h (estado='novo') e pergunta o repasse. A resposta tem
    que ser sobre o repasse (aqui, 'não encontrei repasses'), não o menu."""
    with patch("bot.responder.get_conn", side_effect=lambda: _open(db_path)):
        from bot.responder import processar
        resp = processar("5581999990000", {"intent": "ultimo_mes"}, estado="novo")
    low = resp.lower()
    assert "assistente financeiro" not in low and "deseja consultar" not in low, \
        "estado 'novo' engoliu a pergunta com o menu de boas-vindas"


def test_estado_novo_saudacao_ainda_da_boas_vindas(db_path):
    """Saudação de verdade em estado 'novo' continua recebendo boas-vindas."""
    with patch("bot.responder.get_conn", side_effect=lambda: _open(db_path)):
        from bot.responder import processar
        resp = processar("5581999990000", {"intent": "saudacao"}, estado="novo")
    assert "olá" in resp.lower()


# --- Achado 5: glosa com motivo NULL não pode estourar ---

def test_glosas_motivo_nulo_nao_quebra():
    """glosas.motivo é nullable; a formatação não pode levantar AttributeError,
    senão o except do webhook engole e o médico não recebe nada."""
    from bot.responder import _formatar_glosas_detalhadas
    glosas = [{
        "competencia": "2026-05", "vlr_desconto": 120.0, "motivo": None,
        "paciente": "JOAO SILVA", "procedimento": "CONSULTA", "convenio": "UNIMED",
    }]
    out = _formatar_glosas_detalhadas(glosas)  # não pode levantar
    assert isinstance(out, str) and len(out) > 0
    assert "120" in out
