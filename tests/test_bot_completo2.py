"""
Segunda bateria de testes — 100 perguntas novas:
variações coloquiais, abreviações, casos extremos, frases ambíguas.
Uso: python3 tests/test_bot_completo2.py
"""
import os, sys, time, textwrap
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from dotenv import load_dotenv
load_dotenv()

from bot.intent_regex import classificar_regex
from bot.intent import classificar_completo
from bot.responder import processar

TEL_TESTE = "5581999990001"   # T002 - BRUNO TESTE

TODAS_2 = [
    # --- Saudação / Primeiro contato (variações coloquiais) ---
    "oi sumido",
    "oii",
    "e aí",
    "ola",
    "olá tudo bem",
    "bom dia doutor",
    "boa noite",
    "salve",
    "ei",
    "me ajuda",

    # --- Último repasse (coloquial / abreviado) ---
    "qto recebi",
    "me manda o repasse",
    "quanto caiu?",
    "meu repasse",
    "qual foi meu valor?",
    "me passa o resultado",
    "quero ver o que recebi",
    "valor do mes",
    "extrato do mes",
    "me manda o ultimo",

    # --- Mês específico (variações com barras, pontos, abreviações) ---
    "jan/26",
    "fev 26",
    "mar/2026",
    "jun 2025",
    "jul/25",
    "agosto 2025",
    "set/2025",
    "outubro 25",
    "dez 25",
    "nov/2025",

    # --- Mês específico (formato textual ambíguo) ---
    "como foi em fevereiro?",
    "e marco?",
    "e janeiro?",
    "quero ver abril",
    "me manda maio",
    "o que recebi em junho",
    "julho de 2025",
    "agosto do ano passado",
    "como foi setembro?",
    "e outubro?",

    # --- Procedimentos do mês (variações) ---
    "que procedimentos fiz?",
    "lista os meus atendimentos",
    "quais foram os procedimentos",
    "me mostra os procedimentos de fev",
    "procedimentos de marco",
    "o que fiz em jan",
    "atendimentos de novembro",
    "cirurgias de dez",
    "consultas que fiz",
    "quais foram os atendimentos do mes",

    # --- Mais realizado (variações) ---
    "o que eu mais fiz?",
    "qual meu procedimento top?",
    "qual realizei mais vezes?",
    "o que mais operei?",
    "qual o meu procedimento mais comum?",
    "qual mais repeti?",
    "qual foi o mais feito?",
    "o que mais atendi?",
    "qual o procedimento lider?",
    "qual o mais executado?",

    # --- Top rentáveis (variações e limites) ---
    "top 1 procedimento",
    "top 2 procedimentos",
    "top 10 procedimentos",
    "top 20",
    "me manda o top",
    "quais os mais lucrativos?",
    "o que me pagou mais?",
    "procedimento mais rentavel",
    "qual me deu mais dinheiro?",
    "ranking de procedimentos",

    # --- Convênios (variações) ---
    "quais convenios tenho?",
    "me lista os convenios",
    "convenios de fevereiro",
    "qual convenio mais usou?",
    "convenio que mais pagou",
    "top 3 convenios",
    "quais os melhores convenios?",
    "convenio que menos pagou",
    "menor convenio",
    "qual convenio eu menos uso?",

    # --- Comparativos (variações coloquiais) ---
    "compara fev com mar",
    "jan vs fev",
    "diferenca de jan pra fev",
    "como foi jan comparado com dez?",
    "marco vs janeiro",
    "compara esse mes com o de antes",
    "como evoluiu de jan pra fev?",
    "comparativo de meses",
    "foi melhor ou pior que o anterior?",
    "cresci ou cai esse mes?",

    # --- Melhor mês (variações) ---
    "qual meu mes record?",
    "quando recebi mais?",
    "meu melhor resultado foi quando?",
    "qual foi o mes top?",
    "em qual mes bati recorde?",

    # --- Acumulado do ano (variações) ---
    "total do ano",
    "quanto recebi no ano?",
    "acumulado 2025",
    "acumulado 2026",
    "quanto ja recebi em 2026?",

    # --- Imposto (variações) ---
    "quanto paguei de ir?",
    "imposto do ano",
    "desconto de imposto em 2026",
    "ir 2026",
    "ir 2025",

    # --- Encerramento (variações) ---
    "ok obrigado",
    "valeu!",
    "tmj",
    "flw",
    "ate mais",
]

REPRESENTATIVAS_2 = [
    ("F1 - Saudacao coloquial",      "e aí"),
    ("F1 - Ajuda simples",           "me ajuda"),
    ("F2 - Repasse coloquial",       "quanto caiu?"),
    ("F2 - Extrato coloquial",       "extrato do mes"),
    ("F3 - Mes abreviado barra",     "jan/26"),
    ("F3 - Mes textual ambiguo",     "e janeiro?"),
    ("F3 - Agosto passado",          "agosto do ano passado"),
    ("F4 - Procedimentos coloquial", "que procedimentos fiz?"),
    ("F4 - Procedimentos de fev",    "me mostra os procedimentos de fev"),
    ("F5 - Mais fiz coloquial",      "o que eu mais fiz?"),
    ("F5 - Mais common",             "qual o meu procedimento mais comum?"),
    ("F6 - Top 1",                   "top 1 procedimento"),
    ("F6 - Top 10",                  "top 10 procedimentos"),
    ("F6 - Ranking",                 "ranking de procedimentos"),
    ("F7 - Convenios lista",         "me lista os convenios"),
    ("F7 - Convenio menos pagou",    "convenio que menos pagou"),
    ("F8 - Jan vs Fev",              "jan vs fev"),
    ("F8 - Evoluiu",                 "como evoluiu de jan pra fev?"),
    ("F9 - Mes record",              "qual meu mes record?"),
    ("F10 - Acumulado 2026",         "acumulado 2026"),
    ("F10 - Quanto ja recebi",       "quanto ja recebi em 2026?"),
    ("F11 - IR 2026",                "ir 2026"),
    ("F11 - Imposto coloquial",      "quanto paguei de ir?"),
    ("F15 - Tmj",                    "tmj"),
    ("F15 - Flw",                    "flw"),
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
print(f"\n{SEP2}\nETAPA 1 — CLASSIFICACAO (todas as {len(TODAS_2)} perguntas novas)\n{SEP2}\n")

resultados_class = []

for i, msg in enumerate(TODAS_2, 1):
    r = classificar_regex(msg)
    via = "regex"
    if r is None:
        r = classificar_completo(msg)
        via = "haiku"
        time.sleep(0.2)

    intent   = r.get("intent", "?")
    rd       = r.get("resposta_direta")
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

total    = len(TODAS_2)
n_haiku  = sum(1 for r in resultados_class if r[3] == "haiku")
n_prob   = sum(1 for r in resultados_class if r[4])
print(f"\n{SEP}")
print(f"Total: {total}  |  Regex: {total-n_haiku}  |  Haiku: {n_haiku}  |  Problemas: {n_prob}")

problemas_class = [(r[0], TODAS_2[r[0]-1], r[2]) for r in resultados_class if r[4]]
if problemas_class:
    print("\nProblemas:")
    for n, msg, intent in problemas_class:
        print(f"  {n:3}. \"{msg}\"  ->  {intent}")

# ─────────────────────────────────────────────
# ETAPA 2 — Respostas completas (representativas)
# ─────────────────────────────────────────────
print(f"\n\n{SEP2}\nETAPA 2 — RESPOSTAS COMPLETAS ({len(REPRESENTATIVAS_2)} representativas)\n{SEP2}")

problemas_resp = []

for label, pergunta in REPRESENTATIVAS_2:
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
print(f"Respostas      {len(REPRESENTATIVAS_2)} testadas  |  {len(problemas_resp)} com problema\n")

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
