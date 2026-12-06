"""
Terceira bateria — 100 perguntas: typos, numerais por extenso, campos financeiros,
mixes de intent, frases muito curtas/longas, edge cases de data.
Uso: python3 tests/test_bot_completo3.py
"""
import os, sys, time, textwrap
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from dotenv import load_dotenv
load_dotenv()

from bot.intent_regex import classificar_regex
from bot.intent import classificar_completo
from bot.responder import processar

TEL_TESTE = "5581999990001"   # T002 - BRUNO TESTE

TODAS_3 = [
    # --- Saudação com pontuação / emoji ---
    "oi!",
    "oi!!",
    "olá!",
    "boa tarde!",
    "bom dia :)",
    "oi, tudo bem?",
    "e ai doutor",
    "salve!",

    # --- Último repasse — frases longas e mistas ---
    "quanto eu recebi esse mes",
    "me diz quanto veio esse mes",
    "quero saber meu repasse atual",
    "qual foi meu ganho desse mes",
    "me manda o resultado desse mes",
    "como foi esse mes",
    "cadê meu repasse",
    "quero ver meu extrato",

    # --- Mês sem ano — numerais e abreviações novas ---
    "set 26",
    "out 26",
    "nov 26",
    "dez 26",
    "jan 25",
    "fev 25",
    "mar 25",
    "abr 25",

    # --- Mês + ano formato diferente ---
    "setembro de 2026",
    "outubro de 2026",
    "novembro de 2026",
    "dezembro de 2026",
    "janeiro de 2025",
    "fevereiro de 2025",
    "marco de 2026",
    "abril de 2026",

    # --- Procedimentos variações longas ---
    "quero ver a lista de procedimentos de fevereiro",
    "me mostra os atendimentos que fiz no mes passado",
    "lista todos os procedimentos do ultimo mes",
    "quais foram todos os atendimentos de janeiro de 2026",
    "me da a lista completa de cirurgias de marco",
    "procedimentos realizados em novembro",
    "o que atendi em dezembro",
    "quantos atendimentos tive esse mes",

    # --- Top procedimentos — numerais por extenso e variações ---
    "top cinco procedimentos",
    "top tres procedimentos",
    "top dez procedimentos",
    "top procedimentos desse mes",
    "top procedimentos de fevereiro",
    "me da o top 5 de procedimentos",
    "quero ver os 5 mais rentaveis",
    "quais os 5 melhores procedimentos",

    # --- Mais realizado — variações novas ---
    "qual o procedimento que mais fiz esse mes",
    "o que mais realizei em janeiro",
    "qual o procedimento que mais repeti em fevereiro",
    "qual atendimento eu mais fiz em marco",
    "o que mais executei no mes",
    "qual cirurgia mais operei",
    "qual consulta mais realizei",
    "o que fiz mais vezes em novembro",

    # --- Convênios — variações e sem mês ---
    "quais convenios me pagaram mais",
    "me lista todos os convenios",
    "qual convenio me paga mais",
    "top 5 convenios",
    "top 3 convenios de fevereiro",
    "qual convenio me rendeu mais",
    "convenio que menos usou em janeiro",
    "qual o convenio menos rentavel",

    # --- Comparativos — novas variações ---
    "compara fevereiro e marco",
    "fevereiro vs marco",
    "marco comparado com janeiro",
    "como foi fevereiro em relacao a janeiro",
    "diferenca entre novembro e dezembro de 2025",
    "janeiro 2026 vs novembro 2025",
    "compara esse mes com o passado",
    "como foi esse mes comparado ao anterior",

    # --- Melhor mês — variações novas ---
    "qual mes eu mais ganhei",
    "em qual mes recebi mais dinheiro",
    "qual foi o mes mais lucrativo",
    "qual mes foi o melhor pra mim",
    "qual o mes com maior repasse",
    "qual mes eu fiz mais",

    # --- Acumulado e imposto — variações novas ---
    "quanto acumulei no ano de 2025",
    "total liquido de 2026",
    "quanto ganhei ao longo de 2026",
    "soma do ano de 2025",
    "total do ano passado",
    "quanto de imposto paguei em 2025",
    "desconto de imposto de 2026",
    "qual o total de imposto descontado em 2025",

    # --- Glosa variações ---
    "em que meses tive glosa",
    "houve glosa em algum mes",
    "quais meses foram glosados",
    "tive desconto por glosa",
    "valor glosado em 2025",

    # --- Paciente variações ---
    "o joao silva esta no relatorio",
    "ja atendi a maria silva",
    "quantas vezes operei o jose costa",
    "quais procedimentos fiz para a ana lima",
    "a lucia mendes aparece no relatorio",

    # --- Encerramento variações ---
    "ok obg",
    "muito obrigado mesmo",
    "perfeito, obrigado",
    "show, valeu",
    "excelente, obrigado",
]

REPRESENTATIVAS_3 = [
    ("F1 - Oi com exclamacao",       "oi!"),
    ("F1 - E ai doutor",             "e ai doutor"),
    ("F2 - Esse mes repasse",        "quanto eu recebi esse mes"),
    ("F2 - Como foi esse mes",       "como foi esse mes"),
    ("F2 - Cade repasse",            "cadê meu repasse"),
    ("F3 - Set 26",                  "set 26"),
    ("F3 - Setembro de 2026",        "setembro de 2026"),
    ("F4 - Lista procs passado",     "me mostra os atendimentos que fiz no mes passado"),
    ("F4 - Procs realizados nov",    "procedimentos realizados em novembro"),
    ("F5 - Mais fiz esse mes",       "qual o procedimento que mais fiz esse mes"),
    ("F5 - Mais operei",             "qual cirurgia mais operei"),
    ("F6 - Top 5 mes",               "top procedimentos desse mes"),
    ("F6 - Top fev",                 "top procedimentos de fevereiro"),
    ("F6 - Os 5 mais rentaveis",     "quero ver os 5 mais rentaveis"),
    ("F7 - Convenios pagaram mais",  "quais convenios me pagaram mais"),
    ("F7 - Top 5 convenios",         "top 5 convenios"),
    ("F7 - Menos rentavel",          "qual o convenio menos rentavel"),
    ("F8 - Fev e marco",             "compara fevereiro e marco"),
    ("F8 - Esse mes vs passado",     "compara esse mes com o passado"),
    ("F9 - Mais ganhei",             "qual mes eu mais ganhei"),
    ("F9 - Mais lucrativo",          "qual foi o mes mais lucrativo"),
    ("F10 - Total liquido 2026",     "total liquido de 2026"),
    ("F10 - Total ano passado",      "total do ano passado"),
    ("F11 - Imposto 2025",           "quanto de imposto paguei em 2025"),
    ("F13 - Glosa meses",            "em que meses tive glosa"),
    ("F14 - Paciente jose",          "quantas vezes operei o jose costa"),
    ("F15 - Ok obg",                 "ok obg"),
    ("F15 - Show valeu",             "show, valeu"),
]

FALLBACK_MARKERS = ["nao entendi", "pode escolher", "como posso ajudar", "nao foi possivel"]

def is_fallback(resp):
    return any(m in resp.lower() for m in FALLBACK_MARKERS)

def avaliar(resp, pergunta):
    if is_fallback(resp):           return "FALLBACK"
    if not resp or len(resp) < 10:  return "VAZIO"
    return "OK"

SEP  = "-" * 80
SEP2 = "=" * 80

# ─────────────────────────────────────────────
# ETAPA 1 — Classificacao de todas as perguntas
# ─────────────────────────────────────────────
print(f"\n{SEP2}\nETAPA 1 — CLASSIFICACAO (todas as {len(TODAS_3)} perguntas - bateria 3)\n{SEP2}\n")

resultados_class = []

for i, msg in enumerate(TODAS_3, 1):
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
    if r.get("mes_a"):      params.append(f"A={r['mes_a']}")
    if r.get("mes_b"):      params.append(f"B={r['mes_b']}")
    params_str = "  [" + ", ".join(params) + "]" if params else ""

    problema = intent in ("fallback_menu", "desconhecido") and not rd
    status   = " *** PROBLEMA ***" if problema else ""

    print(f"{i:3}. [{via:5}] {intent:28}{params_str}{status}")
    if rd:
        print(f"       resposta_direta: {rd[:60]}")

    resultados_class.append((i, msg, intent, via, problema))

total    = len(TODAS_3)
n_haiku  = sum(1 for r in resultados_class if r[3] == "haiku")
n_prob   = sum(1 for r in resultados_class if r[4])
print(f"\n{SEP}")
print(f"Total: {total}  |  Regex: {total-n_haiku}  |  Haiku: {n_haiku}  |  Problemas: {n_prob}")

problemas_class = [(r[0], TODAS_3[r[0]-1], r[2]) for r in resultados_class if r[4]]
if problemas_class:
    print("\nProblemas:")
    for n, msg, intent in problemas_class:
        print(f"  {n:3}. \"{msg}\"  ->  {intent}")

# ─────────────────────────────────────────────
# ETAPA 2 — Respostas completas (representativas)
# ─────────────────────────────────────────────
print(f"\n\n{SEP2}\nETAPA 2 — RESPOSTAS COMPLETAS ({len(REPRESENTATIVAS_3)} representativas)\n{SEP2}")

problemas_resp = []

for label, pergunta in REPRESENTATIVAS_3:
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
print(f"Respostas      {len(REPRESENTATIVAS_3)} testadas  |  {len(problemas_resp)} com problema\n")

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
