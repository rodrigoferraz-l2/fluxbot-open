"""
Teste end-to-end do bot: classifica todas as perguntas e gera resposta
completa para as representativas de cada fase.
Uso: python3 tests/test_bot_completo.py
"""
import os, sys, time, textwrap
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from dotenv import load_dotenv
load_dotenv()

from bot.intent_regex import classificar_regex
from bot.intent import classificar_completo
from bot.responder import processar

TEL_TESTE = "5581999990001"   # T002 - BRUNO TESTE

TODAS = [
    # Fase 1
    "Oi", "Bom dia", "Boa tarde, tudo bem?", "Ajuda", "O que voce faz?", "Como funciona?",
    # Fase 2
    "Qual meu repasse?", "Me manda o extrato", "Quanto recebi?", "Quero ver meu resultado",
    "Qual foi meu repasse desse mes?", "Me diga o resultado da clínica",
    # Fase 3
    "Me manda fevereiro", "Quero ver janeiro de 2026", "Como foi marco?",
    "Me manda o repasse de abril de 2025", "Novembro de 2025", "Me manda dez/2025",
    "2026-02", "02/2026", "Me manda 2026-03", "Quero ver 01/2026",
    # Fase 4
    "Quais procedimentos fiz em fevereiro?", "Me lista os atendimentos de marco",
    "Quais cirurgias fiz em janeiro?", "Quantas consultas fiz em marco?",
    "Quais foram meus procedimentos em 2026-02?", "Quais atendimentos tive em novembro de 2025?",
    # Fase 5
    "Qual procedimento eu mais fiz?", "Qual mais realizei?", "Qual cirurgia eu mais executei?",
    "Quais procedimentos fiz mais vezes?", "Qual atendimento eu mais fiz em fevereiro?",
    # Fase 6
    "Quais meus procedimentos mais rentaveis?", "Top procedimentos", "Top 3 procedimentos",
    "Top 5 procedimentos do mes", "Quais os 10 mais rentaveis?", "Qual procedimento me pagou mais?",
    "Me manda os procedimentos que mais pagaram em fevereiro", "Procedimentos mais rentaveis do historico todo",
    # Fase 7
    "Quais convenios mais pagaram?", "Me mostra os convenios", "Top convenios",
    "Quais convenios pagaram mais em fevereiro?", "Convenios de janeiro de 2026",
    "Qual convenio menos utilizei?", "Qual o convenio que menos me pagou?", "Menor convenio do mes",
    # Fase 8
    "Compara janeiro com fevereiro", "Como foi marco comparado a fevereiro?",
    "Diferenca entre outubro e novembro de 2025", "Janeiro 2026 vs dezembro 2025",
    "Como fui em marco em relacao ao mes anterior?", "Compara esse mes com o anterior",
    # Fase 9
    "Qual foi meu melhor mes?", "Qual meu melhor repasse?", "Qual mes eu mais recebi?",
    "Quando foi meu melhor periodo?", "Em qual mes ganhei mais?",
    # Fase 10
    "Quanto recebi em 2026?", "Acumulado do ano", "Total de 2025", "Quanto acumulei esse ano?",
    "Qual meu total em 2026?", "Quanto ganhei em 2025?", "Qual foi meu resultado no ano?",
    "Quanto recebi no total em 2026?",
    # Fase 11
    "Quanto paguei de imposto em 2026?", "Total de imposto do ano", "Quanto de imposto em 2025?",
    "Quanto eu paguei de imposto esse ano?", "Imposto 2026",
    "Qual o total de desconto de imposto em 2025?", "Quanto foi o imposto no ano todo?",
    # Fase 12
    "Quantos procedimentos fiz em 2026?", "Total de procedimentos esse ano",
    "Quantos procedimentos realizei em 2025?", "Quantas cirurgias fiz em 2026?",
    # Fase 13
    "Em quais meses tive glosa?", "Quando fui glosado?",
    "Tive glosa em algum mes?", "Quais meses tiveram desconto por glosa?",
    # Fase 14
    "O paciente Joao Silva esta no relatorio?", "A Maria das Dores foi atendida em fevereiro?",
    "Quantas vezes veio a Ana Lima?", "Ja operei o Carlos Souza?",
    "Quais procedimentos fiz na paciente Maria Santos?",
    # Fase 15
    "Valeu, obrigado!", "Ok", "Perfeito", "Muito obrigado", "Tchau",
]

REPRESENTATIVAS = [
    ("F1 - Saudacao",             "Oi"),
    ("F1 - Ajuda",                "Ajuda"),
    ("F2 - Ultimo repasse",       "Qual meu repasse?"),
    ("F2 - clínica",                 "Me diga o resultado da clínica"),
    ("F3 - Mes por nome",         "Me manda fevereiro"),
    ("F3 - Data ISO",             "2026-02"),
    ("F4 - Procedimentos mes",    "Quais procedimentos fiz em fevereiro?"),
    ("F5 - Mais fiz",             "Qual procedimento eu mais fiz?"),
    ("F6 - Top rentaveis",        "Top procedimentos"),
    ("F6 - Top com limite",       "Top 3 procedimentos"),
    ("F6 - Historico total",      "Procedimentos mais rentaveis do historico todo"),
    ("F7 - Top convenios",        "Quais convenios mais pagaram?"),
    ("F7 - Convenio menos",       "Qual convenio menos utilizei?"),
    ("F8 - Comparar meses",       "Compara janeiro com fevereiro"),
    ("F8 - Mes anterior",         "Compara esse mes com o anterior"),
    ("F9 - Melhor mes",           "Qual foi meu melhor mes?"),
    ("F10 - Acumulado ano",       "Quanto recebi em 2026?"),
    ("F10 - Acumulado atual",     "Acumulado do ano"),
    ("F11 - Imposto ano",         "Quanto paguei de imposto em 2026?"),
    ("F12 - Total procs",         "Quantos procedimentos fiz em 2026?"),
    ("F13 - Glosa",               "Em quais meses tive glosa?"),
    ("F14 - Paciente",            "Quantas vezes veio a Ana Lima?"),
    ("F15 - Encerramento",        "Valeu, obrigado!"),
]

FALLBACK_MARKERS = ["nao entendi", "pode escolher", "como posso ajudar", "nao foi possivel"]

def is_fallback(resp):
    return any(m in resp.lower() for m in FALLBACK_MARKERS)

def avaliar(resp, pergunta):
    if is_fallback(resp):           return "FALLBACK"
    if not resp or len(resp) < 20:  return "VAZIO"
    return "OK"

SEP  = "-" * 80
SEP2 = "=" * 80

# ─────────────────────────────────────────────
# ETAPA 1 — Classificacao de todas as perguntas
# ─────────────────────────────────────────────
print(f"\n{SEP2}\nETAPA 1 — CLASSIFICACAO (todas as {len(TODAS)} perguntas)\n{SEP2}\n")

resultados_class = []

for i, msg in enumerate(TODAS, 1):
    r = classificar_regex(msg)
    via = "regex"
    if r is None:
        r = classificar_completo(msg)
        via = "haiku"
        time.sleep(0.2)

    intent   = r.get("intent", "?")
    rd       = r.get("resposta_direta")
    extras   = {k: v for k, v in r.items()
                if k not in ("intent","paciente","resposta_direta","ano","mes","limite","total_geral","ordenar_por","inverter")
                and v is not None}
    params   = []
    if r.get("mes"):        params.append(f"mes={r['mes']}")
    if r.get("ano"):        params.append(f"ano={r['ano']}")
    if r.get("limite"):     params.append(f"top={r['limite']}")
    if r.get("ordenar_por"):params.append(f"ord={r['ordenar_por']}")
    if r.get("inverter"):   params.append("inv=True")
    params_str = "  [" + ", ".join(params) + "]" if params else ""

    problema = intent in ("fallback_menu", "desconhecido") and not rd
    status   = " *** PROBLEMA ***" if problema else ""

    print(f"{i:3}. [{via:5}] {intent:28}{params_str}{status}")
    if rd:
        print(f"       resposta_direta: {rd[:60]}")

    resultados_class.append((i, msg, intent, via, problema))

total    = len(TODAS)
n_haiku  = sum(1 for r in resultados_class if r[3] == "haiku")
n_prob   = sum(1 for r in resultados_class if r[4])
print(f"\n{SEP}")
print(f"Total: {total}  |  Regex: {total-n_haiku}  |  Haiku: {n_haiku}  |  Problemas: {n_prob}")

problemas_class = [(r[0], TODAS[r[0]-1], r[2]) for r in resultados_class if r[4]]
if problemas_class:
    print("\nProblemas:")
    for n, msg, intent in problemas_class:
        print(f"  {n:3}. \"{msg}\"  ->  {intent}")

# ─────────────────────────────────────────────
# ETAPA 2 — Respostas completas (representativas)
# ─────────────────────────────────────────────
print(f"\n\n{SEP2}\nETAPA 2 — RESPOSTAS COMPLETAS ({len(REPRESENTATIVAS)} representativas)\n{SEP2}")

problemas_resp = []

for label, pergunta in REPRESENTATIVAS:
    print(f"\n{SEP}\n[{label}]  \"{pergunta}\"\n{SEP}")
    try:
        intent = classificar_completo(pergunta)
        resp   = processar(
            telefone=TEL_TESTE,
            intent=intent,
            estado="ativo",
            texto_original=pergunta,
        )
        status = avaliar(resp, pergunta)
        if status != "OK":
            problemas_resp.append((label, pergunta, status, resp[:120]))

        for linha in resp.split("\n"):
            print(textwrap.fill(linha, 78, subsequent_indent="    ") or "")
        print(f"\n  >> {status}")

    except Exception as e:
        print(f"  ERRO: {e}")
        problemas_resp.append((label, pergunta, "ERRO", str(e)))

    time.sleep(0.4)

# ─────────────────────────────────────────────
# RESUMO
# ─────────────────────────────────────────────
print(f"\n\n{SEP2}\nRESUMO\n{SEP2}")
print(f"\nClassificacao  {total} perguntas  |  {n_prob} com problema")
print(f"Respostas      {len(REPRESENTATIVAS)} testadas  |  {len(problemas_resp)} com problema\n")

if problemas_class:
    print("Classificacoes com problema:")
    for n, msg, intent in problemas_class:
        print(f"  {n}. \"{msg}\"  ->  {intent}")

if problemas_resp:
    print("\nRespostas com problema:")
    for label, msg, status, trecho in problemas_resp:
        print(f"  [{status}] {label}")
        print(f"    \"{msg}\"")
        print(f"    {trecho[:100]}")

if not problemas_class and not problemas_resp:
    print("Tudo OK!")

print()
