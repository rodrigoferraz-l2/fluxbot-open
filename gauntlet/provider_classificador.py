"""
Provider promptfoo que chama a cascata REAL de produção (bot.intent.classificar_completo):
regex -> Haiku -> fallback_menu. Nao duplica prompt: importa o modulo do bot.

Contrato promptfoo (custom Python provider):
  call_api(prompt, options, context) -> {"output": <dict>, "error": <str opcional>}
"""
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def _load_env():
    """Carrega ANTHROPIC_API_KEY de gauntlet/.env ou .env da raiz, se nao estiver no ambiente."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return
    for envf in (Path(__file__).parent / ".env", REPO / ".env"):
        if envf.exists():
            for line in envf.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, _, v = line.partition("=")
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

from bot.intent import classificar_completo  # noqa: E402


def call_api(prompt, options, context):
    vars_ = context.get("vars", {}) or {}
    mensagem = vars_.get("mensagem") or prompt
    historico = vars_.get("historico")
    if isinstance(historico, str) and historico.strip():
        historico = json.loads(historico)
    if not historico:
        historico = None

    try:
        resultado = classificar_completo(mensagem, historico=historico)
    except Exception as e:  # nunca deve acontecer (classificar_completo tem fallback)
        return {"output": "", "error": f"{type(e).__name__}: {e}"}

    # Sem API key, a camada Haiku degrada pra fallback_menu — sinaliza como erro de setup
    if resultado.get("intent") == "fallback_menu" and not os.environ.get("ANTHROPIC_API_KEY"):
        return {"output": resultado, "error": "ANTHROPIC_API_KEY ausente — camada Haiku indisponivel"}

    return {"output": resultado}
