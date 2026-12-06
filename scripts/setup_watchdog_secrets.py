"""Setup único do watchdog externo: envia os segredos do Telegram pro Vault.

Roda NA VM (lê o .env local dela) e chama a RPC infra_set_secret do Supabase
FluxBoard — o valor vai direto VM→Vault, sem passar por chat/git (regra da
casa em handling-secrets). Rodar 1x; repetir só se o token do bot mudar.

    ssh root@203.0.113.10 'cd /opt/fluxbot && ./venv/bin/python scripts/setup_watchdog_secrets.py'
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _alert_common  # noqa: F401,E402  (só pelo load_dotenv do .env)

SECRETS = [("telegram_bot_token", "TELEGRAM_BOT_TOKEN"),
           ("telegram_chat_id", "TELEGRAM_CHAT_ID")]


def main() -> int:
    url = os.environ["SUPABASE_URL"]
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    headers = {"apikey": key, "Authorization": f"Bearer {key}",
               "Content-Type": "application/json"}
    rc = 0
    for name, env in SECRETS:
        value = os.environ.get(env, "")
        if not value:
            print(f"{name}: AUSENTE no .env")
            rc = 1
            continue
        r = requests.post(f"{url}/rest/v1/rpc/infra_set_secret", headers=headers,
                          json={"p_name": name, "p_secret": value}, timeout=10)
        ok = r.status_code < 300
        print(f"{name}: gravado={ok} (http{r.status_code})")
        rc = rc or (0 if ok else 1)
    return rc


if __name__ == "__main__":
    sys.exit(main())
