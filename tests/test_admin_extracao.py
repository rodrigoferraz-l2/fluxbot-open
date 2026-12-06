"""Testes dos endpoints /admin/upload-pdfs, /admin/extrair, /admin/sharepoint/append, /admin/db/atualizar.

Mockam Docker/subprocess pra nao depender de imagem pipeline-tope ou rede SharePoint.
"""
import os
import sys

_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _root)
sys.path.insert(0, os.path.join(_root, "db"))

import io
import pytest
from unittest.mock import patch, MagicMock
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "secret-tkn")
    # redireciona JOBS_BASE pra tmp_path pra nao poluir /tmp do dev
    import operacao_extracao
    monkeypatch.setattr(operacao_extracao, "JOBS_BASE", str(tmp_path / "jobs"))

    # schema setup minimo (alguns testes precisam de DB)
    import schema as schema_mod
    monkeypatch.setattr(schema_mod, "DB_PATH", str(tmp_path / "test.db"), raising=False)
    schema_mod.init_db()

    from bot.admin_routes import router as admin_router
    a = FastAPI()
    a.include_router(admin_router)
    return a


@pytest.fixture
def auth_headers():
    return {"Authorization": "Bearer secret-tkn"}


def _fake_pdf_bytes(label="GLOSA TEST"):
    return f"%PDF-1.4\n{label}\n%%EOF".encode("ascii")


# ------------------------------------------------------------
# /admin/upload-pdfs
# ------------------------------------------------------------

def test_upload_sem_token_401(app):
    c = TestClient(app)
    r = c.post("/admin/upload-pdfs", files={})
    assert r.status_code in (401, 403)


def test_upload_gera_job_id_quando_nao_fornecido(app, auth_headers):
    c = TestClient(app)
    r = c.post(
        "/admin/upload-pdfs",
        files={"glosa": ("glosa.pdf", _fake_pdf_bytes(), "application/pdf")},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert "job_id" in body and len(body["job_id"]) >= 8
    assert "glosa" in body["tipos_disponiveis"]
    assert os.path.isfile(body["salvos"]["glosa"]["path"])


def test_upload_aceita_4_tipos(app, auth_headers):
    c = TestClient(app)
    r = c.post(
        "/admin/upload-pdfs",
        files={
            "glosa": ("g.pdf", _fake_pdf_bytes("G"), "application/pdf"),
            "produtividade": ("p.pdf", _fake_pdf_bytes("P"), "application/pdf"),
            "honorarios_consulta": ("hc.pdf", _fake_pdf_bytes("HC"), "application/pdf"),
            "honorarios_cirurgia": ("hcir.pdf", _fake_pdf_bytes("HCir"), "application/pdf"),
        },
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert set(body["tipos_disponiveis"]) == {
        "glosa", "produtividade", "honorarios_consulta", "honorarios_cirurgia"
    }


def test_upload_reusa_job_id_existente(app, auth_headers):
    c = TestClient(app)
    # primeiro upload
    r1 = c.post(
        "/admin/upload-pdfs",
        files={"glosa": ("g.pdf", _fake_pdf_bytes("G1"), "application/pdf")},
        data={"job_id": "abc12345"},
        headers=auth_headers,
    )
    assert r1.json()["job_id"] == "abc12345"

    # segundo upload no MESMO job
    r2 = c.post(
        "/admin/upload-pdfs",
        files={"produtividade": ("p.pdf", _fake_pdf_bytes("P1"), "application/pdf")},
        data={"job_id": "abc12345"},
        headers=auth_headers,
    )
    body = r2.json()
    assert body["job_id"] == "abc12345"
    # ambos os tipos devem estar disponiveis
    assert set(body["tipos_disponiveis"]) >= {"glosa", "produtividade"}


# ------------------------------------------------------------
# /admin/upload-pdfs — hardening (A5)
# ------------------------------------------------------------

def test_upload_rejeita_job_id_com_path_traversal(app, auth_headers):
    c = TestClient(app)
    r = c.post(
        "/admin/upload-pdfs",
        files={"glosa": ("g.pdf", _fake_pdf_bytes(), "application/pdf")},
        data={"job_id": "../etc/passwd"},
        headers=auth_headers,
    )
    assert r.status_code == 400
    assert "job_id" in r.json()["detail"].lower()


def test_upload_rejeita_job_id_com_caracteres_invalidos(app, auth_headers):
    c = TestClient(app)
    r = c.post(
        "/admin/upload-pdfs",
        files={"glosa": ("g.pdf", _fake_pdf_bytes(), "application/pdf")},
        data={"job_id": "job id com espaço"},
        headers=auth_headers,
    )
    assert r.status_code == 400


def test_upload_aceita_job_id_valido(app, auth_headers):
    c = TestClient(app)
    r = c.post(
        "/admin/upload-pdfs",
        files={"glosa": ("g.pdf", _fake_pdf_bytes(), "application/pdf")},
        data={"job_id": "abc-123_xyz"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["job_id"] == "abc-123_xyz"


def test_upload_rejeita_arquivo_sem_magic_bytes_pdf(app, auth_headers):
    """PDF spoof: extensão .pdf mas conteúdo não começa com %PDF-."""
    c = TestClient(app)
    r = c.post(
        "/admin/upload-pdfs",
        files={"glosa": ("g.pdf", b"this is not a real pdf", "application/pdf")},
        headers=auth_headers,
    )
    assert r.status_code == 200  # endpoint não aborta, só pula o tipo
    body = r.json()
    assert "error" in body["salvos"]["glosa"]
    assert "glosa" not in body["tipos_disponiveis"]


def test_upload_aceita_xlsx_com_magic_bytes_validos(app, auth_headers):
    c = TestClient(app)
    # XLSX é um zip: começa com PK\x03\x04
    xlsx_bytes = b"PK\x03\x04" + b"\x00" * 100
    r = c.post(
        "/admin/upload-pdfs",
        files={"glosa": ("g.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert "glosa" in r.json()["tipos_disponiveis"]


def test_extrair_rejeita_job_id_path_traversal(app, auth_headers):
    """A6 — defesa em profundidade: pydantic valida job_id antes do handler."""
    c = TestClient(app)
    r = c.post(
        "/admin/extrair",
        json={"job_id": "../etc", "competencia": "2026-03"},
        headers=auth_headers,
    )
    assert r.status_code == 422  # pydantic rejeita
    assert "job_id" in r.text


def test_sharepoint_append_rejeita_job_id_invalido(app, auth_headers):
    c = TestClient(app)
    r = c.post(
        "/admin/sharepoint/append",
        json={"job_id": "abc;rm -rf /", "competencia": "2026-03"},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_garantir_job_dir_rejeita_path_traversal():
    """A6 — bottom layer: garantir_job_dir levanta JobIdInvalido."""
    import sys, os as _os
    sys.path.insert(0, _os.path.join(_os.path.dirname(__file__), "..", "db"))
    from operacao_extracao import garantir_job_dir, JobIdInvalido
    import pytest as _pt
    with _pt.raises(JobIdInvalido):
        garantir_job_dir("../etc/passwd")
    with _pt.raises(JobIdInvalido):
        garantir_job_dir("abc; rm -rf /")
    with _pt.raises(JobIdInvalido):
        garantir_job_dir("a" * 65)


def test_garantir_job_dir_aceita_valido(tmp_path, monkeypatch):
    import sys, os as _os
    sys.path.insert(0, _os.path.join(_os.path.dirname(__file__), "..", "db"))
    import operacao_extracao
    monkeypatch.setattr(operacao_extracao, "JOBS_BASE", str(tmp_path))
    out = operacao_extracao.garantir_job_dir("abc-123_xyz")
    assert out == str(tmp_path / "job-abc-123_xyz")
    assert _os.path.isdir(out)


def test_upload_rejeita_arquivo_muito_grande(app, auth_headers, monkeypatch):
    """Forçar limite baixo pra validar sem alocar 25MB."""
    import bot.admin_routes as ar
    monkeypatch.setattr(ar, "_MAX_UPLOAD_BYTES", 1024)  # 1 KB pra teste

    c = TestClient(app)
    big = b"%PDF-1.4\n" + b"X" * 2000  # ~2KB, passa do limite
    r = c.post(
        "/admin/upload-pdfs",
        files={"glosa": ("g.pdf", big, "application/pdf")},
        headers=auth_headers,
    )
    body = r.json()
    assert "error" in body["salvos"]["glosa"]
    assert "1MB" in body["salvos"]["glosa"]["error"] or "excede" in body["salvos"]["glosa"]["error"].lower()


# ------------------------------------------------------------
# /admin/extrair
# ------------------------------------------------------------

def test_extrair_sem_token_401(app):
    c = TestClient(app)
    r = c.post("/admin/extrair", json={"job_id": "x", "competencia": "2026-03"})
    assert r.status_code in (401, 403)


def test_extrair_mocka_docker(app, auth_headers, tmp_path, monkeypatch):
    """Testa que extrair_todos chama subprocess docker run com args corretos."""
    # primeiro faz upload
    c = TestClient(app)
    upload = c.post(
        "/admin/upload-pdfs",
        files={
            "glosa": ("g.pdf", _fake_pdf_bytes(), "application/pdf"),
            "produtividade": ("p.pdf", _fake_pdf_bytes(), "application/pdf"),
        },
        headers=auth_headers,
    )
    job_id = upload.json()["job_id"]

    # mocka subprocess.run pra simular sucesso do extractor
    import operacao_extracao
    calls = []

    # Mapa pra criar XLSX com schema real esperado pelo resumo_por_medico
    SCHEMA_FAKE = {
        "glosa":               ("GlosaMédico",       "Médico",             "Desconto"),
        "produtividade":       ("Sheet1",            "Nome Médico",        "Valor Repasse"),
        "honorarios_consulta": ("db geral consulta", "nome_medico_header", "Vlr.Repasse"),
        "honorarios_cirurgia": ("db geral cirurgia", "nome_medico_header", "Vlr.Repasse"),
    }

    def fake_run(cmd, capture_output, text, timeout):
        calls.append(cmd)
        tipo_idx = cmd.index("--tipo") + 1
        tipo_arg = cmd[tipo_idx]
        comp_idx = cmd.index("--competencia") + 1
        comp_arg = cmd[comp_idx]
        v_idx = cmd.index("-v") + 1
        host_dir, _ = cmd[v_idx].split(":", 1)
        out_local_dir = os.path.join(host_dir, "output")
        os.makedirs(out_local_dir, exist_ok=True)
        out_local = os.path.join(out_local_dir, f"{tipo_arg}_{comp_arg}_v1.xlsx")
        # XLSX com schema real — sheet e colunas que resumo_por_medico espera
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        sheet_name, col_medico, col_valor = SCHEMA_FAKE[tipo_arg]
        ws.title = sheet_name
        ws.append([col_medico, col_valor])
        ws.append(["Dr. Alpha", 1000.50])
        ws.append(["Dr. Beta", 500.25])
        wb.save(out_local)
        return MagicMock(returncode=0, stdout="OK", stderr="")

    monkeypatch.setattr(operacao_extracao.subprocess, "run", fake_run)

    r = c.post(
        "/admin/extrair",
        json={"job_id": job_id, "competencia": "2026-03"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert "glosa" in body["tipos_com_sucesso"]
    assert "produtividade" in body["tipos_com_sucesso"]
    # honorarios nao foram enviados
    assert "honorarios_consulta" in body["tipos_com_falha"]
    assert body["total_linhas"] >= 2  # cada XLSX mock tem 2 rows alem de header

    # NOVO: resumo por medico
    glosa_resumo = body["resultados"]["glosa"]["resumo"]
    assert glosa_resumo["total_linhas"] == 2
    assert glosa_resumo["total_valor"] == 1500.75
    medicos = {m["medico"]: m for m in glosa_resumo["por_medico"]}
    assert medicos["Dr. Alpha"]["valor"] == 1000.50
    assert medicos["Dr. Beta"]["valor"] == 500.25

    # verifica que docker run foi invocado com args coerentes
    docker_calls = [c for c in calls if c[0] == "docker"]
    assert len(docker_calls) == 2
    for call in docker_calls:
        assert "--competencia" in call
        idx = call.index("--competencia") + 1
        assert call[idx] == "2026-03"


def test_extrair_glosa_xlsx_pula_docker(app, auth_headers, tmp_path, monkeypatch):
    """Glosa em XLSX deve pular Docker e copiar pra output dir."""
    import operacao_extracao
    from openpyxl import Workbook

    # cria job com glosa.xlsx (XLSX schema real)
    job_dir = operacao_extracao.garantir_job_dir("xlsxjob")
    wb = Workbook()
    ws = wb.active
    ws.title = "GlosaMédico"
    ws.append(["Médico", "Desconto"])
    ws.append(["Dr. X", 100.0])
    ws.append(["Dr. Y", 250.5])
    wb.save(os.path.join(job_dir, "glosa.xlsx"))

    # mocka subprocess pra falhar se for chamado (NAO deve ser chamado)
    docker_calls = []
    def fake_run(cmd, **kw):
        docker_calls.append(cmd)
        return MagicMock(returncode=99, stdout="", stderr="docker NAO deveria ter sido chamado")
    monkeypatch.setattr(operacao_extracao.subprocess, "run", fake_run)

    c = TestClient(app)
    r = c.post(
        "/admin/extrair",
        json={"job_id": "xlsxjob", "competencia": "2026-03"},
        headers=auth_headers,
    )
    body = r.json()
    glosa = body["resultados"]["glosa"]
    assert glosa["success"] is True
    assert glosa.get("fonte") == "xlsx_direto"
    # docker NAO chamado pra glosa
    assert not any("--tipo" in c and "glosa" in c for c in docker_calls)
    # resumo agregado
    assert glosa["resumo"]["total_valor"] == 350.5
    assert len(glosa["resumo"]["por_medico"]) == 2


def test_extrair_sem_pdfs_falha_gracioso(app, auth_headers, tmp_path, monkeypatch):
    """Se job nao tem pdfs, todos os tipos falham mas endpoint nao crasha."""
    import operacao_extracao
    # cria job vazio
    operacao_extracao.garantir_job_dir("vazio123")

    c = TestClient(app)
    r = c.post(
        "/admin/extrair",
        json={"job_id": "vazio123", "competencia": "2026-03"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["tipos_com_sucesso"]) == 0
    assert len(body["tipos_com_falha"]) == 4
    for tipo in ["glosa", "produtividade", "honorarios_consulta", "honorarios_cirurgia"]:
        assert body["resultados"][tipo]["stderr"] == "pdf nao enviado"


# ------------------------------------------------------------
# /admin/sharepoint/append
# ------------------------------------------------------------

def test_sharepoint_append_sem_xlsx_falha_gracioso(app, auth_headers, tmp_path):
    """Se job nao tem XLSX gerado, todos os tipos falham."""
    import operacao_extracao
    operacao_extracao.garantir_job_dir("noxlsx123")

    c = TestClient(app)
    r = c.post(
        "/admin/sharepoint/append",
        json={"job_id": "noxlsx123", "competencia": "2026-03"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["tipos_com_sucesso"]) == 0


def test_sharepoint_append_mocka_docker(app, auth_headers, tmp_path, monkeypatch):
    """Se XLSX existe, chama docker run append_sharepoint."""
    import operacao_extracao
    job_dir = operacao_extracao.garantir_job_dir("xlsx456")
    # cria 1 XLSX dummy
    from openpyxl import Workbook
    wb = Workbook()
    wb.save(os.path.join(job_dir, "glosa_2026-03.xlsx"))

    calls = []

    def fake_run(cmd, capture_output, text, timeout):
        calls.append(cmd)
        return MagicMock(returncode=0, stdout="appended 10 rows", stderr="")

    monkeypatch.setattr(operacao_extracao.subprocess, "run", fake_run)

    c = TestClient(app)
    r = c.post(
        "/admin/sharepoint/append",
        json={"job_id": "xlsx456", "competencia": "2026-03"},
        headers=auth_headers,
    )
    body = r.json()
    assert "glosa" in body["tipos_com_sucesso"]
    assert any("append_sharepoint.py" in arg for cmd in calls for arg in cmd)


# ------------------------------------------------------------
# /admin/db/atualizar
# ------------------------------------------------------------

def test_corrigir_nome_filtra_por_crm(app, auth_headers, tmp_path):
    """Corrige nome de produtividade filtrando por CRM."""
    import operacao_extracao
    from openpyxl import Workbook, load_workbook

    job_dir = operacao_extracao.garantir_job_dir("corrjob")
    out_dir = os.path.join(job_dir, "output")
    os.makedirs(out_dir, exist_ok=True)
    xlsx = os.path.join(out_dir, "produtividade_2026-03_v1.xlsx")
    wb = Workbook()
    ws = wb.active
    ws.append(["Nome Médico", "Valor Repasse", "Código Médico"])
    ws.append(["MARCELO KRAUSE", 100, 10588])  # errado
    ws.append(["MARCELO KRAUSE", 200, 10588])  # errado
    ws.append(["OUTRO MEDICO", 50, 99999])     # mantem
    wb.save(xlsx)

    c = TestClient(app)
    r = c.post(
        "/admin/extracao/corrigir-nome",
        json={
            "job_id": "corrjob",
            "competencia": "2026-03",
            "tipo": "produtividade",
            "crm": "10588",
            "nome_novo": "CAMILA KRAUSE",
        },
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["linhas_alteradas"] == 2

    # verifica arquivo
    wb2 = load_workbook(xlsx)
    ws2 = wb2.active
    nomes = [ws2.cell(row=i, column=1).value for i in range(2, 5)]
    assert nomes[0] == "CAMILA KRAUSE"
    assert nomes[1] == "CAMILA KRAUSE"
    assert nomes[2] == "OUTRO MEDICO"  # nao alterado


def test_db_atualizar_mocka_subprocess(app, auth_headers, monkeypatch):
    """Mocka subprocess.run de atualizar_db_completo."""
    import operacao_extracao

    def fake_run(cmd, capture_output, text, timeout):
        return MagicMock(returncode=0, stdout="✅ medicos.db atualizado", stderr="")

    monkeypatch.setattr(operacao_extracao.subprocess, "run", fake_run)

    c = TestClient(app)
    r = c.post("/admin/db/atualizar", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert "medicos.db" in body["stdout"]


def test_db_atualizar_falha_retornada(app, auth_headers, monkeypatch):
    """Quando subprocess retorna != 0, success=False."""
    import operacao_extracao

    def fake_run(cmd, capture_output, text, timeout):
        return MagicMock(returncode=1, stdout="", stderr="erro de conexao SharePoint")

    monkeypatch.setattr(operacao_extracao.subprocess, "run", fake_run)

    c = TestClient(app)
    r = c.post("/admin/db/atualizar", headers=auth_headers)
    body = r.json()
    assert body["success"] is False
    assert "SharePoint" in body["stderr"]
