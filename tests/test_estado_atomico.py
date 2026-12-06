"""Cobre as garantias atômicas e o cache de disambiguação persistente."""
import sys
import os
import time
import sqlite3
import pytest


@pytest.fixture
def db_estado(monkeypatch, tmp_path):
    db_path = tmp_path / "estado.db"
    db_dir = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "db"))
    if db_dir not in sys.path:
        sys.path.insert(0, db_dir)
    import schema as schema_mod
    monkeypatch.setattr(schema_mod, "DB_PATH", str(db_path))
    from bot import estado as estado_mod
    monkeypatch.setattr(estado_mod, "DB_PATH", str(db_path), raising=False)
    # init_estado_db usa DB_PATH importado; patcheia também
    estado_mod.init_estado_db()
    return estado_mod


def test_ja_processado_atomico(db_estado):
    estado_mod = db_estado
    assert estado_mod.ja_processado("msg-1") is False
    assert estado_mod.ja_processado("msg-1") is True
    assert estado_mod.ja_processado("msg-2") is False


def test_rate_limit_atomico(db_estado):
    estado_mod = db_estado
    # RATE_LIMIT_MAX = 10 → 11ª chamada deve falhar
    for _ in range(estado_mod.RATE_LIMIT_MAX):
        assert estado_mod.checar_rate_limit("5581999990000") is True
    assert estado_mod.checar_rate_limit("5581999990000") is False


def test_disambiguacao_set_get_clear(db_estado):
    estado_mod = db_estado
    dados = {"candidatos": ["MARIA SILVA", "MARIA SOUZA"], "competencia": "2026-01"}
    estado_mod.set_pendente_disambiguacao("5581988887777", dados)
    out = estado_mod.get_pendente_disambiguacao("5581988887777")
    assert out == dados
    estado_mod.clear_pendente_disambiguacao("5581988887777")
    assert estado_mod.get_pendente_disambiguacao("5581988887777") is None


def test_disambiguacao_expira_apos_ttl(db_estado):
    estado_mod = db_estado
    estado_mod.set_pendente_disambiguacao(
        "5581988887777", {"candidatos": ["X"], "competencia": None}, ttl_seconds=-1
    )
    # já expirado
    assert estado_mod.get_pendente_disambiguacao("5581988887777") is None
