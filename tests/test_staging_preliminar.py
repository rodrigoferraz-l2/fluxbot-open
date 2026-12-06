"""Staging da competência preliminar: a linha sem rateio entra em
`repasses_preliminar` (invisível ao bot), e o supabase_sync escolhe a
tabela-fonte pelo status. Ver docs do FluxBoard (competência preliminar)."""
import sqlite3

from db import schema as db_schema
from db import importar_tudo
from db.supabase_sync import run_sync

# UUID válido de clínica real (Clínica Exemplo), != DEMO_UUID — passa no assert_safe_target.
EXAMPLE_CLINIC = "11111111-1111-1111-1111-111111111111"

COLS = ("crm, competencia, mes_referencia, vlr_produtividade, vlr_cirurgia, "
        "vlr_consulta, vlr_bruto, vlr_imposto, vlr_rateio, vlr_glosa, "
        "vlr_liquido, num_procedimentos")


def _mk_db(tmp_path, monkeypatch):
    dbp = str(tmp_path / "t.db")
    monkeypatch.setattr(db_schema, "DB_PATH", dbp)
    db_schema.init_db()
    return dbp


def _insert_repasse(dbp, tabela, crm="15485", comp="2026-04"):
    conn = sqlite3.connect(dbp)
    conn.execute(
        f"INSERT INTO {tabela} ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (crm, comp, comp, 100, 0, 0, 100, 0, 0, 0, 100, 1),
    )
    conn.commit()
    conn.close()


def test_init_db_cria_repasses_preliminar(tmp_path, monkeypatch):
    dbp = _mk_db(tmp_path, monkeypatch)
    conn = sqlite3.connect(dbp)
    got = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='repasses_preliminar'"
    ).fetchone()
    conn.close()
    assert got is not None


def test_sync_preliminar_le_do_staging(tmp_path, monkeypatch):
    dbp = _mk_db(tmp_path, monkeypatch)
    _insert_repasse(dbp, "repasses_preliminar")
    res = run_sync(EXAMPLE_CLINIC, dbp, dry_run=True, status="preliminar")
    assert res["sucessos"] == 1


def test_sync_final_ignora_o_staging(tmp_path, monkeypatch):
    dbp = _mk_db(tmp_path, monkeypatch)
    _insert_repasse(dbp, "repasses_preliminar")  # só no staging, repasses vazia
    res = run_sync(EXAMPLE_CLINIC, dbp, dry_run=True, status="final")
    assert res["sucessos"] == 0


def test_importar_competencia_roteia_para_staging(tmp_path, monkeypatch):
    dbp = _mk_db(tmp_path, monkeypatch)
    conn = sqlite3.connect(dbp)
    conn.row_factory = sqlite3.Row
    conn.execute("INSERT INTO medicos (crm, nome, telefone) VALUES ('15485','DR X','5581')")
    conn.commit()

    monkeypatch.setattr(importar_tudo, "ler_produtividade", lambda *a: ({"dr x": 1000.0}, {"dr x": 2}))
    monkeypatch.setattr(importar_tudo, "ler_cirurgia", lambda *a: ({}, {}))
    monkeypatch.setattr(importar_tudo, "ler_consulta", lambda *a: ({}, {}))
    monkeypatch.setattr(importar_tudo, "ler_rateio", lambda *a: 0.0)
    monkeypatch.setattr(importar_tudo, "ler_glosa", lambda *a: {})

    ins, sem = importar_tudo.importar_competencia(
        conn, "/x", 2026, 4, 2026, 4, {"dr x": "15485"}, tabela="repasses_preliminar"
    )
    assert ins == 1
    assert conn.execute("SELECT COUNT(*) FROM repasses_preliminar").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM repasses").fetchone()[0] == 0
    conn.close()


def test_filtrar_competencia_none_devolve_tudo():
    comps = [(2026, 2), (2026, 3), (2026, 4)]
    assert importar_tudo.filtrar_competencia(comps, None) == comps


def test_filtrar_competencia_isola_o_mes_alvo():
    comps = [(2026, 2), (2026, 3), (2026, 4)]
    assert importar_tudo.filtrar_competencia(comps, "2026-04") == [(2026, 4)]


def test_filtrar_competencia_alvo_ausente_devolve_vazio():
    comps = [(2026, 2), (2026, 3)]
    assert importar_tudo.filtrar_competencia(comps, "2026-04") == []


def test_filtrar_competencia_formato_invalido_levanta():
    import pytest
    with pytest.raises(ValueError):
        importar_tudo.filtrar_competencia([(2026, 4)], "abril")


def test_importar_competencia_final_vai_pra_repasses(tmp_path, monkeypatch):
    dbp = _mk_db(tmp_path, monkeypatch)
    conn = sqlite3.connect(dbp)
    conn.row_factory = sqlite3.Row
    conn.execute("INSERT INTO medicos (crm, nome, telefone) VALUES ('15485','DR X','5581')")
    conn.commit()

    monkeypatch.setattr(importar_tudo, "ler_produtividade", lambda *a: ({"dr x": 1000.0}, {"dr x": 2}))
    monkeypatch.setattr(importar_tudo, "ler_cirurgia", lambda *a: ({}, {}))
    monkeypatch.setattr(importar_tudo, "ler_consulta", lambda *a: ({}, {}))
    monkeypatch.setattr(importar_tudo, "ler_rateio", lambda *a: 0.0)
    monkeypatch.setattr(importar_tudo, "ler_glosa", lambda *a: {})

    ins, sem = importar_tudo.importar_competencia(
        conn, "/x", 2026, 4, 2026, 4, {"dr x": "15485"}
    )
    assert ins == 1
    assert conn.execute("SELECT COUNT(*) FROM repasses").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM repasses_preliminar").fetchone()[0] == 0
    conn.close()
