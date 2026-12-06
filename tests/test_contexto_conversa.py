"""Testes do contexto conversacional curto (I — memória 10min)."""
import os
import sys
import time

_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _root)
sys.path.insert(0, os.path.join(_root, "db"))

import pytest


@pytest.fixture(autouse=True)
def estado_db(tmp_path, monkeypatch):
    """Aponta DB do estado pra arquivo temporário e inicializa."""
    db_path = str(tmp_path / "estado.db")
    # bot.estado e db.schema cacheiam DB_PATH no top-level — patch direto
    import schema as schema_mod
    from bot import estado as est_mod
    monkeypatch.setattr(schema_mod, "DB_PATH", db_path, raising=False)
    monkeypatch.setattr(est_mod, "DB_PATH", db_path, raising=False)
    est_mod.init_estado_db()
    return est_mod


def test_set_get_contexto(estado_db):
    estado_db.set_contexto("5581999", "ultimo_mes", {"mes": "2026-02"})
    ctx = estado_db.get_contexto("5581999")
    assert ctx is not None
    assert ctx["intent"] == "ultimo_mes"
    assert ctx["params"] == {"mes": "2026-02"}


def test_get_sem_contexto_retorna_none(estado_db):
    assert estado_db.get_contexto("5581999") is None


def test_clear_contexto(estado_db):
    estado_db.set_contexto("5581999", "top_procedimentos", {"ano": 2026})
    estado_db.clear_contexto("5581999")
    assert estado_db.get_contexto("5581999") is None


def test_sobrescreve_contexto(estado_db):
    estado_db.set_contexto("5581999", "ultimo_mes", {"mes": "2026-01"})
    estado_db.set_contexto("5581999", "melhor_mes", {})
    ctx = estado_db.get_contexto("5581999")
    assert ctx["intent"] == "melhor_mes"
    assert ctx["params"] == {}


def test_contexto_expira_apos_ttl(estado_db, monkeypatch):
    monkeypatch.setattr(estado_db, "_CONTEXTO_TTL_SECONDS", 1)
    estado_db.set_contexto("5581999", "ultimo_mes", {"mes": "2026-02"})
    # Diferença é em int(time) — precisa passar do segundo cheio
    time.sleep(2.1)
    assert estado_db.get_contexto("5581999") is None


def test_intents_diferentes_telefones_isolados(estado_db):
    estado_db.set_contexto("55811", "ultimo_mes", {"mes": "2026-01"})
    estado_db.set_contexto("55822", "melhor_mes", {"ano": 2025})
    assert estado_db.get_contexto("55811")["intent"] == "ultimo_mes"
    assert estado_db.get_contexto("55822")["intent"] == "melhor_mes"
