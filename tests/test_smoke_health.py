"""Testa scripts/smoke_health.py — política "um dono por modo de falha".

Evolution desconectada é dona do monitor_evolution.py (threshold de minutos);
o smoke só alerta bot-down/db/anthropic. Sem rede: requests mockado.
"""
import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "smoke_health",
    Path(__file__).resolve().parent.parent / "scripts" / "smoke_health.py",
)
smoke = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(smoke)


def _check(ok=True, ms=10, **extra):
    return {"ok": ok, "ms": ms, **extra}


# ─── evaluate_checks: política de dono ────────────────────────────────

def test_tudo_ok():
    checks = {"db": _check(), "evolution": _check(state="open"), "anthropic": _check()}
    ok, detail = smoke.evaluate_checks(checks, 3000)
    assert ok is True and detail == "ok"


def test_evolution_down_isolada_nao_alerta():
    # dono é o monitor_evolution — smoke fica quieto
    checks = {"db": _check(), "evolution": _check(ok=False, state="connecting"), "anthropic": _check()}
    ok, detail = smoke.evaluate_checks(checks, 3000)
    assert ok is True


def test_db_down_alerta():
    checks = {"db": _check(ok=False, error="locked"), "evolution": _check(state="open")}
    ok, detail = smoke.evaluate_checks(checks, 3000)
    assert ok is False and "db=locked" in detail


def test_anthropic_down_alerta():
    checks = {"anthropic": _check(ok=False, error="timeout"), "evolution": _check(state="open")}
    ok, detail = smoke.evaluate_checks(checks, 3000)
    assert ok is False and "anthropic=timeout" in detail


def test_db_e_evolution_down_alerta_so_pelo_db():
    checks = {"db": _check(ok=False, error="locked"), "evolution": _check(ok=False, state="close")}
    ok, detail = smoke.evaluate_checks(checks, 3000)
    assert ok is False
    assert "db=locked" in detail
    assert "evolution" not in detail  # evolution não entra no texto do smoke


def test_latencia_alta_ainda_alerta_mesmo_evolution():
    # "lento" não é "desconectado" — latência segue sendo do smoke
    checks = {"evolution": _check(ok=True, ms=9000, state="open")}
    ok, detail = smoke.evaluate_checks(checks, 3000)
    assert ok is False and "lento" in detail


# ─── _check_health: bot-down é dono do smoke ──────────────────────────

class _FakeResp:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def test_check_health_bot_down_alerta(monkeypatch):
    def _boom(*a, **k):
        raise ConnectionError("refused")
    monkeypatch.setattr(smoke.requests, "get", _boom)
    ok, detail = smoke._check_health()
    assert ok is False and "HTTP fail" in detail


def test_check_health_503_so_por_evolution_nao_alerta(monkeypatch):
    # /health devolve 503 com body — mas o único problema é evolution → quieto
    body = {"status": "degraded", "checks": {
        "db": _check(), "evolution": _check(ok=False, state="connecting"), "anthropic": _check(),
    }}
    monkeypatch.setattr(smoke.requests, "get", lambda *a, **k: _FakeResp(503, body))
    ok, detail = smoke._check_health()
    assert ok is True


def test_check_health_503_por_db_alerta(monkeypatch):
    body = {"status": "degraded", "checks": {
        "db": _check(ok=False, error="locked"), "evolution": _check(state="open"),
    }}
    monkeypatch.setattr(smoke.requests, "get", lambda *a, **k: _FakeResp(503, body))
    ok, detail = smoke._check_health()
    assert ok is False and "db=locked" in detail


def test_check_health_erro_http_sem_body_alerta(monkeypatch):
    monkeypatch.setattr(smoke.requests, "get", lambda *a, **k: _FakeResp(500, None))
    ok, detail = smoke._check_health()
    assert ok is False and "HTTP 500" in detail
