"""
Classificação rápida via regex — apenas casos simples, determinísticos e de alto volume.
Tudo que tem variação semântica, parâmetros compostos ou ambiguidade vai para o Haiku.

Casos cobertos (9):
  1. saudacao          — cumprimentos
  2. agradecimento     — → desconhecido com resposta_direta
  3. ajuda             — "o que você faz?", "menu"
  4. ultimo_mes        — frases de repasse sem mês específico
  5. mes_especifico    — mês identificável sem contexto adicional
  6. melhor_mes        — "meu melhor mês"
  7. acumulado_ano     — "total do ano", "quanto acumulei em 2026"
  8. procedimentos_mes — "atendimentos do mês" / "desse mês" sem mês nomeado
  9. glosas_detalhadas — "o que foi glosado", "quais procedimentos foram cortados"

Intents que ficaram para o Haiku:
  top_procedimentos, procedimentos_mes, procedimentos_ano,
  top_convenios, comparar_meses, imposto_anual, meses_glosa,
  buscar_paciente, acumulado_historico, mes_especifico complexo
"""
import re
import random
import unicodedata
from datetime import datetime
from typing import Optional
from bot.procedimento_codigo import classificar_codigo
from bot.controle_conversa import classificar_controle


# ---------------------------------------------------------------------------
# Normalização
# ---------------------------------------------------------------------------

def _norm(texto: str) -> str:
    t = texto.lower().strip()
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[!?.,:;]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


# ---------------------------------------------------------------------------
# 1. Saudação
# ---------------------------------------------------------------------------

_RE_SAUDACAO = re.compile(
    r"^("
    r"oi+|ola|opa|ei|e\s*ai|eai|hey|hello|"
    r"bom\s+dia(?:[\s,]+\w+)?(?:[\s,]+tudo\s*\w*)?|"
    r"boa\s+tarde(?:[\s,]+\w+)?(?:[\s,]+tudo\s*\w*)?|"
    r"boa\s+noite(?:[\s,]+\w+)?(?:[\s,]+tudo\s*\w*)?|"
    r"tudo\s+bem|tudo\s+bom|salve|"
    r"oi\s*,?\s*tudo\s*\w*[?.!]*|"
    r"e\s+ai\s+\w+|oi\s+sumido|oii+"
    r")[!?.\s:)=D]*$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 2. Agradecimento → desconhecido com resposta_direta
# ---------------------------------------------------------------------------

_RESPOSTAS_AGRADECIMENTO = [
    "Disponha! Qualquer dúvida é só chamar. 😊",
    "Por nada! Estou aqui sempre que precisar.",
    "Fico feliz em ajudar! Até mais.",
    "De nada! Se tiver mais dúvidas, é só perguntar.",
    "Sempre à disposição, doutor!",
    "Tmj! Qualquer coisa, pode chamar. 🤝",
]

_RE_AGRADECIMENTO = re.compile(
    r"^("
    r"obrigad[ao]|valeu+|vlw|tmj|flw|falou|blz|"
    r"ok\s*obg|ok\s*obrigad[ao]|"
    r"muito\s+obrigad[ao]|mto\s*obg|"
    r"perfeito\s*,?\s*obrigad[ao]|"
    r"show\s*,?\s*valeu|"
    r"excelente\s*,?\s*obrigad[ao]|"
    r"ate\s+mais|ate\s+logo|ate\s*logo|"
    r"ok|obg|thx|thanks|grat[ao]"
    r")(?:\s+(?:mesmo|sim|claro|demais|hein|ae))?[!.]*$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 3. Ajuda
# ---------------------------------------------------------------------------

_RE_AJUDA = re.compile(
    r"\bajuda\b|\bmenu\b|o\s+que\s+(voce|vc)\s+(faz|pode)|"
    r"\bcomandos\b|\bopcoes\b|\bfuncionalidades\b|\bcomo\s+usar\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 4. Último repasse (sem mês específico na frase)
# ---------------------------------------------------------------------------

_RE_ULTIMO = re.compile(
    r"\b(ultimo|meu)\s*(repasse|resultado|extrato|relatorio)\b"
    r"|\brepasse\b$"
    r"|\bquanto\s+(recebi|caiu|veio)\b"
    r"|\bqto\s+recebi\b"
    r"|\bme\s+(manda|passa|mostra)\s+o\s+(repasse|resultado|extrato|ultimo)\b"
    r"|\bvalor\s+do\s+mes\b"
    r"|\bcade\s+meu\s+repasse\b"
    r"|\bextrato(\s+(geral|completo|detalhado|mensal))?(\s+do\s+mes)?\s*[!?.]*$"  # extrato sozinho ou com qualif.
    r"|\b(resumo|relatorio)(\s+(geral|completo|detalhado|mensal))?(\s+do\s+mes)?\s*[!?.]*$"
    r"|\bresultado\s+(da\s+tope|desse\s+mes)\b"
    r"|\bquero\s+ver\s+meu\s+extrato\b"
    r"|\bquanto\s+ganhei\b(?!\s+em\s+\d)"    # "quanto ganhei?" sem ano
    r"|\bme\s+diz\s+quanto\s+(recebi|veio)\b"
    r"|\bquero\s+saber\s+meu\s+repasse\b"
    r"|\bcomo\s+foi\s+esse\s+mes\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 5. Mês específico — extração de YYYY-MM
# ---------------------------------------------------------------------------

_MESES = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4,
    "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
    "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
}

_RE_MES_FLEX = re.compile(
    r"\b(" + "|".join(sorted(_MESES.keys(), key=len, reverse=True)) + r")\b"
    r"(?:(?:\s+de)?\s*[-/]?\s*(202[0-9]|2[3-9]))?"
)

_RE_ANO_PASSADO = re.compile(r"\b(ano\s+passado|ano\s+anterior)\b")


def _extrair_mes_especifico(texto_norm: str) -> Optional[str]:
    """
    Tenta extrair competência YYYY-MM do texto normalizado.
    Retorna 'YYYY-MM' ou None.
    """
    t = texto_norm
    ano_atual = datetime.now().year

    # 1. YYYY-MM explícito
    m = re.search(r"\b(202[0-9])-(0[1-9]|1[0-2])\b", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}"

    # 2. MM/YYYY ou MM-YYYY
    m = re.search(r"\b(0[1-9]|1[0-2])[/\-](202[0-9])\b", t)
    if m:
        return f"{m.group(2)}-{m.group(1)}"

    # 3. Nome do mês + ano (ex: "fevereiro de 2025", "jan 25", "set/2025")
    m = _RE_MES_FLEX.search(t)
    if m:
        nome, ano_raw = m.group(1), m.group(2)
        mm = _MESES[nome]
        if ano_raw:
            ano = int("20" + ano_raw) if len(ano_raw) == 2 else int(ano_raw)
        elif _RE_ANO_PASSADO.search(t):
            ano = ano_atual - 1
        else:
            ano = ano_atual
        return f"{ano}-{mm:02d}"

    # 4. MM/YYYY inline em frase
    m = re.search(r"\b(0[1-9]|1[0-2])/(202[0-9])\b", t)
    if m:
        return f"{m.group(2)}-{m.group(1)}"

    return None


_RE_TEM_MES = re.compile(
    r"\b(" + "|".join(sorted(_MESES.keys(), key=len, reverse=True)) + r")\b"
    r"|\b(202[0-9])-(0[1-9]|1[0-2])\b"
    r"|\b(0[1-9]|1[0-2])[/\-](202[0-9])\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 6. Melhor mês histórico
# ---------------------------------------------------------------------------

_RE_MELHOR = re.compile(
    r"\bmelhor\s+(mes|periodo|resultado|repasse)\b"
    r"|\bmes\s+recorde?\b"
    r"|\brecorde?\s+de\s+(repasse|ganho|resultado)\b"
    r"|\bquando\s+recebi\s+mais\b"
    r"|\bmes\s+(mais\s+lucrativo|top)\b"
    r"|\bmes\s+eu\s+mais\s+(ganhei|recebi|fiz)\b"
    r"|\bmais\s+lucrativo\b"
    r"|\bmaior\s+repasse\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 7. Acumulado do ano (casos simples sem ambiguidade com imposto/outros)
# ---------------------------------------------------------------------------

_RE_ACUMULADO = re.compile(
    r"\bacumul\w*\b.{0,40}\b(ano|202[0-9])\b"
    r"|\b(ano|202[0-9])\b.{0,40}\bacumul\w*\b"
    r"|\btotal\s+(do|de)\s+ano\b"
    r"|\bano\b.{0,20}\btotal\b"
    r"|\bquanto\s+(ja\s+)?(recebi|ganhei)\s+(em\s+)?(202[0-9]|esse\s+ano|este\s+ano)\b"
    r"|\b202[0-9]\b.{0,20}\b(recebi|ganhei)\b"
    r"|\bsoma\b.{0,30}\b(ano|202[0-9])\b"
    r"|\bliquid[ao]\b.{0,30}\b(ano|202[0-9])\b"
    r"|\bao\s+longo\s+de\b.{0,15}\b202[0-9]\b",
    re.IGNORECASE,
)

_RE_TEM_ANO = re.compile(r"\b202[0-9]\b")


# ---------------------------------------------------------------------------
# 8. Comparar dois meses (padrões determinísticos: "X vs Y", "compara X com Y")
# ---------------------------------------------------------------------------

_RE_COMPARAR = re.compile(
    r"\bcompar[ao]\b|\bcomparad[oa]s?\b|\bcompara(?:cao|coes|tivo)s?\b|\bvs\b|\bversus\b",
    re.IGNORECASE,
)


def _extrair_todos_meses(texto_norm: str) -> list:
    """Retorna todas as competências YYYY-MM encontradas, na ordem de aparição."""
    ano_atual = datetime.now().year
    matches = []
    for m in _RE_MES_FLEX.finditer(texto_norm):
        nome, ano_raw = m.group(1), m.group(2)
        mm = _MESES[nome]
        ano = (int("20" + ano_raw) if len(ano_raw) == 2 else int(ano_raw)) if ano_raw else ano_atual
        comp = f"{ano}-{mm:02d}"
        if comp not in matches:
            matches.append(comp)
    return matches


def _extrair_comparar_meses(texto_norm: str):
    """
    Retorna (mes_a, mes_b) se dois meses identificáveis estiverem no texto,
    ou None se não for possível determinar ambos via regex.
    """
    t = texto_norm
    if not _RE_COMPARAR.search(t):
        return None

    meses = _extrair_todos_meses(t)
    if len(meses) >= 2:
        return meses[0], meses[1]

    # "esse mes com o anterior/passado"
    if re.search(r"\b(esse|este)\s+mes\b", t) and re.search(r"\b(anterior|passado|antes)\b", t):
        now = datetime.now()
        mes_atual = f"{now.year}-{now.month:02d}"
        mes_ant = f"{now.year}-{now.month-1:02d}" if now.month > 1 else f"{now.year-1}-12"
        return mes_ant, mes_atual

    return None


# ---------------------------------------------------------------------------
# Classificador principal
# ---------------------------------------------------------------------------

_rnd = random.Random()


def classificar_regex(mensagem: str) -> Optional[dict]:
    """
    Classifica a mensagem via regex.
    Retorna dict com 'intent' e parâmetros, ou None se nenhum padrão bater.
    None indica que o Haiku deve ser usado.
    """
    controle = classificar_controle(mensagem)
    if controle is not None:
        return controle
    codigo = classificar_codigo(mensagem)
    if codigo is not None:
        return codigo
    t = _norm(mensagem)

    # 0b1. EXPLICAÇÃO DE CONCEITO ("o que é rateio?", "por que tem imposto?", "como funciona glosa?")
    # Tem prioridade sobre frustração quando há clara dúvida pedagógica.
    m_explica = re.search(
        r"\b(o\s+que\s+(e|é)|pra\s+que\s+(serve|tem)|por\s+que\s+(tem|paguei?|desconta?m?)|como\s+(funciona|que\s+e|que\s+é)|"
        r"o\s+que\s+significa|nao\s+entendi\s+(o|esse|essa))\s+"
        r"(?:o|a|esse|essa|esse\s+tal|essa\s+tal|de)?\s*(?P<conceito>rateio|glosa|imposto|liquido|líquido|bruto|variacao|variação|repasse)\b",
        t,
    )
    if m_explica:
        conceito_raw = m_explica.group("conceito").lower()
        conceito = {"líquido": "liquido", "variação": "variacao"}.get(conceito_raw, conceito_raw)
        return {
            "intent": "explicar_conceito",
            "mes": None, "ano": None, "limite": None,
            "paciente": None, "tipo": None, "inverter": None,
            "ordenar_por": None,
            "mes_a": None, "mes_b": None,
            "total_geral": None, "detalhado": None,
            "campo": conceito, "resposta_direta": None,
        }

    # 0b2. QUESTIONAMENTO DE VALORES ("fiz mais que isso", "não bate", "valor errado", "faltou cirurgia")
    # Tem prioridade sobre frustração — médico quer CONFERIR, não desabafar
    _quest_valor = re.search(
        r"\b(fiz|operei|atendi|realizei|tive)\s+(mais|muito\s+mais|bem\s+mais)\b"
        r"|\b(faltou|faltaram|falta)\s+(cirurgia|consulta|procedimento|atendimento|paciente)"
        r"|\b(nao|não)\s+(bate|esta\s+batendo|recebi\s+tudo|recebi\s+tudo|veio\s+tudo)"
        r"|\b(valor|conta)\s+(errado|errada|nao\s+bate|n[ãa]o\s+confere)"
        r"|\bessa\s+conta\s+ta\s+errada\b",
        t,
    )
    if _quest_valor and not re.search(r"\b(dr|dra|doutor|doutora)\s+\w+\b", t):
        # Roteia pra procedimentos_mes (último mês) com flag pra abertura empática
        return {
            "intent": "procedimentos_mes",
            "mes": None, "ano": None, "limite": None,
            "paciente": None, "tipo": None, "inverter": None,
            "ordenar_por": None,
            "mes_a": None, "mes_b": None,
            "total_geral": None, "detalhado": None,
            "campo": None, "resposta_direta": None,
            "_origem_questionamento": True,
        }

    # 0b3. CONTESTAR GLOSA ("contestar glosa", "essa glosa", "foi roubo")
    _contestar_glosa = re.search(
        r"\b(contestar?|questionar|recorrer|impugnar)\s+(essa\s+|esta\s+|a\s+|essa\s+tal\s+)?(glosa|glosagem)\b"
        r"|\b(essa\s+|esta\s+|a\s+)?glosa\s+(foi|ta|esta|está)\s+(roubo|errada|absurda)"
        r"|\b(foi\s+roubo|roubo)\s+essa\s+glosa\b",
        t,
    )
    if _contestar_glosa:
        return {
            "intent": "glosas_detalhadas",
            "mes": None, "ano": None, "limite": None,
            "paciente": None, "tipo": None, "inverter": None,
            "ordenar_por": None,
            "mes_a": None, "mes_b": None,
            "total_geral": None, "detalhado": None,
            "campo": None, "resposta_direta": None,
            "_origem_contestacao": True,
        }

    # 0b4. Detecção de frustração — escalação imediata.
    # Roda DEPOIS de 0b1/0b2/0b3: dúvida pedagógica, questionamento de valor e
    # contestação de glosa têm prioridade (médico quer conferir, não desabafar).
    if re.search(r"\b(ta|esta|está)\s+(tudo\s+)?(errado|errada|erradissimo)\b", t) or \
       re.search(r"\b(isso|tudo|isso\s+aqui)\s+(ta|esta|está)\s+(errado|errada|uma\s+merda|uma\s+bost[ae])\b", t) or \
       re.search(r"\bnao\s+(e|é)\s+(isso|assim)\b", t) or \
       re.search(r"\b(tu|voce|vc)\s+nao\s+entend\w+\b", t) or \
       re.search(r"\bnao\s+(funciona|serve|presta|adianta)\b", t) or \
       re.search(r"\b(burr[oa]|inutil|porcaria|merda|bost[ae])\b", t) or \
       re.search(r"\?{2,}|\!{3,}", t) or \
       re.search(r"\bque\s+(isso|porra|saco|raiva|absurdo)\b", t):
        return {"intent": "frustracao", "mes": None, "paciente": None, "resposta_direta": None}

    # 0a. "Você é robô / IA?"
    if re.search(r"\b(voce|vc|tu)\s+e\s+(uma?\s+)?(robo|robô|ia|inteligencia\s+artificial|automatico|bot|maquina|chatbot|assistente\s+virtual|gpt|chatgpt|claude)\b", t) or \
       re.search(r"^(voce|vc)\s+e\s+(pessoa|gente|humana?|real)\b", t) or \
       re.search(r"\bisso\s+e\s+(robo|robô|bot|automatico|ia)\b", t):
        return {"intent": "sou_ia", "mes": None, "paciente": None, "resposta_direta": None}

    # 0. Comandos rápidos (slash commands estilo /menu, /parar, /ajuda)
    if re.match(r"^/?(menu|comandos|opcoes|opções)\b", t):
        return {"intent": "ajuda", "mes": None, "paciente": None, "resposta_direta": None}
    if re.match(r"^/?(parar|cancelar|sair|stop|nao\s+quero\s+mais\s+receber|descadastrar|opt[\s-]?out)\b", t):
        return {"intent": "opt_out", "mes": None, "paciente": None, "resposta_direta": None}
    if re.match(r"^/?(falar\s+com\s+(gestao|humano|atendente)|atendimento\s+humano|preciso\s+de\s+ajuda)\b", t):
        return {"intent": "escalacao_humana", "mes": None, "paciente": None, "resposta_direta": None}

    # 1. Saudação
    if _RE_SAUDACAO.match(t):
        return {"intent": "saudacao", "mes": None, "paciente": None, "resposta_direta": None}

    # 2. Agradecimento → resposta social direta (não consulta banco)
    if _RE_AGRADECIMENTO.match(t):
        return {
            "intent": "desconhecido",
            "mes": None,
            "paciente": None,
            "resposta_direta": _rnd.choice(_RESPOSTAS_AGRADECIMENTO),
        }

    # 3. Ajuda
    if _RE_AJUDA.search(t):
        return {"intent": "ajuda", "mes": None, "paciente": None, "resposta_direta": None}

    # 3b. Top procedimentos por valor (intercepta "melhores procedimentos" antes de virar lista)
    if re.search(
        r"\b(melhor(es)?|mais\s+(rent|lucra|valios|caro|gan))\w*\s+(procedimentos?|atendimentos?|cirurgias?|consultas?)\b"
        r"|\b(procedimentos?|atendimentos?|cirurgias?|consultas?)\s+(mais|melhor)\w*\s+(rent|lucra|valios|caro|gan)",
        t,
    ):
        mes = _extrair_mes_especifico(t)
        tipo = None
        if re.search(r"\bcirurgia", t):
            tipo = "cirurgia"
        elif re.search(r"\bconsulta", t):
            tipo = "consulta"
        return {
            "intent": "top_procedimentos",
            "mes": mes, "ano": None, "limite": 5,
            "paciente": None, "tipo": tipo, "inverter": None,
            "ordenar_por": "valor",
            "mes_a": None, "mes_b": None,
            "total_geral": mes is None, "detalhado": None,
            "campo": None, "resposta_direta": None,
        }

    # 3c. Acumulado período (range "de X a Y", "entre X e Y")
    m_range = re.search(
        r"\b(de|entre|do)\s+(" + "|".join(sorted(_MESES.keys(), key=len, reverse=True)) + r")"
        r"(?:\s+de\s+(202[0-9]))?\s+(a|ate|até|e)\s+("
        + "|".join(sorted(_MESES.keys(), key=len, reverse=True)) + r")"
        r"(?:\s+de\s+(202[0-9]))?\b",
        t,
    )
    if m_range:
        from datetime import datetime as _dt
        ano_padrao = _dt.now().year
        mes_a_nome = m_range.group(2)
        ano_a = int(m_range.group(3)) if m_range.group(3) else ano_padrao
        mes_b_nome = m_range.group(5)
        ano_b = int(m_range.group(6)) if m_range.group(6) else ano_padrao
        mes_a = f"{ano_a}-{_MESES[mes_a_nome]:02d}"
        mes_b = f"{ano_b}-{_MESES[mes_b_nome]:02d}"
        return {
            "intent": "acumulado_periodo",
            "mes": None, "ano": None, "limite": None,
            "paciente": None, "tipo": None, "inverter": None,
            "ordenar_por": None,
            "mes_a": mes_a, "mes_b": mes_b,
            "total_geral": None, "detalhado": None,
            "campo": None, "resposta_direta": None,
        }

    # 3d. Campo isolado — disparo RESTRITIVO:
    #   - "e o liquido?", "e o bruto", "qual a glosa de fev?", "e o imposto de marco?"
    #   - SOMENTE com prefixo "e (o|a|os|as|do|da)" OU "qual (o|a)" + campo (+ opcional mês específico)
    #   - NÃO dispara se tem "ano" / "202X" (campo_anual) nem "tive" / "tem" (meses_glosa, etc.)
    m_campo = re.match(
        r"^(?:e\s+(?:o|a|os|as|do|da|tb|tambem|também)?\s*"
        r"|qual\s+(?:o|a)\s*"
        r"|me\s+manda\s+(?:o|a)\s+)"
        r"(liquido|líquido|bruto|glosa|imposto|rateio|variacao|variação)\b",
        t,
    )
    _tem_escopo_anual = re.search(r"\b(ano|202[0-9])\b", t)
    _tem_quantif_historico = re.search(r"^(tive|tem|teve|tenho|tivemos)\b", t)
    if m_campo and not _tem_escopo_anual and not _tem_quantif_historico:
        # Regex só assume controle se MÊS está explícito (ex: "e o liquido de fevereiro?").
        # Sem mês explícito ("e o liquido?"), deixa o Haiku decidir com histórico.
        mes = _extrair_mes_especifico(t)
        if mes:
            campo_raw = m_campo.group(1).lower()
            campo = {"líquido":"liquido", "variação":"variacao"}.get(campo_raw, campo_raw)
            return {
                "intent": "campo_isolado",
                "mes": mes, "ano": None, "limite": None,
                "paciente": None, "tipo": None, "inverter": None,
                "ordenar_por": None,
                "mes_a": None, "mes_b": None,
                "total_geral": None, "detalhado": None,
                "campo": campo, "resposta_direta": None,
            }

    # 4. Melhor mês (antes de ultimo_mes para evitar falso-positivo)
    if _RE_MELHOR.search(t):
        return {"intent": "melhor_mes", "mes": None, "paciente": None, "resposta_direta": None}

    # 5. Último repasse (apenas quando não há mês na frase e não tem "total/historico/geral")
    # Exceção: "extrato/resumo/relatorio geral do mês" — "geral" não significa histórico
    _tem_view_mensal = re.search(r"\b(extrato|resumo|relatorio|repasse)\b", t)
    _tem_escopo_amplo = re.search(r"\b(total|historico|todos|sempre|comeco|inicio|ano)\b", t) or (
        re.search(r"\bgeral\b", t) and not _tem_view_mensal
    )
    _tem_nome_terceiro = re.search(r"\b(dr|dra|doutor|doutora)\s+\w{3,}\b", t)
    # "fulana apareceu/consta no relatório?" é busca de paciente, não pedido de extrato
    _parece_consulta_pessoa = re.search(r"\b(aparec\w+|consta\w*)\b", t)
    if _RE_ULTIMO.search(t) and not _RE_TEM_MES.search(t) and not _tem_escopo_amplo \
       and not _tem_nome_terceiro and not _parece_consulta_pessoa:
        return {"intent": "ultimo_mes", "mes": None, "paciente": None, "resposta_direta": None}

    # 6. Acumulado do ano (apenas quando não tem ambiguidade com imposto)
    if _RE_ACUMULADO.search(t) and not re.search(r"\bimposto\b|\bir\b", t):
        m_ano = re.search(r"\b(202[0-9])\b", t)
        ano = int(m_ano.group(1)) if m_ano else datetime.now().year
        return {
            "intent": "acumulado_ano",
            "ano": ano,
            "mes": None,
            "paciente": None,
            "resposta_direta": None,
        }

    # 7. Comparar dois meses (padrões determinísticos com dois meses identificáveis)
    comp = _extrair_comparar_meses(t)
    if comp:
        mes_a, mes_b = comp
        return {
            "intent": "comparar_meses",
            "mes_a": mes_a,
            "mes_b": mes_b,
            "mes": None,
            "paciente": None,
            "resposta_direta": None,
        }

    # 8. Glosas detalhadas por procedimento
    _RE_GLOSA_DET = re.compile(
        r"\b(o\s+que|quais?|me\s+mostra?|me\s+manda?|lista|detalha?)\b.{0,30}"
        r"\b(glosa(?:do|ram|s)?|glosad[ao]s?|corta\w*|desconta\w*|recusad[ao]s?)\b"
        r"|\bglosa[sd]?\s+(detalhad[ao]s?|por\s+procedimento|item\s+a\s+item)\b"
        r"|\bqua[li][sl]\s+(?:foram\s+)?glosa(?:do|ram|s)\b"
        r"|\bpor\s+que\s+(?:foi\s+)?glosad[ao]\b",
        re.IGNORECASE,
    )
    # Se a pergunta menciona "mes(es) ... glosa" (ex: "quais meses tive glosa"),
    # é meses_glosa, não glosas_detalhadas — deixa o Haiku decidir.
    _menciona_meses = re.search(r"\bm[êe]s(?:es)?\b.{0,15}\bglosa", t)
    if _RE_GLOSA_DET.search(t) and not _menciona_meses:
        mes_extraido_glosa = _extrair_mes_especifico(t)
        return {
            "intent": "glosas_detalhadas",
            "mes": mes_extraido_glosa, "ano": None, "limite": None,
            "paciente": None, "tipo": None, "inverter": None,
            "ordenar_por": None, "mes_a": None, "mes_b": None,
            "total_geral": None, "resposta_direta": None,
        }

    # 10. Procedimentos do mês corrente (sem mês nomeado → busca último disponível)
    _RE_PROC_GENERICO = re.compile(
        r"\b(procedimentos?|atendimentos?|cirurgi[ao]s?|consultas?)\b.{0,35}"
        r"\b(d[eo]\s+mes|esse\s+mes|desse\s+mes|mes\s+atual)\b"
        r"|\b(manda|mande|me\s+manda|mostra|lista|quais|ve[rj])\s+(meus?\s+)?"
        r"(procedimentos?|atendimentos?|cirurgi[ao]s?|consultas?)\s*[?!.]*$",
        re.IGNORECASE,
    )
    if _RE_PROC_GENERICO.search(t) and not _RE_TEM_MES.search(t):
        return {
            "intent": "procedimentos_mes",
            "mes": None, "ano": None, "limite": None,
            "paciente": None, "tipo": None, "inverter": None,
            "ordenar_por": None, "mes_a": None, "mes_b": None,
            "total_geral": None, "resposta_direta": None,
        }

    # 11. Mês específico (formato reconhecível sem contexto adicional)
    mes_extraido = _extrair_mes_especifico(t)
    if mes_extraido:
        # Só classifica como mes_especifico se a mensagem não tem outros intents
        # (ex: "top procedimentos de fevereiro" → Haiku decide o intent real)
        outros_intents = re.search(
            r"\b(top|procedimentos?|convenios?|compar\w*|imposto|acumul|glosa|paciente|ciru(?:r)?gi[ao]s?|consultas?|atendimentos?|quantas?|dr\s+\w{3,}|dra\s+\w{3,}|doutor\s+\w{3,})\b",
            t
        )
        if not outros_intents:
            return {
                "intent": "mes_especifico",
                "mes": mes_extraido,
                "paciente": None,
                "resposta_direta": None,
            }

    # Nenhum padrão → Haiku
    return None
