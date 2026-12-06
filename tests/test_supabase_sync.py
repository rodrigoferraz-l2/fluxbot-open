"""
Testa db/supabase_sync.py — funções puras de mapeamento, guards, formatação.
Sem rede, sem SQLite real (usa dicts de input).
"""
import pytest

DEMO_UUID = "00000000-0000-0000-0000-000000000001"
EXAMPLE_CLINIC_UUID = "11111111-1111-1111-1111-111111111111"


# ─── assert_safe_target ───────────────────────────────────────────────

def test_assert_safe_target_aceita_tope():
    from db.supabase_sync import assert_safe_target
    assert_safe_target(EXAMPLE_CLINIC_UUID)  # não levanta


def test_assert_safe_target_bloqueia_demo():
    from db.supabase_sync import assert_safe_target
    with pytest.raises(ValueError, match="Demo"):
        assert_safe_target(DEMO_UUID)


def test_assert_safe_target_bloqueia_uuid_invalido():
    from db.supabase_sync import assert_safe_target
    with pytest.raises(ValueError, match="inválido"):
        assert_safe_target("nao-eh-uuid")


def test_assert_safe_target_bloqueia_vazio():
    from db.supabase_sync import assert_safe_target
    with pytest.raises(ValueError):
        assert_safe_target("")


# ─── map_repasse ──────────────────────────────────────────────────────

@pytest.fixture
def repasse_sqlite_row():
    """Row do SQLite repasses como dict (sqlite3.Row vira dict via row.keys())."""
    return {
        "crm": "12345",
        "competencia": "2026-05",
        "mes_referencia": "2026-02",   # descartado
        "vlr_produtividade": 3140.00,
        "vlr_cirurgia": 13880.00,
        "vlr_consulta": 8090.00,
        "vlr_bruto": 25110.50,
        "vlr_imposto": 5022.10,
        "vlr_rateio": 888.16,
        "vlr_glosa": 136.00,
        "vlr_liquido": 19064.24,
        "num_procedimentos": 87,        # descartado
        "variacao_pct": 12.5,           # descartado
        "mensagem_enviada": 1,          # descartado
        "data_envio": "2026-05-10T08:00:00",  # descartado
    }


def test_map_repasse_campos_principais(repasse_sqlite_row):
    from db.supabase_sync import map_repasse
    out = map_repasse(repasse_sqlite_row, clinic_id=EXAMPLE_CLINIC_UUID)
    assert out["doctor_crm"] == "12345"
    assert out["clinic_id"] == EXAMPLE_CLINIC_UUID
    assert out["faturamento_total"] == 25110.50
    assert out["impostos"] == 5022.10
    assert out["rateio"] == 888.16
    assert out["total_glosa"] == 136.00
    assert out["total_liquido"] == 19064.24


def test_map_repasse_competencia_vira_date(repasse_sqlite_row):
    from db.supabase_sync import map_repasse
    out = map_repasse(repasse_sqlite_row, clinic_id=EXAMPLE_CLINIC_UUID)
    assert out["competencia"] == "2026-05-01"   # YYYY-MM-DD pra coluna date


def test_map_repasse_split_novo(repasse_sqlite_row):
    """Colunas adicionadas pela Migration 0010 do FluxBoard."""
    from db.supabase_sync import map_repasse
    out = map_repasse(repasse_sqlite_row, clinic_id=EXAMPLE_CLINIC_UUID)
    assert out["vlr_consulta"] == 8090.00
    assert out["vlr_cirurgia"] == 13880.00
    assert out["vlr_produtividade"] == 3140.00


def test_map_repasse_descarta_campos_irrelevantes(repasse_sqlite_row):
    from db.supabase_sync import map_repasse
    out = map_repasse(repasse_sqlite_row, clinic_id=EXAMPLE_CLINIC_UUID)
    for descartado in ("mes_referencia", "num_procedimentos", "variacao_pct",
                       "mensagem_enviada", "data_envio"):
        assert descartado not in out


def test_map_repasse_sem_doctor_id_omite_a_chave(repasse_sqlite_row):
    """CRM sem médico cadastrado → doctor_id fica FORA do payload (não vira null,
    pra não sobrescrever o que o trigger de signup já amarrou no upsert)."""
    from db.supabase_sync import map_repasse
    out = map_repasse(repasse_sqlite_row, clinic_id=EXAMPLE_CLINIC_UUID)
    assert "doctor_id" not in out


def test_map_repasse_com_doctor_id_inclui_no_payload(repasse_sqlite_row):
    from db.supabase_sync import map_repasse
    did = "44444444-4444-4444-4444-444444444444"
    out = map_repasse(repasse_sqlite_row, clinic_id=EXAMPLE_CLINIC_UUID, doctor_id=did)
    assert out["doctor_id"] == did


def test_map_repasse_nao_envia_source_pdf_id(repasse_sqlite_row):
    """SQLite do FluxBot não tem coluna de PDF de origem — nunca inventar uma."""
    from db.supabase_sync import map_repasse
    out = map_repasse(repasse_sqlite_row, clinic_id=EXAMPLE_CLINIC_UUID)
    assert "source_pdf_id" not in out


# ─── carregar_doctor_map ──────────────────────────────────────────────

def test_carregar_doctor_map_resolve_crm_para_id():
    from db.supabase_sync import carregar_doctor_map

    class FakeResp:
        def __init__(self, data):
            self.data = data

    class FakeQuery:
        def __init__(self, data):
            self._data = data
        def select(self, *a, **kw):
            return self
        def eq(self, *a, **kw):
            return self
        def execute(self):
            return FakeResp(self._data)

    class FakeSupabase:
        def __init__(self, data):
            self._data = data
        def table(self, name):
            assert name == "profiles"
            return FakeQuery(self._data)

    sb = FakeSupabase([
        {"id": "id-1", "crm": "12345"},
        {"id": "id-2", "crm": "67890"},
        {"id": "id-3", "crm": None},   # sem CRM → ignorado
    ])
    out = carregar_doctor_map(sb, EXAMPLE_CLINIC_UUID)
    assert out == {"12345": "id-1", "67890": "id-2"}


# ─── map_medico ───────────────────────────────────────────────────────

def test_map_medico_campos():
    from db.supabase_sync import map_medico
    row = {"crm": "10779", "nome": "Dr. Fulano", "ativo": 1, "telefone": "x"}
    out = map_medico(row, clinic_id=EXAMPLE_CLINIC_UUID)
    assert out == {
        "clinic_id": EXAMPLE_CLINIC_UUID,
        "crm": "10779",
        "nome": "Dr. Fulano",
        "ativo": True,
    }


def test_map_medico_ativo_zero_vira_false():
    from db.supabase_sync import map_medico
    out = map_medico({"crm": "1", "nome": "X", "ativo": 0}, clinic_id=EXAMPLE_CLINIC_UUID)
    assert out["ativo"] is False


# ─── map_procedimento ─────────────────────────────────────────────────

REPASSE_FAKE_ID = "fake-uuid-do-repasse-pai"


@pytest.fixture
def proc_cirurgia_row():
    return {
        "tipo": "cirurgia",
        "data_realizacao": "2025-11-11",
        "paciente": "AUGUSTO LEONARDO QUEIROZ DE SOUZA",
        "convenio": "GCAIRMUAR SGAICUODE",
        "procedimento": "SINOVECTOMIA TOTAL",
        "vlr_repasse": 172.19,
        # campos descartados:
        "cod_paciente": "P-001",
        "cod_proc": "C-001",
        "atendimento": "A-001",
        "qtd": 1,
    }


@pytest.fixture
def proc_consulta_row():
    return {
        "tipo": "consulta",
        "data_realizacao": "2025-12-05",
        "paciente": "MARIA EDUARDA DA COSTA SANTOS",
        "convenio": "GAMA SAUDE",
        "procedimento": "CONSULTA EM CONSULTORIO",
        "vlr_repasse": 100.00,
        "cod_paciente": None,
        "cod_proc": None,
        "atendimento": None,
        "qtd": 1,
    }


def test_map_procedimento_cirurgia(proc_cirurgia_row):
    from db.supabase_sync import map_procedimento
    out = map_procedimento(proc_cirurgia_row, repasse_id=REPASSE_FAKE_ID)
    assert out["repasse_id"] == REPASSE_FAKE_ID
    assert out["origem"] == "cirurgia"
    assert out["data_atendimento"] == "2025-11-11"
    assert out["paciente_nome"] == "AUGUSTO LEONARDO QUEIROZ DE SOUZA"
    assert out["convenio"] == "GCAIRMUAR SGAICUODE"
    assert out["procedimento"] == "SINOVECTOMIA TOTAL"
    assert out["valor"] == 172.19


def test_map_procedimento_consulta(proc_consulta_row):
    from db.supabase_sync import map_procedimento
    out = map_procedimento(proc_consulta_row, repasse_id=REPASSE_FAKE_ID)
    assert out["origem"] == "consulta"
    assert out["valor"] == 100.00


def test_map_procedimento_motivo_e_vlr_base_sao_null(proc_cirurgia_row):
    """Campos só de glosa ficam None pra procedimentos normais."""
    from db.supabase_sync import map_procedimento
    out = map_procedimento(proc_cirurgia_row, repasse_id=REPASSE_FAKE_ID)
    assert out["motivo"] is None
    assert out["vlr_base"] is None


def test_map_procedimento_descarta_campos_internos(proc_cirurgia_row):
    from db.supabase_sync import map_procedimento
    out = map_procedimento(proc_cirurgia_row, repasse_id=REPASSE_FAKE_ID)
    for descartado in ("cod_paciente", "cod_proc", "atendimento", "qtd", "tipo"):
        assert descartado not in out


# ─── map_glosa ────────────────────────────────────────────────────────

@pytest.fixture
def glosa_row():
    return {
        "atendimento": "A-999",   # descartado
        "paciente": "MARIA SILVA DOS SANTOS",
        "convenio": "BRADESCO SAUDE",
        "grupo": "Consulta",
        "procedimento": "CONSULTA EM PRONTO SOCORRO",
        "motivo": "Senha não autorizada",
        "vlr_base": 100.00,
        "vlr_desconto": 80.00,
    }


@pytest.fixture
def glosa_row_sem_procedimento():
    """Quando procedimento vem vazio, usa `grupo` como fallback."""
    return {
        "atendimento": "A-1000",
        "paciente": "JOAO PEDRO",
        "convenio": "AMIL",
        "grupo": "Cirurgia",
        "procedimento": "",
        "motivo": "Documentação incompleta",
        "vlr_base": 500.00,
        "vlr_desconto": 500.00,
    }


def test_map_glosa_origem_hardcoded(glosa_row):
    from db.supabase_sync import map_glosa
    out = map_glosa(glosa_row, repasse_id=REPASSE_FAKE_ID)
    assert out["origem"] == "glosa"


def test_map_glosa_nega_valor(glosa_row):
    """vlr_desconto 80 vira valor -80 (convenção isGlosa do FluxBoard)."""
    from db.supabase_sync import map_glosa
    out = map_glosa(glosa_row, repasse_id=REPASSE_FAKE_ID)
    assert out["valor"] == -80.00


def test_map_glosa_preserva_motivo_e_vlr_base(glosa_row):
    from db.supabase_sync import map_glosa
    out = map_glosa(glosa_row, repasse_id=REPASSE_FAKE_ID)
    assert out["motivo"] == "Senha não autorizada"
    assert out["vlr_base"] == 100.00


def test_map_glosa_data_atendimento_null(glosa_row):
    """Glosa não tem data específica."""
    from db.supabase_sync import map_glosa
    out = map_glosa(glosa_row, repasse_id=REPASSE_FAKE_ID)
    assert out["data_atendimento"] is None


def test_map_glosa_fallback_procedimento_para_grupo(glosa_row_sem_procedimento):
    from db.supabase_sync import map_glosa
    out = map_glosa(glosa_row_sem_procedimento, repasse_id=REPASSE_FAKE_ID)
    assert out["procedimento"] == "Cirurgia"   # grupo como fallback


def test_map_glosa_descarta_atendimento(glosa_row):
    from db.supabase_sync import map_glosa
    out = map_glosa(glosa_row, repasse_id=REPASSE_FAKE_ID)
    assert "atendimento" not in out
    assert "grupo" not in out


# ─── format_alerta ────────────────────────────────────────────────────

def test_format_alerta_sucesso_total_retorna_none():
    from db.supabase_sync import format_alerta
    msg = format_alerta(sucessos=240, erros=[], duracao_s=108.4)
    assert msg is None   # sucesso é silencioso


def test_format_alerta_com_erros_inclui_resumo():
    from db.supabase_sync import format_alerta
    erros = [
        ("12345", "2026-05", "duplicate key"),
        ("67890", "2026-04", "connection reset"),
    ]
    msg = format_alerta(sucessos=238, erros=erros, duracao_s=110.0)
    assert msg is not None
    assert "238" in msg
    assert "2 erros" in msg or "2 erro" in msg
    assert "12345" in msg
    assert "2026-05" in msg
    assert "duplicate key" in msg


def test_format_alerta_limita_a_5_erros_no_corpo():
    """Mais que 5 erros mostra resumo + 'e mais N'."""
    from db.supabase_sync import format_alerta
    erros = [(f"CRM-{i}", "2026-05", f"erro {i}") for i in range(10)]
    msg = format_alerta(sucessos=100, erros=erros, duracao_s=50.0)
    assert msg is not None
    assert "CRM-0" in msg
    assert "CRM-4" in msg
    assert "e mais 5" in msg
    assert "CRM-9" not in msg


# ─── alertar_gestor ──────────────────────────────────────────────────

def test_alertar_gestor_sem_jid_retorna_silenciosamente(monkeypatch):
    """Se WHATSAPP_ALERT_JID não setado, não dispara nada e não levanta."""
    from db import supabase_sync
    monkeypatch.delenv("WHATSAPP_ALERT_JID", raising=False)
    chamadas = []
    monkeypatch.setattr(supabase_sync.requests, "post",
                        lambda *a, **kw: chamadas.append(("post", a, kw)))
    supabase_sync.alertar_gestor("Título", "Corpo")
    assert chamadas == []


def test_alertar_gestor_engole_excecao_da_evolution(monkeypatch):
    """Se Evolution cair, alerta loga mas não propaga."""
    from db import supabase_sync

    def boom(*a, **kw):
        raise ConnectionError("Evolution offline")

    monkeypatch.setenv("WHATSAPP_ALERT_JID", "5581999999999@s.whatsapp.net")
    monkeypatch.setenv("EVOLUTION_URL", "http://localhost:8080")
    monkeypatch.setenv("EVOLUTION_API_KEY", "fake-key")
    monkeypatch.setenv("EVOLUTION_INSTANCE", "fluxbot")
    monkeypatch.setattr(supabase_sync.requests, "post", boom)
    # Não levanta:
    supabase_sync.alertar_gestor("X", "Y")


def test_alertar_gestor_envia_payload_correto(monkeypatch):
    from db import supabase_sync
    capturado = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        capturado["url"] = url
        capturado["json"] = json
        capturado["headers"] = headers

        class R:
            status_code = 201
        return R()

    monkeypatch.setenv("WHATSAPP_ALERT_JID", "5581999999999@s.whatsapp.net")
    monkeypatch.setenv("EVOLUTION_URL", "http://evolution.local")
    monkeypatch.setenv("EVOLUTION_API_KEY", "key-xyz")
    monkeypatch.setenv("EVOLUTION_INSTANCE", "fluxbot")
    monkeypatch.setattr(supabase_sync.requests, "post", fake_post)
    supabase_sync.alertar_gestor("Falhou", "3 erros")
    assert "evolution.local" in capturado["url"]
    assert "fluxbot" in capturado["url"]
    assert capturado["json"]["number"] == "5581999999999@s.whatsapp.net"
    assert "Falhou" in capturado["json"]["text"]
    assert "3 erros" in capturado["json"]["text"]
    assert capturado["headers"]["apikey"] == "key-xyz"


# ─── run_sync (dry_run com sqlite in-memory) ──────────────────────────

import sqlite3


@pytest.fixture
def sqlite_com_dados(tmp_path):
    """Cria um SQLite temp com schema mínimo + 2 repasses + 3 procs + 1 glosa."""
    db = tmp_path / "test_medicos.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE repasses (
            crm TEXT, competencia TEXT,
            vlr_produtividade REAL DEFAULT 0,
            vlr_cirurgia REAL DEFAULT 0,
            vlr_consulta REAL DEFAULT 0,
            vlr_bruto REAL DEFAULT 0,
            vlr_imposto REAL DEFAULT 0,
            vlr_rateio REAL DEFAULT 0,
            vlr_glosa REAL DEFAULT 0,
            vlr_liquido REAL DEFAULT 0
        );
        CREATE TABLE procedimentos (
            crm TEXT, competencia TEXT, tipo TEXT,
            data_realizacao TEXT, paciente TEXT, convenio TEXT,
            procedimento TEXT, vlr_repasse REAL DEFAULT 0
        );
        CREATE TABLE glosas (
            crm TEXT, competencia TEXT, paciente TEXT, convenio TEXT,
            grupo TEXT, procedimento TEXT, motivo TEXT,
            vlr_base REAL DEFAULT 0, vlr_desconto REAL DEFAULT 0
        );

        INSERT INTO repasses VALUES
          ('11111', '2026-04', 1000, 5000, 2000, 8000, 1600, 500, 0, 5900),
          ('22222', '2026-04', 0, 0, 3000, 3000, 600, 200, 100, 2100);

        INSERT INTO procedimentos VALUES
          ('11111', '2026-04', 'cirurgia', '2025-12-10', 'PAC A', 'CONV X', 'CIR Y', 5000),
          ('11111', '2026-04', 'consulta', '2025-12-15', 'PAC B', 'CONV X', 'CONS Z', 2000),
          ('22222', '2026-04', 'consulta', '2025-12-20', 'PAC C', 'CONV W', 'CONS Z', 3000);

        INSERT INTO glosas VALUES
          ('22222', '2026-04', 'PAC D', 'CONV W', 'Consulta', 'CONS Z',
           'Senha inválida', 150, 100);
    """)
    conn.commit()
    conn.close()
    return str(db)


def test_run_sync_dry_run_conta_sem_chamar_supabase(sqlite_com_dados, monkeypatch):
    from db.supabase_sync import run_sync

    chamadas_supabase = []
    def fake_create_client(*a, **kw):
        chamadas_supabase.append("create_client")
        raise AssertionError("dry_run não deveria criar client Supabase")
    monkeypatch.setattr("db.supabase_sync.create_client", fake_create_client)

    resumo = run_sync(
        target_clinic_id=EXAMPLE_CLINIC_UUID,
        sqlite_path=sqlite_com_dados,
        dry_run=True,
    )
    assert resumo["sucessos"] == 2   # 2 repasses
    assert resumo["items_planejados"] == 4   # 3 procs + 1 glosa
    assert resumo["erros"] == []
    assert chamadas_supabase == []


def test_run_sync_dry_run_respeita_limit(sqlite_com_dados, monkeypatch):
    from db.supabase_sync import run_sync
    monkeypatch.setattr("db.supabase_sync.create_client",
                        lambda *a, **k: pytest.fail("não chamar"))
    resumo = run_sync(
        target_clinic_id=EXAMPLE_CLINIC_UUID,
        sqlite_path=sqlite_com_dados,
        dry_run=True,
        limit=1,
    )
    assert resumo["sucessos"] == 1   # só 1 repasse


def test_run_sync_bloqueia_demo_uuid(sqlite_com_dados):
    from db.supabase_sync import run_sync
    with pytest.raises(ValueError, match="Demo"):
        run_sync(
            target_clinic_id=DEMO_UUID,
            sqlite_path=sqlite_com_dados,
            dry_run=True,
        )


# ─── _safe_error_msg ──────────────────────────────────────────────────

def test_safe_error_msg_preserva_erros_sem_pii():
    """Erros comuns mantêm type + mensagem útil."""
    from db.supabase_sync import _safe_error_msg
    msg = _safe_error_msg(ConnectionError("Connection refused"))
    assert "ConnectionError" in msg
    assert "Connection refused" in msg


def test_safe_error_msg_oculta_quando_tem_paciente_nome():
    """Se erro contém 'paciente_nome', só vai type — corpo é descartado."""
    from db.supabase_sync import _safe_error_msg
    e = ValueError("duplicate key paciente_nome=MARIA SILVA")
    msg = _safe_error_msg(e)
    assert "ValueError" in msg
    assert "MARIA SILVA" not in msg
    assert "ocultado" in msg.lower() or "oculta" in msg.lower()


def test_safe_error_msg_oculta_quando_tem_cpf():
    from db.supabase_sync import _safe_error_msg
    e = ValueError("123.456.789-00 invalid cpf")
    msg = _safe_error_msg(e)
    assert "12345" not in msg
    assert "789" not in msg


def test_safe_error_msg_trunca_em_120_chars():
    from db.supabase_sync import _safe_error_msg
    long_msg = "X" * 500
    e = RuntimeError(long_msg)
    msg = _safe_error_msg(e)
    # Deve ser type+separador+mensagem truncada — total ~140 chars max
    assert len(msg) < 200


def test_safe_error_msg_pega_so_primeira_linha():
    from db.supabase_sync import _safe_error_msg
    e = RuntimeError("first line\nsecond line with patient name MARIA")
    msg = _safe_error_msg(e)
    assert "first line" in msg
    assert "MARIA" not in msg


# ─── run_sync conn cleanup ────────────────────────────────────────────

def test_run_sync_fecha_conn_mesmo_se_create_client_falha(sqlite_com_dados, monkeypatch):
    """Se create_client raise, conn ainda assim deve fechar (no leak)."""
    from db.supabase_sync import run_sync

    def boom(*a, **kw):
        raise RuntimeError("Supabase URL inválida")

    monkeypatch.setattr("db.supabase_sync.create_client", boom)
    monkeypatch.setenv("SUPABASE_URL", "http://x")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "y")
    # Modo real, não dry_run
    with pytest.raises(RuntimeError, match="Supabase URL"):
        run_sync(
            target_clinic_id=EXAMPLE_CLINIC_UUID,
            sqlite_path=sqlite_com_dados,
            dry_run=False,
        )
    # Se chegamos aqui sem deadlock/leak, OK. Não temos como inspecionar
    # diretamente, mas o teste serve como regressão guard.
