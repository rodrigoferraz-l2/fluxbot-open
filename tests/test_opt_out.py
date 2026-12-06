"""test_opt_out — Verifica que intent `opt_out` desativa o médico (UPDATE destrutivo).

Cobre o gap A7 do review de segurança: operação irreversível sem teste de regressão.
"""
import os
import sqlite3
import tempfile
import pytest
from unittest.mock import patch


@pytest.fixture
def db_path():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE medicos (
            crm           TEXT PRIMARY KEY,
            nome          TEXT NOT NULL,
            telefone      TEXT,
            link_powerbi  TEXT,
            rateio_fixo   INTEGER DEFAULT 0,
            ativo         INTEGER DEFAULT 1,
            whatsapp_jid  TEXT,
            sexo          TEXT DEFAULT 'M',
            notas         TEXT
        )
    """)
    conn.execute("""
        INSERT INTO medicos (crm, nome, telefone, ativo, sexo)
        VALUES ('12345', 'DR TESTE SILVA', '5581999990000', 1, 'M')
    """)
    conn.commit()
    conn.close()
    yield path
    os.unlink(path)


def _open(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    return c


def test_opt_out_marca_medico_como_inativo(db_path):
    """Intent opt_out deve setar ativo=0 no banco — operação irreversível, regressão crítica."""
    with patch("bot.responder.get_conn", side_effect=lambda: _open(db_path)):
        from bot.responder import processar
        resposta = processar(
            telefone="5581999990000",
            intent={"intent": "opt_out"},
            estado="ativo",
        )

    c = _open(db_path)
    ativo = c.execute("SELECT ativo FROM medicos WHERE crm = '12345'").fetchone()["ativo"]
    c.close()
    assert ativo == 0, "opt_out deve setar ativo=0"
    assert "removido" in resposta.lower() or "disparos" in resposta.lower()


def test_opt_out_resposta_inclui_caminho_de_volta(db_path):
    """Médico precisa saber como reverter — UX crítica de opt-out irreversível."""
    with patch("bot.responder.get_conn", side_effect=lambda: _open(db_path)):
        from bot.responder import processar
        resposta = processar(
            telefone="5581999990000",
            intent={"intent": "opt_out"},
            estado="ativo",
        )
    assert "gestão" in resposta.lower() or "tope" in resposta.lower()


def test_opt_out_nao_cadastrado_nao_quebra(db_path):
    """Telefone sem cadastro: opt_out não deve estourar — retorna mensagem de não-cadastrado."""
    with patch("bot.responder.get_conn", side_effect=lambda: _open(db_path)):
        from bot.responder import processar
        resposta = processar(
            telefone="5581000000000",
            intent={"intent": "opt_out"},
            estado="ativo",
        )
    assert isinstance(resposta, str) and len(resposta) > 0
    c = _open(db_path)
    ativos = c.execute("SELECT COUNT(*) FROM medicos WHERE ativo = 1").fetchone()[0]
    c.close()
    assert ativos == 1, "médico legítimo não pode ter sido desativado por engano"
