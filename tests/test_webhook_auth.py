"""Testes de autenticação do /webhook: X-Webhook-Secret + IP allowlist + helpers de mascarar PII."""
import importlib
import os
import pytest
from unittest.mock import patch


def _reload_webhook(monkeypatch, **env):
    """Reimporta bot.webhook com env customizado pra reler WEBHOOK_SECRET/ALLOWED_IPS."""
    # vars exigidas pelo módulo
    monkeypatch.setenv("EVOLUTION_URL", os.environ.get("EVOLUTION_URL", "http://localhost:8080"))
    monkeypatch.setenv("EVOLUTION_INSTANCE", os.environ.get("EVOLUTION_INSTANCE", "test-instance"))
    monkeypatch.setenv("EVOLUTION_APIKEY", os.environ.get("EVOLUTION_APIKEY", "test-key"))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import bot.webhook as wh
    importlib.reload(wh)
    return wh


# ---------------------------------------------------------------------------
# _mask_tel / _mask_nome
# ---------------------------------------------------------------------------

def test_mask_tel_preserva_4_ultimos():
    from bot.webhook import _mask_tel
    assert _mask_tel("5581999998888") == "***8888"
    assert _mask_tel("8888") == "***8888"
    assert _mask_tel("123") == "***123"
    assert _mask_tel("") == "***"
    assert _mask_tel(None) == "***"


def test_mask_tel_remove_nao_digitos():
    from bot.webhook import _mask_tel
    assert _mask_tel("(81) 99999-8888") == "***8888"


def test_mask_nome_primeiro_e_inicial_ultimo():
    from bot.webhook import _mask_nome
    assert _mask_nome("Carlos Exemplo") == "Carlos E."
    assert _mask_nome("Maria Aparecida da Silva") == "Maria S."
    assert _mask_nome("Maria") == "Maria"
    assert _mask_nome("") == "?"
    assert _mask_nome(None) == "?"


# ---------------------------------------------------------------------------
# _ip_autorizado
# ---------------------------------------------------------------------------

def test_ip_autorizado_sem_allowlist_aceita_tudo(monkeypatch):
    wh = _reload_webhook(monkeypatch, ALLOWED_IPS="", WEBHOOK_SECRET="dummy")
    assert wh._ip_autorizado("1.2.3.4") is True
    assert wh._ip_autorizado("172.19.0.4") is True


def test_ip_autorizado_com_cidr(monkeypatch):
    wh = _reload_webhook(monkeypatch, ALLOWED_IPS="172.19.0.0/16,127.0.0.1", WEBHOOK_SECRET="dummy")
    assert wh._ip_autorizado("172.19.0.4") is True
    assert wh._ip_autorizado("172.19.99.99") is True
    assert wh._ip_autorizado("127.0.0.1") is True
    assert wh._ip_autorizado("10.0.0.1") is False
    assert wh._ip_autorizado("8.8.8.8") is False


def test_ip_autorizado_ip_invalido_e_rejeitado(monkeypatch):
    wh = _reload_webhook(monkeypatch, ALLOWED_IPS="127.0.0.1", WEBHOOK_SECRET="dummy")
    assert wh._ip_autorizado("nao-eh-ip") is False
    assert wh._ip_autorizado("") is False


# ---------------------------------------------------------------------------
# _secret_autorizado
# ---------------------------------------------------------------------------

class _FakeRequest:
    def __init__(self, headers):
        self.headers = {k.lower(): v for k, v in headers.items()}


def test_secret_autorizado_match(monkeypatch):
    wh = _reload_webhook(monkeypatch, WEBHOOK_SECRET="segredo-de-teste-123")
    req = _FakeRequest({"X-Webhook-Secret": "segredo-de-teste-123"})
    assert wh._secret_autorizado(req) is True


def test_secret_autorizado_mismatch(monkeypatch):
    wh = _reload_webhook(monkeypatch, WEBHOOK_SECRET="segredo-de-teste-123")
    req = _FakeRequest({"X-Webhook-Secret": "outro-valor"})
    assert wh._secret_autorizado(req) is False


def test_secret_autorizado_ausente(monkeypatch):
    wh = _reload_webhook(monkeypatch, WEBHOOK_SECRET="segredo-de-teste-123")
    req = _FakeRequest({})
    assert wh._secret_autorizado(req) is False


def test_secret_autorizado_fail_closed_sem_env(monkeypatch):
    """Sem WEBHOOK_SECRET configurado, nada passa — mesmo header vazio."""
    wh = _reload_webhook(monkeypatch, WEBHOOK_SECRET="")
    req = _FakeRequest({"X-Webhook-Secret": ""})
    assert wh._secret_autorizado(req) is False
    req2 = _FakeRequest({"X-Webhook-Secret": "qualquer-coisa"})
    assert wh._secret_autorizado(req2) is False
