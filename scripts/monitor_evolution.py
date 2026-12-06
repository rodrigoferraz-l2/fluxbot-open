"""Monitor da Evolution API do FluxBot — roda via cron, alerta no Telegram.

Cobre dois pontos cegos que o /health do bot não pega:

1. connectionState com PERSISTÊNCIA: alerta "instância desconectada > X min"
   (o /health já sabe se state=="open", mas não guarda por quanto tempo ficou
   fora, então um blip de reconexão dispararia alerta. Aqui só alerta se ficar
   fora além do limiar, e não re-spamma).

2. Watch de log "Duplicated ignored": bug do cache Redis da Evolution 2.3.x
   (EvolutionAPI/evolution-api#2110) que descarta mensagem legítima em silêncio.
   Quando um médico diz "o bot não respondeu", suspeitar disso antes do código.

Reutiliza o mesmo mecanismo do smoke_health.py (helpers em _alert_common.py):
mesmo bot/chat Telegram, mesmo padrão de state-file em /tmp, mesma cadência de cron.
Política "um dono por modo de falha": evolution desconectada alerta SÓ aqui
(com threshold); o smoke_health é dono de bot-down/db/anthropic.

Env (lê do .env do repo via _alert_common):
- TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
- EVOLUTION_URL (default http://localhost:8080), EVOLUTION_INSTANCE, EVOLUTION_APIKEY
- EVOLUTION_DISCONNECT_MIN (default 10 — minutos fora antes de alertar)
- EVOLUTION_RE_ALERT_SECONDS (default 10800 — re-alerta a cada 3h se seguir fora)
- EVOLUTION_CONTAINER (default evolution_api — nome do container Docker)
- EVOLUTION_LOG_WINDOW_DEFAULT (default 6m — janela do primeiro `docker logs --since`)
- EVOLUTION_RESTART_COOLDOWN_MIN (default 30 — intervalo mínimo entre auto-restarts)

3. AUTO-RESTART (2026-07-30, pós-incidente de 2 dias em "connecting"): a Evolution
   não tem auto-heal nativo em nenhuma versão (issues #756/#1153/#1656 abertas) e
   um POST /instance/restart resolveu o incidente na hora. Quando a desconexão
   cruza o mesmo limiar do alerta, o monitor tenta o restart sozinho (com cooldown
   pra não fazer flapping) e reporta o resultado no Telegram. Na 2.3.7 o endpoint
   é POST; a doc atual diz PUT — tentamos POST e caímos pra PUT se der 404.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _alert_common import read_state, send_telegram, write_state  # noqa: E402

CONN_STATE_PATH = Path("/tmp/fluxbot-evolution-conn-state.json")
DUP_STATE_PATH = Path("/tmp/fluxbot-evolution-dup-state.json")

EVOLUTION_URL = os.environ.get("EVOLUTION_URL", "http://localhost:8080")
EVOLUTION_INSTANCE = os.environ.get("EVOLUTION_INSTANCE", "")
EVOLUTION_APIKEY = os.environ.get("EVOLUTION_APIKEY", "")
DISCONNECT_THRESHOLD_S = int(os.environ.get("EVOLUTION_DISCONNECT_MIN", "10")) * 60
RE_ALERT_SECONDS = int(os.environ.get("EVOLUTION_RE_ALERT_SECONDS", "10800"))
CONTAINER = os.environ.get("EVOLUTION_CONTAINER", "evolution_api")
LOG_WINDOW_DEFAULT = os.environ.get("EVOLUTION_LOG_WINDOW_DEFAULT", "6m")
RESTART_COOLDOWN_S = int(os.environ.get("EVOLUTION_RESTART_COOLDOWN_MIN", "30")) * 60

DUP_MARKER = "Duplicated ignored"


# ─── mascaramento de telefone (LGPD — não vazar número em alerta) ─────

_PHONE_RE = re.compile(r"\d{10,15}")


def mask_phone(text: str) -> str:
    """Mascara o miolo de sequências de 10-15 dígitos (telefone/JID).

    Mantém 4 primeiros e 2 últimos: 5581999990000 -> 5581*******00.
    """
    def _mask(m: str) -> str:
        d = m.group(0)
        if len(d) <= 6:
            return d[:2] + "*" * (len(d) - 2)
        return d[:4] + "*" * (len(d) - 6) + d[-2:]

    return _PHONE_RE.sub(_mask, text)


# ─── decisão: connectionState com persistência (pura, testável) ───────

def decide_connection(state: dict, is_open: bool, now: int,
                      threshold_s: int, re_alert_s: int) -> tuple[dict, str | None]:
    """Máquina de estado do alerta de desconexão.

    state = {"last_open": ts, "alerted": bool, "last_alert": ts}
      - last_open: último instante em que a instância foi vista "open"
      - alerted:   já mandamos alerta desta queda?
    Retorna (novo_state, mensagem_ou_None).
    """
    if is_open:
        if state.get("alerted"):
            downtime = now - state.get("last_open", now)
            msg = f"✅ *Evolution reconectada* após {_fmt_dur(downtime)}"
            return {"last_open": now, "alerted": False, "last_alert": 0}, msg
        return {"last_open": now, "alerted": False, "last_alert": 0}, None

    # desconectada (connecting/close/erro)
    last_open = state.get("last_open", now)
    down_for = now - last_open
    if down_for < threshold_s:
        # ainda dentro da tolerância — mantém last_open, não alerta
        return {"last_open": last_open, "alerted": False, "last_alert": 0}, None

    if not state.get("alerted"):
        msg = (f"🚨 *Evolution DESCONECTADA* há {_fmt_dur(down_for)}\n"
               f"instância `{EVOLUTION_INSTANCE}` — WhatsApp fora do ar, "
               f"médicos não recebem resposta.")
        return {"last_open": last_open, "alerted": True, "last_alert": now}, msg

    if now - state.get("last_alert", 0) >= re_alert_s:
        msg = f"🚨 *Evolution ainda desconectada* há {_fmt_dur(down_for)}"
        return {"last_open": last_open, "alerted": True, "last_alert": now}, msg

    # já alertou e ainda não passou a janela de re-alerta
    return {"last_open": last_open, "alerted": True, "last_alert": state.get("last_alert", 0)}, None


def decide_restart(state: dict, is_open: bool, now: int,
                   threshold_s: int, cooldown_s: int) -> bool:
    """Auto-restart quando a desconexão cruza o limiar, com cooldown.

    Mesmo limiar do alerta (blip curto não reinicia nada); `last_restart` no
    state impede flapping se o restart não resolver.
    """
    if is_open:
        return False
    down_for = now - state.get("last_open", now)
    if down_for < threshold_s:
        return False
    last_restart = state.get("last_restart", 0)
    if not last_restart:
        return True
    return now - last_restart >= cooldown_s


def _fmt_dur(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}min"
    h, m = divmod(seconds // 60, 60)
    return f"{h}h{m:02d}min"


# ─── decisão: watch de "Duplicated ignored" (pura, testável) ──────────

def parse_duplicated_lines(log_text: str) -> list[str]:
    """Extrai as linhas que contêm o marcador de descarte por duplicata."""
    return [ln for ln in log_text.splitlines() if DUP_MARKER in ln]


def build_duplicated_alert(lines: list[str]) -> str | None:
    """Monta o alerta de duplicatas descartadas. None se não houver linhas.

    Telefone/JID no exemplo é mascarado (LGPD).
    """
    if not lines:
        return None
    count = len(lines)
    sample = mask_phone(lines[-1].strip())[:240]
    return (f"⚠️ *Evolution descartou {count} msg como duplicata* "
            f"(bug cache Redis #2110)\n"
            f"Se um médico reclamar que o bot não respondeu, é provável que "
            f"seja isso — a mensagem legítima foi engolida.\n"
            f"amostra:\n`{sample}`")


# ─── coleta (com efeito colateral — mockada nos testes) ───────────────

def fetch_connection_state() -> tuple[bool, str]:
    """Consulta o connectionState da instância na Evolution local.

    Retorna (is_open, raw_state). Em erro, (False, "<motivo>").
    """
    try:
        r = requests.get(
            f"{EVOLUTION_URL}/instance/connectionState/{EVOLUTION_INSTANCE}",
            headers={"apikey": EVOLUTION_APIKEY},
            timeout=5,
        )
        if r.status_code != 200:
            return False, f"http{r.status_code}"
        raw = r.json().get("instance", {}).get("state", "?")
        return raw == "open", raw
    except Exception as e:
        return False, f"{type(e).__name__}"


def restart_instance() -> tuple[bool, str]:
    """Dispara o restart da instância na Evolution local.

    Na 2.3.7 o endpoint aceita POST (PUT devolve 404); a doc v2 atual documenta
    PUT — tenta POST e cai pra PUT se levar 404, pra sobreviver a upgrade.
    Retorna (ok, detalhe).
    """
    url = f"{EVOLUTION_URL}/instance/restart/{EVOLUTION_INSTANCE}"
    headers = {"apikey": EVOLUTION_APIKEY}
    try:
        r = requests.post(url, headers=headers, timeout=30)
        if r.status_code == 404:
            r = requests.put(url, headers=headers, timeout=30)
        return r.status_code < 300, f"http{r.status_code}"
    except Exception as e:
        return False, type(e).__name__


def fetch_evolution_logs(since: str) -> str:
    """Lê os logs recentes do container Evolution via `docker logs --since`.

    `since` pode ser epoch (segundos) ou relativo ('6m'). stderr+stdout juntos.
    """
    try:
        out = subprocess.run(
            ["docker", "logs", "--since", str(since), CONTAINER],
            capture_output=True, text=True, timeout=30,
        )
        return out.stdout + out.stderr
    except Exception as e:
        print(f"[monitor_evolution] docker logs falhou: {e}", file=sys.stderr)
        return ""


# ─── orquestração ─────────────────────────────────────────────────────

def check_connection(now: int) -> int:
    state = read_state(CONN_STATE_PATH, {"last_open": now, "alerted": False, "last_alert": 0})
    is_open, raw = fetch_connection_state()
    new_state, msg = decide_connection(state, is_open, now, DISCONNECT_THRESHOLD_S, RE_ALERT_SECONDS)
    # decide_connection não conhece last_restart — preservar através das gravações
    new_state["last_restart"] = state.get("last_restart", 0)
    if decide_restart(state, is_open, now, DISCONNECT_THRESHOLD_S, RESTART_COOLDOWN_S):
        ok, detail = restart_instance()
        new_state["last_restart"] = now
        resultado = "disparado" if ok else f"FALHOU ({detail})"
        extra = f"\n🔁 auto-restart {resultado} — próxima checagem em 5min"
        msg = (msg or f"🚨 *Evolution desconectada* (instância `{EVOLUTION_INSTANCE}`)") + extra
    write_state(CONN_STATE_PATH, new_state)
    if msg:
        send_telegram(msg, tag="monitor_evolution")
    return 0 if is_open else 1


def check_duplicated(now: int) -> int:
    state = read_state(DUP_STATE_PATH, {"last_run": 0})
    since = state["last_run"] if state.get("last_run") else LOG_WINDOW_DEFAULT
    log_text = fetch_evolution_logs(since)
    lines = parse_duplicated_lines(log_text)
    msg = build_duplicated_alert(lines)
    # janela não-sobreposta: próxima leitura começa neste 'now'
    write_state(DUP_STATE_PATH, {"last_run": now})
    if msg:
        send_telegram(msg, tag="monitor_evolution")
    return 0


def main() -> int:
    now = int(time.time())
    rc_conn = check_connection(now)
    check_duplicated(now)
    return rc_conn


if __name__ == "__main__":
    sys.exit(main())
