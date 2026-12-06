"""Smoke health check do FluxBoard (app Vercel + Supabase). Roda via cron na VM.

Dois checks, dois propósitos:
- app: GET https://fluxboard.example.com → o que o médico/gestor vê está no ar?
- supabase: GET {SUPABASE_URL}/auth/v1/health com anon key → projeto de pé. Este
  request também CONTA COMO ATIVIDADE no free tier (pausa após 7 dias idle) — rodar
  a cada 10min é o keep-alive. Não remover "pra economizar": ele impede a pausa.
  (O /rest/v1/ raiz deste projeto exige secret key — hardening — por isso auth/health.)

Mesmo contrato do smoke_health.py: alerta Telegram só em transição ok→fail/fail→ok,
re-alerta a cada SMOKE_RE_ALERT_SECONDS (default 3600) se continuar down.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _alert_common import read_state, send_telegram, write_state  # noqa: E402

STATE_PATH = Path("/tmp/fluxboard-smoke-state.json")
APP_URL = os.environ.get("FLUXBOARD_URL", "https://fluxboard.example.com")
SUPA_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPA_ANON = os.environ.get("FLUXBOARD_SUPABASE_ANON_KEY", "")
RE_ALERT = int(os.environ.get("SMOKE_RE_ALERT_SECONDS", "3600"))


def _check_app() -> tuple[bool, str]:
    try:
        r = requests.get(APP_URL, timeout=15, allow_redirects=True)
        if r.status_code >= 500:
            return False, f"app HTTP {r.status_code}"
        return True, f"app {r.status_code}"
    except Exception as e:
        return False, f"app inacessível: {type(e).__name__}"


def _check_supabase() -> tuple[bool, str]:
    if not SUPA_URL or not SUPA_ANON:
        # sem config não alerta — loga e conta como ok pra não spammar
        print("[smoke-fb] SUPABASE_URL/FLUXBOARD_SUPABASE_ANON_KEY ausentes", file=sys.stderr)
        return True, "supabase: sem config (check pulado)"
    try:
        r = requests.get(
            f"{SUPA_URL}/auth/v1/health",
            headers={"apikey": SUPA_ANON},
            timeout=15,
        )
        if r.status_code == 200:
            return True, "supabase 200"
        return False, f"supabase HTTP {r.status_code}"
    except Exception as e:
        return False, f"supabase inacessível: {type(e).__name__}"


def main() -> None:
    ok_app, note_app = _check_app()
    ok_supa, note_supa = _check_supabase()
    ok = ok_app and ok_supa
    detail = f"{note_app} | {note_supa}"

    state = read_state(STATE_PATH, {"ok": True, "since": 0, "last_alert": 0})
    now = int(time.time())

    if ok and not state["ok"]:
        send_telegram(f"✅ *FluxBoard recuperado* após {now - state['since']}s", tag="smoke-fb")
        state = {"ok": True, "since": now, "last_alert": 0}
    elif not ok and state["ok"]:
        send_telegram(f"🚨 *FluxBoard DOWN*\n`{detail}`\n_{APP_URL}_", tag="smoke-fb")
        state = {"ok": False, "since": now, "last_alert": now}
    elif not ok and now - state.get("last_alert", 0) >= RE_ALERT:
        send_telegram(
            f"🚨 *FluxBoard ainda DOWN* ({(now - state['since']) // 60}min)\n`{detail}`",
            tag="smoke-fb",
        )
        state["last_alert"] = now

    write_state(STATE_PATH, state)
    print(f"[smoke-fb] ok={ok} {detail}")


if __name__ == "__main__":
    main()
