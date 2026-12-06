"""
Testa lógica de mapeamento LID→telefone no webhook.
"""
import pytest
from unittest.mock import patch, MagicMock
from bot.webhook import (
    extrair_mensagem,
    _processar_contacts_upsert,
    _processar_lid_mapping,
    resolver_lid,
)


@pytest.fixture(autouse=True)
def cache_isolado(tmp_path, monkeypatch):
    monkeypatch.setattr("bot.estado.DB_PATH", str(tmp_path / "lid-sintetico.db"))


# ---------------------------------------------------------------------------
# extrair_mensagem — remoteJidAlt resolve LID na hora
# ---------------------------------------------------------------------------

def _payload_lid(jid_alt="", participant=""):
    return {
        "event": "messages.upsert",
        "apikey": "qualquer",
        "data": {
            "key": {"remoteJid": "2611507904001@lid", "fromMe": False},
            "remoteJidAlt": jid_alt,
            "participant": participant,
            "pushName": "Neto",
            "message": {"conversation": "oi"},
        },
    }


def test_extrair_lid_com_remoteJidAlt_resolve_telefone():
    payload = _payload_lid(jid_alt="5581999990001@s.whatsapp.net")
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        resultado = extrair_mensagem(payload)
    assert resultado is not None
    jid_resposta, telefone_db, texto, _, push_name = resultado
    assert jid_resposta == "5581999990001"
    assert telefone_db == "5581999990001"
    assert texto == "oi"
    mock_salvar.assert_called_once_with("2611507904001", "5581999990001")


def test_extrair_lid_sem_remoteJidAlt_usa_participant():
    payload = _payload_lid(participant="5581999990001@s.whatsapp.net")
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        resultado = extrair_mensagem(payload)
    assert resultado is not None
    jid_resposta, telefone_db, texto, _, _ = resultado
    assert jid_resposta == "5581999990001"
    assert telefone_db == "5581999990001"
    mock_salvar.assert_called_once_with("2611507904001", "5581999990001")


def test_extrair_lid_sem_dados_nao_inventa_telefone():
    payload = _payload_lid()
    resultado = extrair_mensagem(payload)
    assert resultado is not None
    jid_resposta, telefone_db, _, _, _ = resultado
    assert jid_resposta == "2611507904001@lid"
    assert telefone_db is None


def test_extrair_lid_remoteJidAlt_invalido_nao_usa():
    payload = _payload_lid(jid_alt="abc@lid")
    resultado = extrair_mensagem(payload)
    assert resultado is not None
    jid_resposta, _, _, _, _ = resultado
    assert jid_resposta == "2611507904001@lid"


# ---------------------------------------------------------------------------
# _processar_contacts_upsert
# ---------------------------------------------------------------------------

def test_contacts_upsert_salva_mapeamento_valido():
    contacts = [{"lid": "2611507904001@lid", "remoteJid": "5581999990001@s.whatsapp.net"}]
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_contacts_upsert(contacts)
    mock_salvar.assert_called_once_with("2611507904001", "5581999990001")


def test_contacts_upsert_ignora_contato_sem_lid():
    contacts = [{"remoteJid": "5581999990001@s.whatsapp.net"}]
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_contacts_upsert(contacts)
    mock_salvar.assert_not_called()


def test_contacts_upsert_ignora_quando_phone_tambem_e_lid():
    contacts = [{"lid": "2611507904001@lid", "remoteJid": "9999@lid"}]
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_contacts_upsert(contacts)
    mock_salvar.assert_not_called()


def test_contacts_upsert_aceita_objeto_unico():
    contact = {"lid": "2611507904001@lid", "remoteJid": "5581999990001@s.whatsapp.net"}
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_contacts_upsert(contact)
    mock_salvar.assert_called_once()


def test_contacts_upsert_multiplos():
    contacts = [
        {"lid": "1111@lid", "remoteJid": "5581111111111@s.whatsapp.net"},
        {"lid": "2222@lid", "remoteJid": "5582222222222@s.whatsapp.net"},
        {"remoteJid": "5583333333333@s.whatsapp.net"},  # sem lid, ignorar
    ]
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_contacts_upsert(contacts)
    assert mock_salvar.call_count == 2


# ---------------------------------------------------------------------------
# _processar_lid_mapping
# ---------------------------------------------------------------------------

def test_lid_mapping_salva_mapeamento_valido():
    mappings = [{"lid": "2611507904001@lid", "pn": "5581999990001@s.whatsapp.net"}]
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_lid_mapping(mappings)
    mock_salvar.assert_called_once_with("2611507904001", "5581999990001")


def test_lid_mapping_ignora_entrada_incompleta():
    mappings = [{"lid": "2611507904001@lid"}]
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_lid_mapping(mappings)
    mock_salvar.assert_not_called()


def test_lid_mapping_aceita_objeto_unico():
    mapping = {"lid": "2611507904001@lid", "pn": "5581999990001@s.whatsapp.net"}
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_lid_mapping(mapping)
    mock_salvar.assert_called_once()


def test_lid_mapping_sem_sufixo_whatsapp():
    mappings = [{"lid": "2611507904001", "pn": "5581999990001"}]
    with patch("bot.webhook.salvar_lid") as mock_salvar:
        _processar_lid_mapping(mappings)
    mock_salvar.assert_called_once_with("2611507904001", "5581999990001")


# ---------------------------------------------------------------------------
# resolver_lid — vínculo explícito; pushName não autoriza
# ---------------------------------------------------------------------------

def _mock_find_contacts_response(contatos):
    resp = MagicMock()
    resp.json.return_value = contatos
    resp.raise_for_status.return_value = None
    return resp


def test_resolver_lid_passagem1_resolve_direto(monkeypatch):
    """Registro LID tem JID de telefone — resolve direto na passagem 1."""
    contatos = [
        {"id": "185581275400001", "remoteJid": "5581999990004@s.whatsapp.net", "pushName": "Dr. Carlos"},
    ]
    monkeypatch.setattr("bot.webhook.get_telefone_por_lid", lambda lid: None)
    with patch("bot.webhook.requests.post", return_value=_mock_find_contacts_response(contatos)):
        with patch("bot.webhook.salvar_lid") as mock_salvar:
            result = resolver_lid("185581275400001")
    assert result == "5581999990004"
    mock_salvar.assert_called_once_with("185581275400001", "5581999990004")


def test_resolver_lid_registros_separados_com_mesmo_nome_nao_autorizam(monkeypatch):
    """Nome igual em registros separados não prova o vínculo LID→telefone."""
    contatos = [
        # Registro LID (remoteJid é @lid, não tem telefone)
        {"id": "185581275400001@lid", "remoteJid": "185581275400001@lid", "pushName": "Dr Carlos Exemplo"},
        # Registro telefone com mesmo pushName
        {"id": "5581999990004@s.whatsapp.net", "remoteJid": "5581999990004@s.whatsapp.net", "pushName": "Dr Carlos Exemplo"},
    ]
    monkeypatch.setattr("bot.webhook.get_telefone_por_lid", lambda lid: None)
    with patch("bot.webhook.requests.post", return_value=_mock_find_contacts_response(contatos)):
        with patch("bot.webhook.salvar_lid") as mock_salvar:
            result = resolver_lid("185581275400001")
    assert result is None
    mock_salvar.assert_not_called()


def test_resolver_lid_sem_match_retorna_none(monkeypatch):
    """Sem match em nenhuma passagem — retorna None."""
    contatos = [
        {"id": "999@s.whatsapp.net", "remoteJid": "999@s.whatsapp.net", "pushName": "Outro"},
    ]
    monkeypatch.setattr("bot.webhook.get_telefone_por_lid", lambda lid: None)
    with patch("bot.webhook.requests.post", return_value=_mock_find_contacts_response(contatos)):
        result = resolver_lid("185581275400001")
    assert result is None


def test_resolver_lid_usa_cache(monkeypatch):
    """Cache hit — não faz requisição ao Evolution."""
    monkeypatch.setattr("bot.webhook.get_telefone_por_lid", lambda lid: "5581999990004")
    with patch("bot.webhook.requests.post") as mock_post:
        result = resolver_lid("185581275400001")
    assert result == "5581999990004"
    mock_post.assert_not_called()


def test_resolver_lid_pushname_sem_match_de_telefone(monkeypatch):
    """LID encontrado mas pushName não tem correspondência em @s.whatsapp.net — retorna None."""
    contatos = [
        {"id": "185581275400001@lid", "remoteJid": "185581275400001@lid", "pushName": "Dr Carlos Exemplo"},
        # Mesmo pushName mas também é LID
        {"id": "999@lid", "remoteJid": "999@lid", "pushName": "Dr Carlos Exemplo"},
    ]
    monkeypatch.setattr("bot.webhook.get_telefone_por_lid", lambda lid: None)
    with patch("bot.webhook.requests.post", return_value=_mock_find_contacts_response(contatos)):
        result = resolver_lid("185581275400001")
    assert result is None
