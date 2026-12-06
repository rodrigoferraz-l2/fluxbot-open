"""Heartbeat da VM no Supabase do FluxBoard — roda via cron a cada 10 min.

Metade "dentro" do watchdog externo (migration infra_heartbeat_watchdog no
projeto rdvszlduibpxzmowkmlz): esta gravação prova que VM + cron + rede estão
vivos; um pg_cron no Supabase alerta no Telegram se o beat sumir por 45 min.
É o único monitor que sobrevive à VM inteira caindo — os outros moram nela.

Env (via _alert_common → .env do repo): SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _alert_common  # noqa: F401,E402  (só pelo load_dotenv do .env)

SOURCE = "hetzner-fluxbot"


def main() -> int:
    url = os.environ.get("SUPABASE_URL", "")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not key:
        print("[heartbeat] SUPABASE_URL/SERVICE_ROLE_KEY ausentes", file=sys.stderr)
        return 1
    r = requests.post(
        f"{url}/rest/v1/infra_heartbeat",
        headers={
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Prefer": "resolution=merge-duplicates",
            "Content-Type": "application/json",
        },
        json=[{"source": SOURCE, "beat_at": datetime.now(timezone.utc).isoformat(),
               "note": "cron 10min"}],
        timeout=10,
    )
    if r.status_code >= 300:
        print(f"[heartbeat] falhou: http{r.status_code} {r.text[:200]}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
