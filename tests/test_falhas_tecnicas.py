import json
from unittest.mock import Mock

import anthropic
import httpx
import pytest

from tests.test_procedimento_codigo import banco


@pytest.mark.parametrize("erro,motivo", [
    (anthropic.APITimeoutError(request=httpx.Request("POST", "https://example.test")), "timeout"),
    (anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.test")), "conexao"),
    (json.JSONDecodeError("invalid", "private", 0), "resposta_invalida"),
    (ValueError("PACIENTE SEGREDO"), "resposta_invalida"),
    (RuntimeError("PACIENTE SEGREDO"), "interno"),
])
def test_falha_nao_vira_incompreensao(monkeypatch, caplog, erro, motivo):
    from bot import intent
    monkeypatch.setattr(intent, "classificar_regex", lambda *a: None)
    monkeypatch.setattr(intent, "classificar", Mock(side_effect=erro))
    resposta = intent.classificar_completo("consulta privada")
    assert resposta["intent"] == "falha_tecnica"
    assert resposta["motivo_tecnico"] == motivo
    assert "PACIENTE SEGREDO" not in caplog.text
    assert "consulta privada" not in caplog.text


def test_resposta_tecnica_sem_segunda_chamada(banco, monkeypatch):
    from bot import responder
    modelo = Mock(side_effect=AssertionError("nao chamar modelo"))
    monkeypatch.setattr(responder, "_humanizar", modelo)
    monkeypatch.setattr(responder, "_repair_contextual", modelo)
    resposta = responder.processar("5581999990001", {"intent": "falha_tecnica"}, "ativo", "pergunta")
    assert "indisponibilidade" in resposta
    assert "Não entendi" not in resposta
    modelo.assert_not_called()


def test_webhook_preserva_contexto_e_contador(banco, monkeypatch):
    from bot import webhook as wh, estado
    tel = "5581999990001"
    monkeypatch.setattr(wh, "_verificar_ou_registrar_jid", lambda *a: False)
    monkeypatch.setattr(wh, "_enviar_digitando", lambda *a: None)
    monkeypatch.setattr(wh, "classificar_completo", lambda *a, **kw: {"intent": "falha_tecnica", "motivo_tecnico": "timeout"})
    monkeypatch.setattr(wh, "filtrar_cross_tenant", lambda resposta, crm: (resposta, []))
    monkeypatch.setattr(wh, "_crm_autenticado", lambda *a: "11111")
    enviados = []
    monkeypatch.setattr(wh, "enviar", lambda tel, texto, **kw: enviados.append((texto, kw)))
    estado.set_contexto(tel, "mes_especifico", {"mes": "2026-04"})
    estado.incrementar_falhas(tel)
    antes = estado.get_falhas(tel)
    wh._processar_webhook({"event": "messages.upsert", "data": {
        "key": {"remoteJid": tel + "@s.whatsapp.net", "fromMe": False, "id": "tech-error-1"},
        "message": {"conversation": "gostaria de analisar um detalhe diferente"},
    }})
    assert len(enviados) == 1
    assert enviados[0][1]["intencao"] == "falha_tecnica"
    assert "indisponibilidade" in enviados[0][0]
    assert estado.get_falhas(tel) == antes
    assert estado.get_contexto(tel)["params"]["mes"] == "2026-04"
