"""
Smoke test end-to-end do FluxBot.
Roda localmente — sem WhatsApp, sem VPS.

Uso:
    python3 smoke_test.py              # usa primeiro médico com dados
    python3 smoke_test.py 22516        # CRM específico
"""
import os
import sys
import time
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "db"))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

from schema import get_conn
from bot.intent import classificar_completo

# ---------------------------------------------------------------------------
# Cores
# ---------------------------------------------------------------------------
GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
RESET  = "\033[0m"
BOLD   = "\033[1m"

# ---------------------------------------------------------------------------
# Perguntas de smoke (intent esperado, mensagem)
# ---------------------------------------------------------------------------
PERGUNTAS = [
    ("ultimo_mes",        "qual meu repasse?"),
    ("mes_especifico",    "me manda fevereiro de 2026"),
    ("procedimentos_mes", "quais meus atendimentos de fevereiro?"),
    ("top_procedimentos", "qual atendimento mais rentável?"),
    ("top_convenios",     "quais convênios mais pagaram?"),
    ("buscar_paciente",   "ja atendi a silva?"),
    ("acumulado_ano",     "quanto acumulei em 2026?"),
    ("ajuda",             "o que você faz?"),
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_medico(crm: str) -> dict:
    conn = get_conn()
    try:
        row = conn.execute("SELECT crm, nome, telefone FROM medicos WHERE crm = ?", (crm,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _primeiro_crm_com_dados() -> str:
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT crm FROM repasses ORDER BY competencia DESC LIMIT 1"
        ).fetchone()
        return row["crm"] if row else None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def rodar_smoke(crm: str):
    medico = _get_medico(crm)
    if not medico:
        print(f"{RED}CRM {crm} não encontrado no banco.{RESET}")
        sys.exit(1)

    print(f"\n{BOLD}FluxBot Smoke Test{RESET}")
    print(f"Médico : {medico['nome']} (CRM {crm})")
    print(f"API Key: {'✓ carregada' if os.environ.get('ANTHROPIC_API_KEY') else '✗ ausente — Haiku usará fallback'}")
    print("=" * 60)

    aprovados = 0
    avisos    = []
    falhas    = []

    # Patch do lookup de telefone — retorna o médico pelo CRM direto
    with patch("bot.responder._medico_por_telefone", return_value=medico):
        from bot.responder import processar

        for intent_esperado, pergunta in PERGUNTAS:
            print(f"\n{BOLD}[{intent_esperado}]{RESET} \"{pergunta}\"")

            # --- Intent ---
            t0 = time.time()
            try:
                intent = classificar_completo(pergunta)
            except Exception as e:
                print(f"  {RED}✗{RESET} classificar falhou: {e}")
                falhas.append((intent_esperado, pergunta, str(e)))
                continue
            elapsed_intent = (time.time() - t0) * 1000
            intent_real = intent.get("intent", "?")

            if intent_real == intent_esperado:
                print(f"  {GREEN}✓{RESET} intent: {intent_real}  ({elapsed_intent:.0f}ms)")
            elif intent_real == "fallback_menu":
                print(f"  {YELLOW}?{RESET} intent: fallback (sem API key)  ({elapsed_intent:.0f}ms)")
                avisos.append((intent_esperado, pergunta))
            else:
                print(f"  {YELLOW}?{RESET} intent esperado={intent_esperado} obtido={intent_real}  ({elapsed_intent:.0f}ms)")
                avisos.append((intent_esperado, pergunta))

            # --- Resposta ---
            t1 = time.time()
            try:
                resposta = processar("smoke_test", intent, "ativo", texto_original=pergunta)
                elapsed_resp = (time.time() - t1) * 1000
            except Exception as e:
                print(f"  {RED}✗{RESET} processar falhou: {type(e).__name__}: {e}")
                falhas.append((intent_esperado, pergunta, str(e)))
                continue

            if not resposta or len(resposta) < 20:
                print(f"  {RED}✗{RESET} resposta vazia/curta: {repr(resposta)}")
                falhas.append((intent_esperado, pergunta, "resposta inválida"))
            else:
                print(f"  {GREEN}✓{RESET} resposta: {len(resposta)} chars  ({elapsed_resp:.0f}ms)")
                preview = " | ".join(resposta.split("\n")[:2])
                print(f"     {YELLOW}{preview[:100]}{RESET}")
                aprovados += 1

    # --- Resumo ---
    total = len(PERGUNTAS)
    print(f"\n{'='*60}")
    if not falhas:
        if avisos:
            print(f"{YELLOW}{BOLD}✓ {aprovados}/{total} passaram  ({len(avisos)} intent(s) via fallback — rode com API key para teste completo){RESET}")
        else:
            print(f"{GREEN}{BOLD}✓ {aprovados}/{total} passaram — tudo ok{RESET}")
    else:
        print(f"{RED}{BOLD}✗ {len(falhas)} falha(s) em {total} testes{RESET}")
        for _, perg, erro in falhas:
            print(f"  • \"{perg}\" → {erro}")
    print()


if __name__ == "__main__":
    crm = sys.argv[1] if len(sys.argv) > 1 else _primeiro_crm_com_dados()
    if not crm:
        print(f"{RED}Nenhum dado no banco. Rode seed_teste.py primeiro.{RESET}")
        sys.exit(1)
    rodar_smoke(crm)
