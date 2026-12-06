"""Testes dos endpoints /admin/preview-mensagens e /admin/disparar."""
import os
import sys

_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _root)
sys.path.insert(0, os.path.join(_root, "db"))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def app(tmp_path, monkeypatch):
    db = str(tmp_path / "test.db")
    monkeypatch.setenv("BOT_API_TOKEN", "secret-tkn")

    # IMPORTANTE: o codigo de producao usa `from schema import ...` (nao db.schema).
    # Sao modulos diferentes — patch o `schema` (sem prefixo) que e o que vale.
    import schema as schema_mod
    monkeypatch.setattr(schema_mod, "DB_PATH", db, raising=False)
    schema_mod.init_db()

    # admin_routes precisa ser reimportado APOS o monkeypatch, senao captura DB_PATH antigo.
    # Mas como operacao.py importa schema.get_conn diretamente (que olha schema.DB_PATH em runtime),
    # nao precisa reimportar.
    from bot.admin_routes import router as admin_router
    a = FastAPI()
    a.include_router(admin_router)
    return a


@pytest.fixture
def auth_headers():
    return {"Authorization": "Bearer secret-tkn"}


def _conn():
    import schema as schema_mod
    return schema_mod.get_conn()


def test_preview_sem_token_401(app):
    c = TestClient(app)
    r = c.get("/admin/preview-mensagens?competencia=2026-03")
    assert r.status_code in (401, 403)


def test_preview_token_invalido_401(app):
    c = TestClient(app)
    r = c.get(
        "/admin/preview-mensagens?competencia=2026-03",
        headers={"Authorization": "Bearer wrong"},
    )
    assert r.status_code == 401


def test_preview_competencia_vazia(app, auth_headers):
    c = TestClient(app)
    r = c.get("/admin/preview-mensagens?competencia=2099-12", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 0
    assert body["medicos"] == []


def test_preview_com_repasse(app, auth_headers):
    conn = _conn()
    conn.execute("""
        INSERT INTO medicos (crm, nome, telefone, link_powerbi, rateio_fixo, ativo, sexo, apresentacao_enviada)
        VALUES ('T999', 'TESTE DOUTOR', '5511999999999', 'http://x', 0, 1, 'M', 0)
    """)
    conn.execute("""
        INSERT INTO repasses (crm, competencia, mes_referencia,
            vlr_produtividade, vlr_cirurgia, vlr_consulta, vlr_bruto,
            vlr_imposto, vlr_rateio, vlr_glosa, vlr_liquido, variacao_pct,
            num_procedimentos, mensagem_enviada)
        VALUES ('T999', '2026-03', '2025-12', 1000, 500, 200, 1700, 100, 0, 0, 1600, 0, 5, 0)
    """)
    conn.commit()
    conn.close()

    c = TestClient(app)
    r = c.get("/admin/preview-mensagens?competencia=2026-03", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1
    assert body["a_disparar"] == 1
    m = body["medicos"][0]
    assert m["crm"] == "T999"
    assert m["vai_disparar"] is True
    assert m["motivo_skip"] is None


def test_disparar_sem_token_401(app):
    c = TestClient(app)
    r = c.post("/admin/disparar", json={"competencia": "2026-03"})
    assert r.status_code in (401, 403)


def test_disparar_dry_run(app, auth_headers):
    conn = _conn()
    conn.execute("""
        INSERT INTO medicos (crm, nome, telefone, link_powerbi, rateio_fixo, ativo, sexo, apresentacao_enviada)
        VALUES ('T998', 'DRY RUN DR', '5511888888888', 'http://x', 0, 1, 'M', 1)
    """)
    conn.execute("""
        INSERT INTO repasses (crm, competencia, mes_referencia,
            vlr_produtividade, vlr_cirurgia, vlr_consulta, vlr_bruto,
            vlr_imposto, vlr_rateio, vlr_glosa, vlr_liquido, variacao_pct,
            num_procedimentos, mensagem_enviada)
        VALUES ('T998', '2026-03', '2025-12', 500, 0, 0, 500, 50, 0, 0, 450, 0, 2, 0)
    """)
    conn.commit()
    conn.close()

    c = TestClient(app)
    r = c.post(
        "/admin/disparar",
        json={"competencia": "2026-03", "dry_run": True},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["dry_run"] is True
    assert body["disparados"] >= 1
    assert body["falhas"] == 0
    assert any(d["status"] == "dry_run_ok" for d in body["detalhes"])

    conn = _conn()
    row = conn.execute(
        "SELECT mensagem_enviada FROM repasses WHERE crm='T998' AND competencia='2026-03'"
    ).fetchone()
    conn.close()
    assert row["mensagem_enviada"] == 0


def test_disparar_filtra_crms_aprovados(app, auth_headers):
    conn = _conn()
    for crm in ("T996", "T997"):
        conn.execute("""
            INSERT INTO medicos (crm, nome, telefone, link_powerbi, rateio_fixo, ativo, sexo, apresentacao_enviada)
            VALUES (?, 'MED', '5511777', 'http://x', 0, 1, 'M', 1)
        """, (crm,))
        conn.execute("""
            INSERT INTO repasses (crm, competencia, mes_referencia,
                vlr_produtividade, vlr_cirurgia, vlr_consulta, vlr_bruto,
                vlr_imposto, vlr_rateio, vlr_glosa, vlr_liquido, variacao_pct,
                num_procedimentos, mensagem_enviada)
            VALUES (?, '2026-03', '2025-12', 100, 0, 0, 100, 0, 0, 0, 100, 0, 1, 0)
        """, (crm,))
    conn.commit()
    conn.close()

    c = TestClient(app)
    r = c.post(
        "/admin/disparar",
        json={"competencia": "2026-03", "crms_aprovados": ["T996"], "dry_run": True},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    aprovados_status = {d["crm"]: d["status"] for d in body["detalhes"]}
    assert aprovados_status["T996"] == "dry_run_ok"
    assert aprovados_status["T997"] == "nao_aprovado"


def test_disparar_pula_sem_telefone(app, auth_headers):
    conn = _conn()
    conn.execute("""
        INSERT INTO medicos (crm, nome, telefone, link_powerbi, rateio_fixo, ativo, sexo, apresentacao_enviada)
        VALUES ('T995', 'SEM TEL', '', 'http://x', 0, 1, 'M', 1)
    """)
    conn.execute("""
        INSERT INTO repasses (crm, competencia, mes_referencia,
            vlr_produtividade, vlr_cirurgia, vlr_consulta, vlr_bruto,
            vlr_imposto, vlr_rateio, vlr_glosa, vlr_liquido, variacao_pct,
            num_procedimentos, mensagem_enviada)
        VALUES ('T995', '2026-03', '2025-12', 100, 0, 0, 100, 0, 0, 0, 100, 0, 1, 0)
    """)
    conn.commit()
    conn.close()

    c = TestClient(app)
    r = c.post(
        "/admin/disparar",
        json={"competencia": "2026-03", "dry_run": True},
        headers=auth_headers,
    )
    body = r.json()
    medico = next(d for d in body["detalhes"] if d["crm"] == "T995")
    assert medico["status"] == "sem_telefone"
