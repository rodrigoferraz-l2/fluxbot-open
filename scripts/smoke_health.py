"""Smoke health check do FluxBot. Roda via cron e alerta no Telegram em transições.

Estado é guardado em /tmp/fluxbot-smoke-state.json pra:
- Não spammar alertas (só envia em ok→fail e fail→ok)
- Re-alertar a cada N segundos se permanecer down

Política "um dono por modo de falha":
- Este script é dono de bot-down / db / anthropic — alertam NA HORA.
- Evolution desconectada é EXCLUSIVA do monitor_evolution.py (que aplica
  tolerância de X min antes de alertar). Falha isolada do sub-check evolution
  aqui só é logada, sem Telegram — evita alerta duplicado com textos diferentes.
- "Evolution down E bot down" alerta sim: o HTTP do /health falha → dono bot-down.

Variáveis de ambiente esperadas (lê do .env do repo via _alert_common):
- TELEGRAM_BOT_TOKEN
- TELEGRAM_CHAT_ID
- HEALTH_URL (default: http://localhost:8000/health)
- SMOKE_RE_ALERT_SECONDS (default: 3600 — re-alerta a cada hora se ainda down)
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _alert_common import read_state, send_telegram, write_state  # noqa: E402

STATE_PATH = Path("/tmp/fluxbot-smoke-state.json")
HEALTH_URL = os.environ.get("HEALTH_URL", "http://localhost:8000/health")
RE_ALERT_SECONDS = int(os.environ.get("SMOKE_RE_ALERT_SECONDS", "3600"))
LATENCY_THRESHOLD_MS = int(os.environ.get("SMOKE_LATENCY_MS", "3000"))


def evaluate_checks(checks: dict, latency_ms: int = LATENCY_THRESHOLD_MS) -> tuple[bool, str]:
    """Avalia os sub-checks do /health. Pura — testável sem rede.

    Evolution desconectada NÃO conta como problema aqui (dono: monitor_evolution.py,
    com threshold de minutos). Latência alta de qualquer check, incluindo evolution,
    ainda conta — "lento" não é "desconectado".
    """
    problems = []
    evolution_note = None
    for name, check in checks.items():
        if not check.get("ok"):
            err = check.get("error") or check.get("state") or "down"
            if name == "evolution":
                evolution_note = f"evolution={err}"
                continue
            problems.append(f"{name}={err}")
        elif check.get("ms", 0) > latency_ms:
            problems.append(f"{name}={check['ms']}ms (lento)")
    if problems:
        return False, "; ".join(problems)
    if evolution_note:
        print(f"[smoke] {evolution_note} — sem alerta aqui; dono: monitor_evolution.py",
              file=sys.stderr)
    return True, "ok"


def _check_health() -> tuple[bool, str]:
    try:
        r = requests.get(HEALTH_URL, timeout=10)
    except Exception as e:
        # bot fora do ar (connection refused/timeout) — dono deste script, alerta
        return False, f"HTTP fail: {type(e).__name__}: {str(e)[:120]}"

    try:
        data = r.json()
    except Exception:
        data = None

    if not isinstance(data, dict) or "checks" not in data:
        # sem body interpretável: erro HTTP puro = bot quebrado
        if r.status_code >= 400:
            return False, f"HTTP {r.status_code} sem body de checks"
        return True, "ok"

    # /health devolve 503 com o MESMO body quando degradado — avaliar os
    # sub-checks mesmo assim, pra aplicar a política de dono por modo de falha
    return evaluate_checks(data["checks"], LATENCY_THRESHOLD_MS)


def main() -> int:
    now = int(time.time())
    state = read_state(STATE_PATH, {"ok": True, "since": now, "last_alert": 0})
    ok, detail = _check_health()

    if state["ok"] and not ok:
        # transição ok → fail
        send_telegram(f"🚨 *FluxBot DOWN*\n`{detail}`\n_{HEALTH_URL}_", tag="smoke")
        write_state(STATE_PATH, {"ok": False, "since": now, "last_alert": now})
        return 1

    if not state["ok"] and ok:
        # transição fail → ok
        downtime = now - state["since"]
        send_telegram(f"✅ *FluxBot recuperado* após {downtime}s", tag="smoke")
        write_state(STATE_PATH, {"ok": True, "since": now, "last_alert": 0})
        return 0

    if not state["ok"] and not ok:
        # ainda down — re-alertar se passou da janela
        if now - state["last_alert"] >= RE_ALERT_SECONDS:
            downtime = now - state["since"]
            send_telegram(f"🚨 *FluxBot ainda DOWN* há {downtime}s\n`{detail}`", tag="smoke")
            state["last_alert"] = now
            write_state(STATE_PATH, state)
        return 1

    # ok → ok, silencioso
    if state.get("since", 0) == 0:
        state["since"] = now
        write_state(STATE_PATH, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
