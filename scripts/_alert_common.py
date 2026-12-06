"""Helpers compartilhados dos monitores cron do FluxBot.

Usado por smoke_health.py e monitor_evolution.py — uma cópia só de:
- bootstrap do .env do repo
- state file JSON em /tmp (anti-spam de alerta)
- envio Telegram (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT / ".env")


def read_state(path: Path, default: dict) -> dict:
    if not path.exists():
        return dict(default)
    try:
        return json.loads(path.read_text())
    except Exception:
        return dict(default)


def write_state(path: Path, state: dict) -> None:
    path.write_text(json.dumps(state))


def send_telegram(text: str, tag: str = "monitor") -> bool:
    """Manda alerta no chat do Telegram. Lê token/chat do env em tempo de chamada.

    Sem token/chat configurados vira no-op logado no stderr (não explode o cron).
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        print(f"[{tag}] alerta sem envio (sem TG_TOKEN/TG_CHAT): {text}", file=sys.stderr)
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": text, "parse_mode": "Markdown"},
            timeout=10,
        )
        r.raise_for_status()
        return True
    except Exception as e:
        print(f"[{tag}] telegram falhou: {e}", file=sys.stderr)
        return False
