"""Identidade Evolution antes/depois de @lid, somente dados sintéticos."""
from unittest.mock import Mock

import pytest

from bot import estado, responder, webhook as wh
from db import schema


TEL = "5581999990001"
OUTRO_TEL = "5581999990002"
LID = "900000000000001"
PN = TEL + "@s.whatsapp.net"


def payload(jid=LID + "@lid", **key):
    return {"event": "messages.upsert", "data": {
        "key": {"remoteJid": jid, "fromMe": False, **key},
        "pushName": "MEDICO SINTETICO", "message": {"conversation": "oi"},
    }}


@pytest.fixture(autouse=True)
def banco_isolado(tmp_path, monkeypatch):
    monkeypatch.setattr(schema, "DB_PATH", str(tmp_path / "sintetico.db"))
    monkeypatch.setattr(estado, "DB_PATH", schema.DB_PATH)
    monkeypatch.setattr(responder, "get_conn", schema.get_conn)
    schema.init_db()
    estado.init_estado_db()
    with schema.get_conn() as conn:
        conn.execute("INSERT INTO medicos (crm,nome,telefone,whatsapp_jid) VALUES (?,?,?,?)",
                     ("11111", "MEDICO SINTETICO", TEL, TEL))
    monkeypatch.setattr(wh, "enviar", Mock())
    monkeypatch.setattr(wh, "_enviar_digitando", Mock())
    monkeypatch.setattr(wh, "_enviar_para_lid", Mock(return_value=True))
    monkeypatch.setattr(wh, "ADMIN_NUMBER", "")
    monkeypatch.setattr(wh, "classificar_completo", Mock(return_value={"intent": "ajuda"}))
    monkeypatch.setattr(wh, "processar", Mock(return_value="Resposta sintética?"))
    # Nenhum teste deste arquivo consulta o serviço; resposta vazia também testa o fallback.
    resposta = Mock()
    resposta.json.return_value = []
    monkeypatch.setattr(wh.requests, "post", Mock(return_value=resposta))


def test_payload_antigo_com_numero_preserva_remetente():
    assert wh.extrair_mensagem(payload(PN)) == (PN, TEL, "oi", None, "MEDICO SINTETICO")


@pytest.mark.parametrize("campos", [
    {"remoteJidAlt": PN},
    {"senderPn": PN},
    {"senderPn": TEL},
    {"remoteJidAlt": PN, "senderPn": OUTRO_TEL + "@s.whatsapp.net"},
    {"remoteJidAlt": "invalido@lid", "senderPn": PN},
])
def test_campos_key_resolvem_numero_e_guardam_lid(campos):
    msg = payload(**campos)
    msg["data"]["remoteJidAlt"] = OUTRO_TEL + "@s.whatsapp.net"
    assert wh.extrair_mensagem(msg) == (TEL, TEL, "oi", None, "MEDICO SINTETICO")
    assert estado.get_telefone_por_lid(LID) == TEL


@pytest.mark.parametrize("campos", [
    {"remoteJidAlt": PN, "senderPn": OUTRO_TEL + "@s.whatsapp.net"},
    {"senderPn": PN},
])
def test_campos_key_precedem_remotejid_de_numero(campos):
    assert wh.extrair_mensagem(payload(OUTRO_TEL + "@s.whatsapp.net", **campos))[1] == TEL


@pytest.mark.parametrize("campo", ["remoteJidAlt", "participant"])
def test_payload_lid_legado_resolve_e_guarda_mapeamento(campo):
    msg = payload()
    msg["data"][campo] = PN
    assert wh.extrair_mensagem(msg)[:2] == (TEL, TEL)
    assert estado.get_telefone_por_lid(LID) == TEL


@pytest.mark.parametrize("campos", [
    {}, {"remoteJidAlt": "outro@lid"}, {"senderPn": "123@g.us"},
    {"remoteJidAlt": "abc@s.whatsapp.net", "senderPn": None},
])
def test_lid_sem_numero_nao_fabrica_telefone(campos):
    resultado = wh.extrair_mensagem(payload(**campos))
    assert resultado is not None
    assert resultado[:2] == (LID + "@lid", None)
    assert estado.get_telefone_por_lid(LID) is None


def test_participant_lid_nao_e_numero():
    msg = payload()
    msg["data"]["participant"] = OUTRO_TEL + "@lid"
    assert wh.extrair_mensagem(msg)[:2] == (LID + "@lid", None)


@pytest.mark.parametrize("jid", [TEL, TEL + "@c.us", TEL + "@broadcast"])
def test_remotejid_so_e_numero_com_sufixo_whatsapp(jid):
    assert wh.extrair_mensagem(payload(jid)) is None


def test_numero_depois_lid_reutiliza_contato_estado_e_historico():
    assert wh._processar_webhook(payload(PN, id="sintetico-pn")) == {"status": "ok"}
    for msg_id in ("sintetico-lid-1", "sintetico-lid-2"):
        assert wh._processar_webhook(payload(remoteJidAlt=PN, id=msg_id)) == {"status": "ok"}
    # Uma mensagem posterior só com LID reaproveita o mapeamento persistido.
    assert wh._processar_webhook(payload(id="sintetico-cache")) == {"status": "ok"}
    assert [c.args[0] for c in wh.processar.call_args_list] == [TEL] * 4
    with schema.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM medicos").fetchone()[0] == 1
        assert [r[0] for r in conn.execute("SELECT telefone FROM conversas")] == [TEL]
        assert {r[0] for r in conn.execute("SELECT telefone FROM historico_turnos")} == {TEL}
        assert conn.execute("SELECT COUNT(*) FROM historico_turnos").fetchone()[0] == 8
        assert [tuple(r) for r in conn.execute("SELECT lid,telefone FROM lid_cache")] == [(LID, TEL)]
    wh.requests.post.assert_not_called()


@pytest.mark.parametrize("coincide_com", ["telefone", "whatsapp_jid"])
def test_lid_igual_ao_cadastro_nao_autoriza(coincide_com, monkeypatch):
    lid = TEL if coincide_com == "telefone" else LID
    if coincide_com == "whatsapp_jid":
        with schema.get_conn() as conn:
            conn.execute("UPDATE medicos SET whatsapp_jid=?", (lid,))
    monkeypatch.setattr(wh, "_resolver_lid_por_nome", Mock(return_value=None))
    assert wh._processar_webhook(payload(lid + "@lid")) == {"status": "ok"}
    wh.processar.assert_not_called()
    assert estado.get_verificacao_pendente(lid)["etapa"] == "crm"
    assert estado.get_telefone_por_lid(lid) is None
    with schema.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM conversas").fetchone()[0] == 0


def test_numero_resolvido_ainda_exige_verificacao_de_cadastro_novo():
    with schema.get_conn() as conn:
        conn.execute("UPDATE medicos SET whatsapp_jid=NULL")
    assert wh._processar_webhook(payload(remoteJidAlt=PN)) == {"status": "ok"}
    wh.processar.assert_not_called()
    assert estado.get_verificacao_pendente(TEL)["etapa"] == "crm"
    assert estado.get_telefone_por_lid(LID) == TEL


@pytest.mark.parametrize("jid,campos", [
    ("900000000000002@g.us", {"remoteJidAlt": PN, "senderPn": PN}),
    (LID + "@lid", {"fromMe": True, "remoteJidAlt": PN}),
    (PN, {"fromMe": True}),
])
def test_grupo_e_fromme_permanecem_ignorados(jid, campos):
    assert wh._processar_webhook(payload(jid, **campos)) == {"status": "ignored"}
    wh.processar.assert_not_called()
    wh.enviar.assert_not_called()
    assert estado.get_telefone_por_lid(LID) is None


def test_cache_nao_aceita_o_proprio_lid_como_telefone():
    estado.salvar_lid(LID, LID)
    assert wh.extrair_mensagem(payload())[:2] == (LID + "@lid", None)


def test_resolver_nao_cruza_registros_apenas_por_nome():
    wh.requests.post.return_value.json.return_value = [
        {"id": LID + "@lid", "remoteJid": LID + "@lid", "pushName": "IGUAL"},
        {"id": PN, "remoteJid": PN, "pushName": "IGUAL"},
    ]
    assert wh.resolver_lid(LID) is None
    assert estado.get_telefone_por_lid(LID) is None


def test_resolver_nao_aceita_substring_de_outro_identificador():
    wh.requests.post.return_value.json.return_value = [{"id": "prefixo-" + LID, "remoteJid": PN}]
    assert wh.resolver_lid(LID) is None
    assert estado.get_telefone_por_lid(LID) is None
