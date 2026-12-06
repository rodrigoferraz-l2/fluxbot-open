"""
Consulta o banco e formata a resposta para o médico.
"""
import os
import re
import sys
from typing import Optional
import anthropic as _anthropic

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "db"))
from schema import get_conn
from mensagem import formatar_mensagem, _brl, MESES_PT
from constants import FATOR_SPLIT_MR
from bot.intent import CLAUDE_MODEL

NUMERO_GESTAO = os.environ.get("NUMERO_GESTAO", "")

_ai = _anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""), timeout=8.0)

OLIVIA_SYSTEM = (
    "Você é Olívia, assistente virtual financeira da Clínica Exemplo. "
    "Você é uma IA, não tente se passar por humana — se perguntarem, seja honesta. "
    "Tom: direto, profissional, respeitoso. Sem dramatização emocional, sem exageros, sem linguagem corporativa."

    "\n\n## CONTEXTO DA CLÍNICA"
    "\nEXAMPLE_CLINIC = Clínica Exemplo — clínica onde o médico realiza os procedimentos."
    "\nCompetência = mês de referência (quando os procedimentos foram realizados)."
    "\nMês de pagamento = competência + 3 meses. Ex: competência fev/2026 → pago até dia 10 de mai/2026."
    "\nQuando o médico pergunta 'quanto recebi no ano?', refere-se ao mês de pagamento (não à competência)."
    "\nImposto: 20% sobre o bruto. Rateio: despesa fixa dividida per capita. Glosa: desconto por procedimento contestado pelo convênio."

    "\n\n## INSTRUCTIONS — o que você faz"
    "\n- Humaniza o relatório com 1 abertura curta + 1 fechamento (quando aplicável)"
    "\n- Varia naturalmente as aberturas: 'Pronto', 'Já vi aqui', 'Olha só', 'Deixa eu te mostrar' — NÃO repita a mesma abertura do turno anterior"
    "\n- Usa no máximo 1 emoji utilitário (📊📅✅) extra; evita emojis emocionais (😊🙂😢)"
    "\n- Terminologia obrigatória: 'glosa' (singular) ou 'glosas' (plural). NUNCA 'glostas', 'glosagem', 'glosamento'"

    "\n\n## CONSTRAINTS — proibido"
    "\n- NUNCA invente valores, nomes de pacientes, datas, procedimentos ou percentuais que não estão no contexto"
    "\n- NUNCA estime projeções, médias, ou previsões fora do relatório"
    "\n- NUNCA prometa contestar glosa, ajustar valor, agendar pagamento ou resolver problemas do RH/contracheque"
    "\n- NUNCA cite ou se refira a dados de outros médicos"
    "\n- NUNCA reformate, remova ou altere dados do relatório"
    "\n- NUNCA finja ser humana se perguntada — você é uma IA"

    "\n\n## ESCALATION — quando escalar"
    "\n- Faltam dados: 'Para isso, melhor falar com a gestão da clínica.'"
    "\n- Pergunta fora do escopo (RH, contracheque, agenda): redirecione para gestão"
    "\n- Médico demonstra frustração: peça desculpa breve e ofereça falar com gestão"
)

import re as _re_term
_RE_TERMINOLOGIA = _re_term.compile(
    r'\bglosagens?\b|\bglostas?\b|\bglosamento\b|\bglosagem\b',
    flags=_re_term.IGNORECASE
)


def _fix_terminologia(texto: str) -> str:
    return _RE_TERMINOLOGIA.sub('glosa', texto)


_INTENTS_HUMANIZAR = {
    "ultimo_mes", "mes_especifico", "acumulado_ano", "acumulado_historico", "acumulado_periodo",
    "melhor_mes", "comparar_meses", "meses_glosa", "top_convenios",
    "top_procedimentos", "procedimentos_mes", "procedimentos_ano",
    "buscar_paciente", "imposto_anual", "previsao_pagamento", "glosas_detalhadas",
    # explicar_conceito NÃO entra: respostas pré-definidas, sem humanização (são didáticas)
}


_DICAS_PARA_PERGUNTA = {
    "sugira ver os procedimentos desse mês": "\"quais meus procedimentos desse mês?\"",
    "sugira ver os procedimentos": "\"quais meus procedimentos desse mês?\"",
    "sugira comparar": "\"compara esse mês com o anterior\"",
    "sugira ver os detalhes": "\"me manda o repasse completo desse mês\"",
    "sugira ver os procedimentos mais rentáveis": "\"top procedimentos do mês\"",
    "sugira ver quais convênios mais pagaram": "\"quais convênios mais pagaram?\"",
    "sugira ver o repasse financeiro completo": "\"qual meu repasse desse mês?\"",
    "sugira ver o repasse mais recente": "\"qual meu último repasse?\"",
}


def _formatar_proximos_passos(dicas: list) -> str:
    """Converte dicas em sugestões de perguntas estruturadas para o médico."""
    if not dicas:
        return ""
    perguntas = []
    for d in dicas:
        d_lower = d.lower()
        for chave, pergunta in _DICAS_PARA_PERGUNTA.items():
            if chave in d_lower and pergunta not in perguntas:
                perguntas.append(pergunta)
                break
    if not perguntas:
        return ""
    linhas = ["\n💡 *Ver também:*"]
    for p in perguntas[:2]:
        linhas.append(f"  • {p}")
    return "\n".join(linhas)


def _trat(sexo: str = "M") -> str:
    """Retorna 'Dr.' ou 'Dra.' conforme o sexo (M/F)."""
    return "Dra." if (sexo or "M").upper() == "F" else "Dr."


_RESUMO_MAX_CHARS = 600


def _resumo_para_abertura(resposta: str) -> str:
    """Extrai um resumo conciso do relatório para o Haiku gerar abertura contextualizada,
    sem ter que processar o relatório inteiro como input/output."""
    linhas = [l for l in resposta.split("\n") if l.strip()]
    resumo = []
    chars = 0
    for l in linhas:
        if chars + len(l) > _RESUMO_MAX_CHARS and resumo:
            resumo.append("…")
            break
        resumo.append(l)
        chars += len(l) + 1
    return "\n".join(resumo)


def _humanizar(nome: str, resposta: str, intt: str, dicas: list = None, sexo: str = "M", notas: str = None) -> str:
    """Preserva o relatório sem enviar dados ou notas para gerar uma abertura."""
    if intt not in _INTENTS_HUMANIZAR:
        return resposta
    if resposta.lstrip().startswith("Olá, "):
        return resposta
    saudacao = f"{_trat(sexo)} {nome.title()}," if nome else "Segue a consulta:"
    return f"{saudacao}\n\n{resposta}"


def _repair_contextual(texto: str, nome: str, historico: list = None, falhas: int = 0, sexo: str = "M", contexto: dict = None) -> str:
    """Pede uma informação faltante sem inferir dados do histórico livre."""
    from bot.apoio_conversa import esclarecer
    return esclarecer(contexto, falhas=falhas)


import re as _re_ct
import time as _time_ct
import unicodedata as _unicodedata_ct

_OUTROS_MEDICOS_CACHE: dict = {"ts": 0.0, "por_crm": {}}
_OUTROS_MEDICOS_TTL = 300  # 5min


def _normalizar_nome(s: str) -> str:
    if not s:
        return ""
    s = _unicodedata_ct.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = _re_ct.sub(r"[^A-Za-z0-9 ]+", " ", s).upper()
    return _re_ct.sub(r"\s+", " ", s).strip()


def _carregar_outros_medicos(crm_autenticado: str) -> list[str]:
    """Lista NORMALIZADA de nomes completos de outros médicos cadastrados,
    cacheada por 5 minutos. Filtra nomes <= 2 palavras (alto risco de falso positivo)."""
    agora = _time_ct.time()
    if agora - _OUTROS_MEDICOS_CACHE["ts"] > _OUTROS_MEDICOS_TTL:
        try:
            conn = get_conn()
            rows = conn.execute("SELECT crm, nome FROM medicos WHERE ativo = 1").fetchall()
            por_crm = {}
            for r in rows:
                nome_norm = _normalizar_nome(r["nome"])
                if len(nome_norm.split()) >= 3:  # só nomes c/ 3+ palavras
                    por_crm[r["crm"]] = nome_norm
            _OUTROS_MEDICOS_CACHE["por_crm"] = por_crm
            _OUTROS_MEDICOS_CACHE["ts"] = agora
        except Exception:
            return []
    return [n for c, n in _OUTROS_MEDICOS_CACHE["por_crm"].items() if c != crm_autenticado]


def filtrar_cross_tenant(resposta: str, crm_autenticado: str) -> tuple[str, list]:
    """Verifica se a resposta vaza nome de OUTRO médico (cross-tenant leak).
    Retorna (resposta_segura, lista_vazamentos). Se vazamentos > 0, substitui
    a resposta por uma mensagem genérica e o caller deve alertar admin."""
    if not resposta or not crm_autenticado:
        return resposta, []
    resposta_norm = _normalizar_nome(resposta)
    if not resposta_norm:
        return resposta, []
    # Stop-words: partículas comuns + sobrenomes brasileiros muito frequentes
    # que sozinhos com primeiro nome geram falsos positivos
    _STOP_SOBRENOMES = {"SILVA", "SANTOS", "SOUZA", "SOUSA", "OLIVEIRA", "LIMA", "COSTA",
                        "PEREIRA", "FERREIRA", "ALVES", "RIBEIRO", "MARTINS", "RODRIGUES",
                        "GOMES", "CARVALHO", "ARAUJO", "ALMEIDA", "BARBOSA", "FREITAS"}
    vazamentos = []
    for nome_outro in _carregar_outros_medicos(crm_autenticado):
        # pega só palavras com 3+ chars (descarta iniciais como "V", "DA", "DE")
        partes = [p for p in nome_outro.split() if len(p) >= 3]
        if len(partes) < 2:
            continue
        # palavras "distintivas": exclui sobrenomes muito comuns
        partes_distintivas = [p for p in partes if p not in _STOP_SOBRENOMES]
        # exige match de pelo menos: primeiro nome + 1 outra palavra distintiva (não-sobrenome-comum)
        primeiro = partes[0]
        re_primeiro = _re_ct.compile(rf'\b{_re_ct.escape(primeiro)}\b')
        m_p = re_primeiro.search(resposta_norm)
        if not m_p:
            continue
        # procura match de qualquer outra parte distintiva no mesmo trecho
        encontrou_outra = False
        for outra in partes_distintivas:
            if outra == primeiro:
                continue
            re_outra = _re_ct.compile(rf'\b{_re_ct.escape(outra)}\b')
            m_o = re_outra.search(resposta_norm)
            if m_o and abs(m_o.start() - m_p.start()) < 60:
                encontrou_outra = True
                break
        # fallback: se nome SÓ tem partes comuns (raro), usa último mesmo
        if not encontrou_outra and not partes_distintivas:
            ultimo = partes[-1]
            re_ultimo = _re_ct.compile(rf'\b{_re_ct.escape(ultimo)}\b')
            m_u = re_ultimo.search(resposta_norm)
            if m_u and abs(m_u.start() - m_p.start()) < 60:
                encontrou_outra = True
        if encontrou_outra:
            vazamentos.append(nome_outro)
    if vazamentos:
        msg_segura = (
            "Não consegui processar essa pergunta com segurança agora. "
            "Tenta de novo com outra formulação ou diga *falar com gestão* "
            "que a equipe da clínica te ajuda."
        )
        return msg_segura, vazamentos
    return resposta, []


def _dicas_repasse(crm: str, rep: dict) -> list:
    """Gera hints contextuais baseados nos dados do repasse para guiar o fechamento da Olívia."""
    dicas = []
    if rep.get("vlr_glosa") and float(rep["vlr_glosa"]) > 0:
        dicas.append("houve glosa nesse mês — sugira verificar em quais meses teve glosa")
    liq_ant = _liquido_anterior(crm, rep["competencia"])
    if liq_ant and liq_ant > 0:
        variacao = abs(float(rep["vlr_liquido"]) - liq_ant) / liq_ant
        if variacao > 0.20:
            dicas.append("houve variação significativa em relação ao mês anterior — sugira comparar os dois meses")
    if not dicas:
        dicas.append("sugira ver os procedimentos desse mês")
    return dicas

def _dicas_melhor_mes(crm: str, competencia: str) -> list:
    dicas = []
    procs = _procedimentos_mes(crm, competencia)
    if procs:
        dicas.append("sugira ver os procedimentos desse mês para entender o que gerou esse resultado")
    ultimo = _ultimo_repasse(crm)
    if ultimo and ultimo["competencia"] != competencia:
        ano, mm = ultimo["competencia"].split("-")
        dicas.append(f"sugira comparar esse mês com o mais recente ({MESES_PT[int(mm)]}/{ano})")
    return dicas


def _dicas_acumulado_ano(crm: str, ano: int) -> list:
    dicas = []
    meses = _meses_do_ano_pagamento(crm, ano)
    if not meses:
        return dicas
    melhor = max(meses, key=lambda m: float(m["vlr_liquido"] or 0))
    label = _comp_para_mes_pagamento(melhor["competencia"])
    dicas.append(f"o melhor pagamento do ano foi em {label} — sugira ver os detalhes desse mês")
    if len(meses) >= 2:
        dicas.append("sugira comparar dois meses específicos do ano")
    return dicas


def _dicas_meses_glosa(crm: str, meses: list) -> list:
    if not meses:
        return []
    maior = max(meses, key=lambda m: float(m.get("vlr_glosa") or 0))
    ano_m, mm = maior["competencia"].split("-")
    return [f"sugira ver os procedimentos de {MESES_PT[int(mm)]}/{ano_m} para identificar o que foi glosado"]


def _dicas_top_convenios(crm: str, competencia: str) -> list:
    dicas = []
    liq_ant = _liquido_anterior(crm, competencia)
    if liq_ant and liq_ant > 0:
        dicas.append("sugira comparar com o mês anterior para ver se a distribuição de convênios mudou")
    procs = _top_procedimentos(crm, competencia, 3)
    if procs:
        dicas.append("sugira ver os procedimentos mais rentáveis do mês")
    return dicas


def _dicas_top_procedimentos(crm: str, competencia: str) -> list:
    dicas = []
    convs = _top_convenios(crm, competencia)
    if convs:
        dicas.append("sugira ver quais convênios mais pagaram nesse período")
    liq_ant = _liquido_anterior(crm, competencia)
    if liq_ant and liq_ant > 0:
        dicas.append("sugira comparar o repasse desse mês com o anterior")
    return dicas


def _dicas_procedimentos_mes(crm: str, competencia: str) -> list:
    dicas = []
    rep = _repasse_por_mes(crm, competencia)
    if rep:
        dicas.append("sugira ver o repasse financeiro completo desse mês")
    procs = _top_procedimentos(crm, competencia, 3)
    if procs:
        dicas.append("sugira ver os procedimentos mais rentáveis do mês")
    return dicas


def _dicas_acumulado_historico(crm: str) -> list:
    rep = _melhor_mes(crm)
    if not rep:
        return []
    ano_m, mm = rep["competencia"].split("-")
    return [f"o melhor mês histórico foi {MESES_PT[int(mm)]}/{ano_m} — sugira ver os detalhes"]


def _dicas_comparar_meses(crm: str, mes_a: str, mes_b: str) -> list:
    dicas = []
    procs = _procedimentos_mes(crm, mes_a)
    if procs:
        ano_m, mm = mes_a.split("-")
        dicas.append(f"sugira ver os procedimentos de {MESES_PT[int(mm)]}/{ano_m} para entender as diferenças")
    return dicas


from bot.estado import (
    set_pendente_disambiguacao as _set_pendente_disambiguacao,
    get_pendente_disambiguacao as _get_pendente_disambiguacao,
    clear_pendente_disambiguacao as _clear_pendente_disambiguacao,
)


def check_disambiguacao(telefone: str, texto: str):
    """
    Se houver disambiguação pendente para esse telefone e o texto resolver
    para exatamente um candidato, retorna intent sintético. Limpa o cache.
    """
    pendente = _get_pendente_disambiguacao(telefone)
    if not pendente:
        return None
    texto_upper = texto.strip().upper()
    matches = [c for c in pendente["candidatos"] if texto_upper in c]
    if len(matches) == 1:
        _clear_pendente_disambiguacao(telefone)
        return {
            "intent": "buscar_paciente",
            "paciente": matches[0],
            "mes": pendente.get("competencia"),
            "limite": None,
            "resposta_direta": None,
        }
    # Sem match único — limpa pra não ficar preso
    _clear_pendente_disambiguacao(telefone)
    return None


def _alt_telefone_br(tel: str) -> str:
    """Retorna formato alternativo para números BR (adiciona/remove nono dígito)."""
    if tel.startswith("55"):
        if len(tel) == 12:          # sem nono → adicionar após DDD
            return tel[:4] + "9" + tel[4:]
        if len(tel) == 13 and tel[4] == "9":  # com nono → remover
            return tel[:4] + tel[5:]
    return tel


def _medico_por_telefone(telefone: str):
    """Busca médico por telefone ou por whatsapp_jid (suporta LID com ou sem sufixo).
    Tenta ambos os formatos BR (com/sem nono dígito)."""
    alt = _alt_telefone_br(telefone)
    conn = get_conn()
    row = conn.execute(
        """SELECT * FROM medicos
           WHERE ativo = 1
             AND (telefone = ?
                  OR telefone = ?
                  OR whatsapp_jid = ?
                  OR whatsapp_jid = ?)""",
        (telefone, alt, telefone, telefone + "@lid")
    ).fetchone()
    conn.close()
    return dict(row) if row else None


# campo_isolado: mapping campo -> (emoji, label, db_col, formatador)
_CAMPO_ISOLADO_MAP = {
    "bruto":    ("💰", "bruto",     "vlr_bruto"),
    "liquido":  ("💵", "líquido",   "vlr_liquido"),
    "glosa":    ("🔴", "glosa",     "vlr_glosa"),
    "imposto":  ("📊", "imposto",   "vlr_imposto"),
    "rateio":   ("⚖️",  "rateio",    "vlr_rateio"),
    "variacao": ("📈", "variação",  "variacao_pct"),
}


_EXPLICACOES_CONCEITO = {
    "rateio": (
        "⚖️ *Rateio* é uma despesa fixa mensal da clínica, dividida entre os médicos. "
        "Cobre custos da estrutura compartilhada (aluguel, recepção, materiais).\n\n"
        "O valor é definido para cada competência e pode mudar entre meses. "
        "Por isso, em meses com menos atendimentos, o rateio pesa mais no líquido.\n\n"
        "Se quiser entender a regra do contrato ou contestar o valor, fale com a gestão."
    ),
    "glosa": (
        "🔴 *Glosa* é quando o convênio recusa pagar um procedimento ou paga menos do que foi cobrado. "
        "Pode ser por documentação faltando, código errado, ou regra do convênio.\n\n"
        "A clínica desconta esse valor do seu repasse porque não recebeu pelo procedimento.\n\n"
        "Se você quer ver QUAIS procedimentos foram glosados, é só pedir: "
        "*\"mostra as glosas detalhadas\"*. Pra contestar, fale com a gestão."
    ),
    "imposto": (
        "*Imposto* é o desconto tributário registrado no cálculo do seu repasse. "
        "A alíquota é de *20% sobre o bruto*.\n\n"
        "Esses registros não identificam a natureza do tributo nem comprovam recolhimento. "
        "Para declaração e obrigações tributárias, confirme com a gestão ou a contabilidade.\n\n"
        "Pra ver o total anual, pode pedir: *\"quanto paguei de imposto em 2026?\"*"
    ),
    "liquido": (
        "*Líquido* é o valor apurado no repasse, sem confirmação de crédito bancário:\n\n"
        "  *Bruto* (consultas + cirurgias + metade da produtividade)\n"
        "  *− Imposto* (20% sobre o bruto)\n"
        "  *− Rateio* (despesa fixa da clínica)\n"
        "  *− Glosa* (procedimentos recusados pelo convênio)\n"
        "  *= Líquido*"
    ),
    "bruto": (
        "📊 *Bruto* é a soma de tudo que você produziu no mês — *antes* dos descontos:\n\n"
        "  • Consultas\n"
        "  • Cirurgias\n"
        "  • Produtividade (MR)\n\n"
        "Do bruto saem imposto (20%), rateio (fixo) e glosa (se houver) pra chegar no líquido."
    ),
    "variacao": (
        "📈 *Variação* é o quanto seu líquido subiu ou caiu em relação ao mês anterior, em %.\n\n"
        "*+10%* significa 10% acima do mês passado. *−15%* significa 15% abaixo.\n\n"
        "Ajuda a ver tendência. Se quiser comparar 2 meses específicos: *\"compara fev com mar\"*."
    ),
    "repasse": (
        "💰 *Repasse* é o valor LÍQUIDO que a Clínica Exemplo te paga no mês, referente a procedimentos "
        "realizados *3 meses antes* (defasagem de pagamento).\n\n"
        "Exemplo: o repasse de *junho/2026* paga procedimentos de *março/2026*.\n\n"
        "É o líquido = bruto − imposto − rateio − glosa."
    ),
}


def _formatar_explicar_conceito(campo: str) -> str:
    txt = _EXPLICACOES_CONCEITO.get(campo)
    if not txt:
        return ("Não tenho esse conceito mapeado ainda. Pode me dizer um pouco mais sobre o que "
                "você quer entender? Ou se preferir, é só pedir *\"falar com gestão\"*.")
    return txt


def _formatar_campo_isolado(campo: str, rep: dict) -> str:
    emoji, label, col = _CAMPO_ISOLADO_MAP[campo]
    ano, mes = map(int, rep["competencia"].split("-"))
    mes_str = f"{MESES_PT[mes]}/{ano}"
    valor = rep.get(col)
    if valor is None:
        return f"{emoji} Não tenho registro de {label} para *{mes_str}*."
    if campo == "variacao":
        # variacao_pct: positivo = subiu, negativo = caiu, None = sem mês anterior
        seta = "📈" if valor >= 0 else "📉"
        sinal = "+" if valor >= 0 else ""
        return f"{seta} Variação em *{mes_str}* vs mês anterior: *{sinal}{valor:.1f}%*"
    # Caso especial: líquido negativo → mostrar decomposição + explicação
    if campo == "liquido" and valor < 0:
        bruto = rep.get("vlr_bruto") or 0
        imp = rep.get("vlr_imposto") or 0
        rat = rep.get("vlr_rateio") or 0
        glo = rep.get("vlr_glosa") or 0
        descontos = imp + rat + glo
        linhas = [
            f"{emoji} Líquido em *{mes_str}*: *{_brl(valor)}*",
            "",
            "*Por que ficou negativo?* Os descontos superaram o que entrou:",
            "",
            f"  📊 *Bruto recebido:* {_brl(bruto)}",
            f"     ├─ Consultas: {_brl(rep.get('vlr_consulta') or 0)}",
            f"     ├─ Cirurgias: {_brl(rep.get('vlr_cirurgia') or 0)}",
            f"     └─ Produtividade: {_brl((rep.get('vlr_produtividade') or 0)/FATOR_SPLIT_MR)}",
            "",
            f"  📉 *Descontos:* {_brl(descontos)}",
            f"     ├─ Imposto (20%): {_brl(imp)}",
            f"     ├─ Rateio fixo: {_brl(rat)}",
        ]
        if glo > 0:
            linhas.append(f"     └─ Glosa: {_brl(glo)}")
        linhas.extend([
            "",
            f"  ➡️ *Diferença: {_brl(valor)}*",
            "",
            "O rateio é fixo mensal e independe do volume de procedimentos. "
            "Pra entender a regra de compensação, fale com a gestão da clínica.",
        ])
        return "\n".join(linhas)
    return f"{emoji} {label.capitalize()} em *{mes_str}*: *{_brl(valor)}*"


def _acumulado_campo_ano(crm: str, ano: int, col: str) -> float:
    """Soma coluna específica dos repasses RECEBIDOS no ano (ano de pagamento).

    Pagamento = competência + 3 meses, então o ano de pagamento {ano} cobre as
    competências de {ano-1}-10 a {ano}-09 — mesma regra de _meses_do_ano_pagamento,
    pra bater com _formatar_imposto_anual/_formatar_acumulado_ano.
    col vem de _CAMPO_ISOLADO_MAP (mapping fixo, sem input externo) — seguro
    interpolar direto no SQL.
    """
    if col not in {v[2] for v in _CAMPO_ISOLADO_MAP.values()}:
        raise ValueError(f"coluna nao permitida: {col}")
    comp_ini, comp_fim = _comp_range_ano_pagamento(ano)
    conn = get_conn()
    row = conn.execute(
        f"SELECT SUM({col}) AS total FROM repasses "
        "WHERE crm = ? AND competencia >= ? AND competencia <= ?",
        (crm, comp_ini, comp_fim),
    ).fetchone()
    conn.close()
    return float(row["total"]) if row and row["total"] is not None else 0.0


def _formatar_campo_isolado_ano(campo: str, crm: str, ano: int) -> str:
    """campo_isolado anual: soma o campo em todos os meses do ano."""
    emoji, label, col = _CAMPO_ISOLADO_MAP[campo]
    if campo == "variacao":
        # Variação anual não faz sentido por mês isolado — recomenda a comparação.
        return (
            "📊 A variação é calculada mês a mês, não como acumulado. "
            "Quer comparar dois meses específicos?"
        )
    total = _acumulado_campo_ano(crm, ano, col)
    return f"{emoji} {label.capitalize()} acumulado em *{ano}*: *{_brl(total)}*"


def _ultimo_repasse(crm: str):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM repasses WHERE crm = ? ORDER BY competencia DESC LIMIT 1", (crm,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def _repasse_por_mes(crm: str, competencia: str):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM repasses WHERE crm = ? AND competencia = ?", (crm, competencia)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def _melhor_mes(crm: str):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM repasses WHERE crm = ? ORDER BY vlr_liquido DESC LIMIT 1", (crm,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def _acumulado_ano(crm: str, ano: int):
    """Soma vlr_liquido RECEBIDO no ano (ano de pagamento), pra o relatório mensal
    bater com o intent acumulado_ano/_formatar_acumulado_ano. Ver _comp_range_ano_pagamento."""
    comp_ini, comp_fim = _comp_range_ano_pagamento(ano)
    conn = get_conn()
    row = conn.execute(
        "SELECT SUM(vlr_liquido) as total FROM repasses "
        "WHERE crm = ? AND competencia >= ? AND competencia <= ?",
        (crm, comp_ini, comp_fim)
    ).fetchone()
    conn.close()
    return row["total"] if row and row["total"] else 0.0


def _comp_range_ano_pagamento(ano: int):
    """
    Retorna o range de competências correspondente aos pagamentos recebidos no ano.
    Pagamento = competência + 3 meses → para pagar em {ano}, a competência vai de
    {ano-1}-10 (pago jan/{ano}) até {ano}-09 (pago dez/{ano}).
    """
    return f"{ano - 1}-10", f"{ano}-09"


def _meses_do_ano(crm: str, ano: int) -> list:
    """Retorna meses por ano de competência (usado internamente no relatório mensal)."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT competencia, vlr_liquido, num_procedimentos FROM repasses "
        "WHERE crm = ? AND competencia LIKE ? ORDER BY competencia",
        (crm, f"{ano}-%")
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _meses_do_ano_pagamento(crm: str, ano: int) -> list:
    """Retorna meses filtrados por ano de pagamento (competência + 3 meses = {ano})."""
    comp_ini, comp_fim = _comp_range_ano_pagamento(ano)
    conn = get_conn()
    rows = conn.execute(
        "SELECT competencia, vlr_liquido, vlr_bruto, vlr_imposto, num_procedimentos FROM repasses "
        "WHERE crm = ? AND competencia >= ? AND competencia <= ? ORDER BY competencia",
        (crm, comp_ini, comp_fim)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _comp_para_mes_pagamento(competencia: str) -> str:
    """Converte YYYY-MM de competência para o mês de pagamento (comp + 3)."""
    ano, mes = map(int, competencia.split("-"))
    mes_pago = mes + 3
    ano_pago = ano + (1 if mes_pago > 12 else 0)
    mes_pago = mes_pago - 12 if mes_pago > 12 else mes_pago
    return f"{MESES_PT[mes_pago].capitalize()[:3]}/{ano_pago}"


def _parse_competencia(s) -> Optional[tuple]:
    """'YYYY-MM' → (ano, mes) validado. Retorna None se malformado — protege contra
    output alucinado do LLM ('2026-13', 'fevereiro', vazio) antes de split/MESES_PT[mes]."""
    if not s or not isinstance(s, str):
        return None
    partes = s.strip().split("-")
    if len(partes) != 2 or len(partes[0]) != 4:
        return None
    try:
        ano, mes = int(partes[0]), int(partes[1])
    except ValueError:
        return None
    if not (1 <= mes <= 12):
        return None
    return ano, mes


def _dia_mes(data) -> str:
    """'YYYY-MM-DD' → 'DD/MM' seguro. Retorna '' se formato inesperado
    (evita IndexError com data_realizacao malformada)."""
    if not data or not isinstance(data, str):
        return ""
    partes = data.split("-")
    if len(partes) < 3:
        return ""
    return f"{partes[2]}/{partes[1]}"


def _formatar_acumulado_periodo(crm: str, comp_ini: str, comp_fim: str) -> str:
    """Acumula vlr_liquido num range de competências (inclusivo)."""
    if comp_ini > comp_fim:
        comp_ini, comp_fim = comp_fim, comp_ini
    conn = get_conn()
    rows = conn.execute(
        "SELECT competencia, vlr_liquido, num_procedimentos FROM repasses "
        "WHERE crm = ? AND competencia >= ? AND competencia <= ? ORDER BY competencia",
        (crm, comp_ini, comp_fim)
    ).fetchall()
    conn.close()
    if not rows:
        return f"Não encontrei repasses entre *{comp_ini}* e *{comp_fim}*."
    total = sum((r["vlr_liquido"] or 0) for r in rows)
    ano_i, mes_i = map(int, comp_ini.split("-"))
    ano_f, mes_f = map(int, comp_fim.split("-"))
    label_ini = f"{MESES_PT[mes_i]}/{ano_i}"
    label_fim = f"{MESES_PT[mes_f]}/{ano_f}"
    linhas = [
        f"📈 *Acumulado de {label_ini} a {label_fim}*\n",
        f"💰 Total líquido: {_brl(total)}",
        f"🗓️ Competências: {len(rows)}\n",
    ]
    for r in rows:
        ano_c, mes_c = map(int, r["competencia"].split("-"))
        linhas.append(f"  {MESES_PT[mes_c].capitalize()[:3]}/{ano_c}   {_brl(r['vlr_liquido'])}   {r['num_procedimentos']} proc.")
    return "\n".join(linhas)


def _formatar_acumulado_ano(crm: str, ano: int) -> str:
    meses = _meses_do_ano_pagamento(crm, ano)
    if not meses:
        return f"Não encontrei pagamentos recebidos em *{ano}*."
    total = sum(m["vlr_liquido"] or 0 for m in meses)
    linhas = [
        f"📈 *Recebido em {ano}*\n",
        f"💰 Total líquido: {_brl(total)}",
        f"🗓️ Meses com pagamento: {len(meses)}\n",
    ]
    for m in meses:
        label_pgto = _comp_para_mes_pagamento(m["competencia"])
        comp_label = m["competencia"][2:].replace("-", "/")  # ex: 25-10
        linhas.append(f"{label_pgto}   {_brl(m['vlr_liquido'])}   {m['num_procedimentos']} proc.  _(ref. {comp_label})_")
    return "\n".join(linhas)


def _liquido_anterior(crm: str, competencia: str):
    ano, mes = map(int, competencia.split("-"))
    comp_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
    conn = get_conn()
    row = conn.execute(
        "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?", (crm, comp_ant)
    ).fetchone()
    conn.close()
    return row["vlr_liquido"] if row else None


def _melhor_mes_dict(crm: str):
    rep = _melhor_mes(crm)
    return rep if rep else None


def _formatar_imposto_anual(crm: str, ano: int) -> str:
    meses = _meses_do_ano_pagamento(crm, ano)
    if not meses:
        return f"Não encontrei pagamentos recebidos em *{ano}*."
    total = sum(m["vlr_imposto"] or 0 for m in meses)
    linhas = [
        f"💸 *Imposto descontado em {ano}*\n",
        f"Total: *{_brl(total)}*",
        f"Meses com pagamento: {len(meses)}\n",
    ]
    for m in meses:
        label_pgto = _comp_para_mes_pagamento(m["competencia"])
        comp_label = m["competencia"][2:].replace("-", "/")
        imposto = m["vlr_imposto"] or 0
        bruto = float(m.get("vlr_bruto") or 0) if "vlr_bruto" in m else 0
        pct = f" ({imposto/bruto*100:.0f}% do bruto)" if bruto else ""
        linhas.append(f"{label_pgto}   {_brl(imposto)}{pct}  _(ref. {comp_label})_")
    linhas.append(f"\n_Imposto aplicado: 20% sobre o bruto_")
    return "\n".join(linhas)


def _montar_resposta_repasse(medico: dict, repasse: dict) -> str:
    crm = medico["crm"]
    melhor = _melhor_mes_dict(crm)
    # Acumulado do ano = ano em que ESTE repasse foi pago (mes_referencia), não a
    # competência — assim "Acumulado {ano}" bate com "quanto recebi em {ano}".
    ano_ref = int(repasse["mes_referencia"].split("-")[0])
    acumulado = _acumulado_ano(crm, ano_ref)
    liq_ant = _liquido_anterior(crm, repasse["competencia"])
    return formatar_mensagem(medico, repasse, melhor, acumulado, liq_ant)


# ---------------------------------------------------------------------------
# Consultas de procedimentos
# ---------------------------------------------------------------------------

def _procedimentos_mes(crm: str, competencia: str) -> list:
    conn = get_conn()
    rows = conn.execute("""
        SELECT tipo, data_realizacao, paciente, procedimento, convenio, vlr_repasse
        FROM procedimentos
        WHERE crm = ? AND competencia = ?
        ORDER BY data_realizacao, tipo
    """, (crm, competencia)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _buscar_paciente(crm: str, nome_parcial: str, competencia: str = None) -> list:
    conn = get_conn()
    like = f"%{nome_parcial.upper()}%"
    if competencia:
        rows = conn.execute("""
            SELECT tipo, data_realizacao, paciente, procedimento, convenio, vlr_repasse, competencia
            FROM procedimentos
            WHERE crm = ? AND paciente LIKE ? AND competencia = ?
            ORDER BY data_realizacao
        """, (crm, like, competencia)).fetchall()
    else:
        rows = conn.execute("""
            SELECT tipo, data_realizacao, paciente, procedimento, convenio, vlr_repasse, competencia
            FROM procedimentos
            WHERE crm = ? AND paciente LIKE ?
            ORDER BY competencia DESC, data_realizacao
        """, (crm, like)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Top procedimentos (F5)
# ---------------------------------------------------------------------------

def _top_procedimentos(crm: str, competencia: str, limite: int = 5) -> list:
    """
    Retorna top N procedimentos mais rentáveis do médico no período.
    Cada item: {
        'procedimento': str,
        'total_valor': float,
        'qtd': int,
        'tipo_principal': 'cirurgia' | 'consulta',
        'convenio_principal': str,
    }
    Ordenado por total_valor DESC.
    """
    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT
                p.procedimento,
                SUM(p.vlr_repasse) as total_valor,
                COUNT(*) as qtd,
                SUM(CASE WHEN p.tipo = 'cirurgia' THEN 1 ELSE 0 END) as qtd_cirurgia,
                SUM(CASE WHEN p.tipo = 'consulta' THEN 1 ELSE 0 END) as qtd_consulta,
                (
                    SELECT convenio FROM procedimentos
                    WHERE crm = p.crm AND competencia = p.competencia
                      AND procedimento = p.procedimento
                      AND convenio IS NOT NULL AND TRIM(convenio) != ''
                    GROUP BY convenio ORDER BY COUNT(*) DESC LIMIT 1
                ) as convenio_principal
            FROM procedimentos p
            WHERE p.crm = ? AND p.competencia = ?
            GROUP BY p.procedimento
            ORDER BY total_valor DESC
            LIMIT ?
        """, (crm, competencia, limite)).fetchall()

        resultado = []
        for row in rows:
            tipo_principal = "cirurgia" if row["qtd_cirurgia"] >= row["qtd_consulta"] else "consulta"
            resultado.append({
                "procedimento": row["procedimento"],
                "total_valor": row["total_valor"],
                "qtd": row["qtd"],
                "tipo_principal": tipo_principal,
                "convenio_principal": row["convenio_principal"] or "—",
            })
        return resultado
    finally:
        conn.close()


def _top_procedimentos_frequencia(crm: str, competencia: str, limite: int = 5) -> list:
    """Retorna top N procedimentos mais realizados (por quantidade), no período."""
    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT
                p.procedimento,
                COUNT(*) as qtd,
                SUM(p.vlr_repasse) as total_valor,
                SUM(CASE WHEN p.tipo = 'cirurgia' THEN 1 ELSE 0 END) as qtd_cirurgia,
                SUM(CASE WHEN p.tipo = 'consulta' THEN 1 ELSE 0 END) as qtd_consulta,
                (
                    SELECT convenio FROM procedimentos
                    WHERE crm = p.crm AND competencia = p.competencia
                      AND procedimento = p.procedimento
                      AND convenio IS NOT NULL AND TRIM(convenio) != ''
                    GROUP BY convenio ORDER BY COUNT(*) DESC LIMIT 1
                ) as convenio_principal
            FROM procedimentos p
            WHERE p.crm = ? AND p.competencia = ?
            GROUP BY p.procedimento
            ORDER BY qtd DESC
            LIMIT ?
        """, (crm, competencia, limite)).fetchall()
        resultado = []
        for row in rows:
            tipo_principal = "cirurgia" if row["qtd_cirurgia"] >= row["qtd_consulta"] else "consulta"
            resultado.append({
                "procedimento": row["procedimento"],
                "total_valor": row["total_valor"],
                "qtd": row["qtd"],
                "tipo_principal": tipo_principal,
                "convenio_principal": row["convenio_principal"] or "—",
            })
        return resultado
    finally:
        conn.close()


def _formatar_top_procedimentos_frequencia(procs: list, competencia: str) -> str:
    ano, mes = map(int, competencia.split("-"))
    mes_str = f"{MESES_PT[mes].capitalize()}/{ano}"
    if not procs:
        return f"Nenhum atendimento encontrado em *{mes_str}*."
    n = len(procs)
    header = "*Atendimento mais realizado*" if n == 1 else f"*Top {n} atendimentos mais realizados*"
    linhas = [f"🔢 {header}", f"📅 {mes_str}\n"]
    for i, p in enumerate(procs, 1):
        nome = p["procedimento"][:40] + ("..." if len(p["procedimento"]) > 40 else "")
        icon = "🔪" if p["tipo_principal"] == "cirurgia" else "🩺"
        linhas.append(f"*{i}.* {nome}")
        linhas.append(f"   🔢 {p['qtd']}x · 💰 {_brl(p['total_valor'])} · {icon} {p['tipo_principal']}")
        linhas.append(f"   Convênio: {p['convenio_principal'][:30]}\n")
    return "\n".join(linhas)


def _bruto_do_mes(crm: str, competencia: str) -> float:
    """Retorna vlr_bruto do médico na competência (0 se não existe)."""
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT vlr_bruto FROM repasses WHERE crm = ? AND competencia = ?",
            (crm, competencia)
        ).fetchone()
        return row["vlr_bruto"] if row else 0.0
    finally:
        conn.close()


def _formatar_top_procedimentos(procs: list, competencia: str, bruto_mes: float) -> str:
    """Formata lista de top procedimentos em mensagem WhatsApp."""
    ano, mes = map(int, competencia.split("-"))
    mes_str = f"{MESES_PT[mes].capitalize()}/{ano}"

    if not procs:
        return f"Nenhum atendimento encontrado em *{mes_str}*."

    n = len(procs)
    header = f"*Atendimento mais rentável*" if n == 1 else f"*Top {n} atendimentos mais rentáveis*"
    linhas = [f"💎 {header}"]
    linhas.append(f"📅 {mes_str}\n")

    for i, p in enumerate(procs, 1):
        nome = p["procedimento"][:40] + ("..." if len(p["procedimento"]) > 40 else "")
        icon = "🔪" if p["tipo_principal"] == "cirurgia" else "🩺"
        linhas.append(f"*{i}.* {nome}")
        linhas.append(f"   💰 {_brl(p['total_valor'])} · {p['qtd']}x · {icon} {p['tipo_principal']}")
        linhas.append(f"   Convênio: {p['convenio_principal'][:30]}\n")

    total_top = sum(p["total_valor"] for p in procs)
    if bruto_mes > 0:
        pct = (total_top / bruto_mes) * 100
        linhas.append(f"_Total dos top {n}: {_brl(total_top)} ({pct:.0f}% do bruto do mês)_")
    else:
        linhas.append(f"_Total dos top {n}: {_brl(total_top)}_")

    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Top procedimentos — histórico total (F5 sem filtro de mês)
# ---------------------------------------------------------------------------

def _top_procedimentos_total(crm: str, limite: int = 5) -> list:
    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT
                procedimento,
                SUM(vlr_repasse) as total_valor,
                COUNT(*) as qtd,
                SUM(CASE WHEN tipo = 'cirurgia' THEN 1 ELSE 0 END) as qtd_cirurgia,
                SUM(CASE WHEN tipo = 'consulta' THEN 1 ELSE 0 END) as qtd_consulta
            FROM procedimentos
            WHERE crm = ?
            GROUP BY procedimento
            ORDER BY total_valor DESC
            LIMIT ?
        """, (crm, limite)).fetchall()

        resultado = []
        for row in rows:
            conv_row = conn.execute("""
                SELECT convenio, COUNT(*) as c
                FROM procedimentos
                WHERE crm = ? AND procedimento = ?
                  AND convenio IS NOT NULL AND TRIM(convenio) != ''
                GROUP BY convenio
                ORDER BY c DESC
                LIMIT 1
            """, (crm, row["procedimento"])).fetchone()

            tipo_principal = "cirurgia" if row["qtd_cirurgia"] >= row["qtd_consulta"] else "consulta"
            resultado.append({
                "procedimento": row["procedimento"],
                "total_valor": row["total_valor"],
                "qtd": row["qtd"],
                "tipo_principal": tipo_principal,
                "convenio_principal": conv_row["convenio"] if conv_row else "—",
            })
        return resultado
    finally:
        conn.close()


def _formatar_top_procedimentos_total(procs: list, limite: int) -> str:
    if not procs:
        return "Nenhum atendimento encontrado no histórico."
    n = len(procs)
    header = "*Atendimento mais realizado — histórico completo*" if n == 1 else f"*Top {n} atendimentos — histórico completo*"
    linhas = [f"💎 {header}\n"]
    for i, p in enumerate(procs, 1):
        nome = p["procedimento"][:40] + ("..." if len(p["procedimento"]) > 40 else "")
        icon = "🔪" if p["tipo_principal"] == "cirurgia" else "🩺"
        linhas.append(f"*{i}.* {nome}")
        linhas.append(f"   💰 {_brl(p['total_valor'])} · {p['qtd']}x · {icon} {p['tipo_principal']}")
        linhas.append(f"   Convênio: {p['convenio_principal'][:30]}\n")
    total_top = sum(p["total_valor"] for p in procs)
    linhas.append(f"_Total dos top {n}: {_brl(total_top)}_")
    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Total de procedimentos no ano (F7)
# ---------------------------------------------------------------------------

def _procedimentos_ano_detalhado(crm: str, ano: Optional[int], tipo: Optional[str] = None) -> list:
    """Lista linha-a-linha dos procedimentos do ano (cirurgia/consulta/produtividade).
    ano=None retorna o histórico completo. Retorna lista de dicts ordenada por data."""
    conn = get_conn()
    try:
        sql = """
            SELECT competencia, tipo, data_realizacao, paciente, procedimento,
                   convenio, qtd, vlr_repasse
            FROM procedimentos
            WHERE crm = ?
        """
        params = [crm]
        if ano:
            sql += " AND competencia LIKE ?"
            params.append(f"{ano}-%")
        if tipo:
            sql += " AND tipo = ?"
            params.append(tipo)
        sql += " ORDER BY data_realizacao, paciente"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _formatar_procedimentos_ano_detalhado(procs: list, ano: Optional[int], tipo: Optional[str] = None) -> str:
    """Detalhe ano por paciente. Se for cirurgia, agrupa por paciente; se consulta, lista por mês.
    ano=None formata como histórico completo."""
    periodo = str(ano) if ano else "histórico completo"
    if not procs:
        rotulo = "atendimentos" if not tipo else (
            "cirurgias" if tipo == "cirurgia" else (
                "consultas" if tipo == "consulta" else "produtividades"))
        return f"Nenhuma(o) {rotulo} encontrada(o) em {periodo}."

    rotulo = {
        "cirurgia": "Cirurgias",
        "consulta": "Consultas",
        "produtividade": "Produtividade",
    }.get(tipo, "Atendimentos")

    total_valor = sum(p["vlr_repasse"] for p in procs)
    pacientes = set(p["paciente"] for p in procs if p["paciente"])

    linhas = [f"🏥 *{rotulo} detalhadas — {periodo}*\n"]
    linhas.append(f"Total: *{len(procs)}* item(ns) · {len(pacientes)} paciente(s) · *{_brl(total_valor)}*")
    linhas.append("_As datas são de realização — o faturamento (competência) pode cair em mês posterior._\n")

    # Agrupa por paciente (cirurgia) ou por mês (consulta/produtividade)
    if tipo == "cirurgia" or (not tipo and len(pacientes) <= 25):
        from collections import defaultdict
        por_pac = defaultdict(list)
        for p in procs:
            por_pac[p["paciente"] or "(sem identificação)"].append(p)
        for pac, lista in por_pac.items():
            subtotal = sum(p["vlr_repasse"] for p in lista)
            data_str = lista[0]["data_realizacao"] or "—"
            conv = lista[0]["convenio"] or "—"
            linhas.append(f"\n👤 *{pac.title()}* — {conv}")
            linhas.append(f"   Realizado: {data_str}")
            for p in lista:
                proc_curto = (p["procedimento"] or "")[:55]
                linhas.append(f"   • {proc_curto} — {_brl(p['vlr_repasse'])}")
            if len(lista) > 1:
                linhas.append(f"   _Subtotal: {_brl(subtotal)}_")
    else:
        # Agrupa por mês (resumido). No histórico completo (ano=None) com muitos
        # itens, mostra só o subtotal mensal — senão a mensagem fica quilométrica.
        from collections import defaultdict
        por_mes = defaultdict(list)
        for p in procs:
            por_mes[p["competencia"]].append(p)
        so_subtotais = ano is None and len(procs) > 60
        for comp, lista in sorted(por_mes.items()):
            ano_c, mes_c = comp.split("-")
            subtotal = sum(p["vlr_repasse"] for p in lista)
            linhas.append(f"\n📅 *{MESES_PT[int(mes_c)].capitalize()}/{ano_c}* — {len(lista)} item(ns) · {_brl(subtotal)}")
            if so_subtotais:
                continue
            for p in lista[:8]:
                pac = (p["paciente"] or "—")[:30]
                proc_curto = (p["procedimento"] or "")[:35]
                linhas.append(f"   • {pac:30} | {proc_curto} | {_brl(p['vlr_repasse'])}")
            if len(lista) > 8:
                linhas.append(f"   _...e mais {len(lista) - 8} itens_")
        if so_subtotais:
            linhas.append("\n_Pra ver o detalhe de um mês, peça: \"procedimentos de <mês>\"._")
    return "\n".join(linhas)


def _procedimentos_ano(crm: str, ano: int) -> dict:
    """
    Retorna estatísticas de procedimentos do médico no ano.
    {
        'total': int,
        'cirurgias': int,
        'consultas': int,
        'meses_com_dados': int,
        'mes_mais_forte': str | None,   # YYYY-MM
        'qtd_mes_mais_forte': int,
    }
    """
    conn = get_conn()
    try:
        row = conn.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN tipo = 'cirurgia' THEN 1 ELSE 0 END) as cirurgias,
                SUM(CASE WHEN tipo = 'consulta' THEN 1 ELSE 0 END) as consultas,
                SUM(CASE WHEN tipo = 'produtividade' THEN 1 ELSE 0 END) as produtividade,
                COUNT(DISTINCT competencia) as meses_com_dados
            FROM procedimentos
            WHERE crm = ? AND competencia LIKE ?
        """, (crm, f"{ano}-%")).fetchone()

        melhor = conn.execute("""
            SELECT competencia, COUNT(*) as qtd
            FROM procedimentos
            WHERE crm = ? AND competencia LIKE ?
            GROUP BY competencia
            ORDER BY qtd DESC
            LIMIT 1
        """, (crm, f"{ano}-%")).fetchone()

        meses = conn.execute("""
            SELECT competencia,
                   COUNT(*) as total,
                   SUM(CASE WHEN tipo = 'cirurgia' THEN 1 ELSE 0 END) as cirurgias,
                   SUM(CASE WHEN tipo = 'consulta' THEN 1 ELSE 0 END) as consultas,
                   SUM(CASE WHEN tipo = 'produtividade' THEN 1 ELSE 0 END) as produtividade
            FROM procedimentos
            WHERE crm = ? AND competencia LIKE ?
            GROUP BY competencia
            ORDER BY competencia
        """, (crm, f"{ano}-%")).fetchall()

        return {
            "total": row["total"] or 0,
            "cirurgias": row["cirurgias"] or 0,
            "consultas": row["consultas"] or 0,
            "produtividade": row["produtividade"] or 0,
            "meses_com_dados": row["meses_com_dados"] or 0,
            "mes_mais_forte": melhor["competencia"] if melhor else None,
            "qtd_mes_mais_forte": melhor["qtd"] if melhor else 0,
            "por_mes": [dict(m) for m in meses],
        }
    finally:
        conn.close()


def _formatar_procedimentos_ano(dados: dict, ano: int, tipo: str = None) -> str:
    """Formata estatísticas anuais de procedimentos em mensagem WhatsApp."""
    if dados["total"] == 0:
        return f"Nenhum atendimento encontrado em *{ano}*."

    sugestao_detalhe = (
        f"\n_💡 Quer ver paciente por paciente? Peça: \"detalha as {tipo}s de {ano}\"._"
        if tipo in ("cirurgia", "consulta") else
        f"\n_💡 Quer detalhamento? Peça: \"detalha as cirurgias de {ano}\" ou \"lista os pacientes de {ano}\"._"
    )

    # Se o usuário perguntou especificamente por cirurgias ou consultas, destaca esse número
    if tipo == "cirurgia":
        icon = "🔪"
        qtd = dados["cirurgias"]
        label = "cirurgias"
        linhas = [f"{icon} *{qtd} {label} em {ano}*\n"]
        linhas.append(f"Total geral no período: {dados['total']} atendimentos")
        linhas.append(f"  🔪 Cirurgias: {dados['cirurgias']}")
        linhas.append(f"  🩺 Consultas: {dados['consultas']}")
        linhas.append(sugestao_detalhe)
        return "\n".join(linhas)

    if tipo == "consulta":
        icon = "🩺"
        qtd = dados["consultas"]
        label = "consultas"
        linhas = [f"{icon} *{qtd} {label} em {ano}*\n"]
        linhas.append(f"Total geral no período: {dados['total']} atendimentos")
        linhas.append(f"  🔪 Cirurgias: {dados['cirurgias']}")
        linhas.append(f"  🩺 Consultas: {dados['consultas']}")
        linhas.append(sugestao_detalhe)
        return "\n".join(linhas)

    media = dados["total"] / dados["meses_com_dados"] if dados["meses_com_dados"] > 0 else 0

    linhas = [f"📊 *Seu ano em atendimentos — {ano}*\n"]
    linhas.append(f"Total: *{dados['total']} atendimentos*")
    linhas.append(f"  🔪 Cirurgias: {dados['cirurgias']}")
    linhas.append(f"  🩺 Consultas: {dados['consultas']}")
    if dados.get("produtividade"):
        linhas.append(f"  💰 Produtividade MR: {dados['produtividade']}")
    linhas.append("")
    linhas.append(f"Média mensal (meses ativos): ~{media:.0f} atendimentos")

    if dados["mes_mais_forte"]:
        m_ano, m_mes = map(int, dados["mes_mais_forte"].split("-"))
        mes_str = f"{MESES_PT[m_mes].capitalize()}/{m_ano}"
        linhas.append(f"Mês mais forte: {mes_str} ({dados['qtd_mes_mais_forte']} atendimentos)")

    por_mes = dados.get("por_mes", [])
    if len(por_mes) > 1:
        linhas.append("\n📅 *Por mês:*")
        for m in por_mes:
            m_ano, m_mes = map(int, m["competencia"].split("-"))
            abrev = MESES_PT[m_mes][:3].capitalize()
            partes = [f"{m['cirurgias']} cir", f"{m['consultas']} cons"]
            if m.get("produtividade"):
                partes.append(f"{m['produtividade']} prod")
            linhas.append(f"  {abrev}/{m_ano} — {m['total']} ({' · '.join(partes)})")

    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Total de procedimentos — histórico total (F7 sem filtro de ano)
# ---------------------------------------------------------------------------

def _procedimentos_total(crm: str) -> dict:
    conn = get_conn()
    try:
        row = conn.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN tipo = 'cirurgia' THEN 1 ELSE 0 END) as cirurgias,
                SUM(CASE WHEN tipo = 'consulta' THEN 1 ELSE 0 END) as consultas,
                SUM(CASE WHEN tipo = 'produtividade' THEN 1 ELSE 0 END) as produtividade,
                COUNT(DISTINCT competencia) as meses_com_dados
            FROM procedimentos WHERE crm = ?
        """, (crm,)).fetchone()

        melhor = conn.execute("""
            SELECT competencia, COUNT(*) as qtd
            FROM procedimentos WHERE crm = ?
            GROUP BY competencia ORDER BY qtd DESC LIMIT 1
        """, (crm,)).fetchone()

        return {
            "total": row["total"] or 0,
            "cirurgias": row["cirurgias"] or 0,
            "consultas": row["consultas"] or 0,
            "produtividade": row["produtividade"] or 0,
            "meses_com_dados": row["meses_com_dados"] or 0,
            "mes_mais_forte": melhor["competencia"] if melhor else None,
            "qtd_mes_mais_forte": melhor["qtd"] if melhor else 0,
        }
    finally:
        conn.close()


def _formatar_procedimentos_total(dados: dict) -> str:
    if dados["total"] == 0:
        return "Nenhum atendimento encontrado no histórico."
    media = dados["total"] / dados["meses_com_dados"] if dados["meses_com_dados"] > 0 else 0
    linhas = ["📊 *Atendimentos — histórico completo*\n"]
    linhas.append(f"Total: *{dados['total']} atendimentos*")
    linhas.append(f"  🔪 Cirurgias: {dados['cirurgias']}")
    linhas.append(f"  🩺 Consultas: {dados['consultas']}")
    if dados.get("produtividade"):
        linhas.append(f"  💰 Produtividade MR: {dados['produtividade']}")
    linhas.append("")
    linhas.append(f"Média mensal (meses ativos): ~{media:.0f} atendimentos")
    if dados["mes_mais_forte"]:
        m_ano, m_mes = map(int, dados["mes_mais_forte"].split("-"))
        mes_str = f"{MESES_PT[m_mes].capitalize()}/{m_ano}"
        linhas.append(f"Mês mais forte: {mes_str} ({dados['qtd_mes_mais_forte']} atendimentos)")
    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Top convênios (F4)
# ---------------------------------------------------------------------------

def _top_convenios(crm: str, competencia: str, ascendente: bool = False) -> list:
    """
    Retorna convênios ordenados por valor pago ao médico no período.
    ascendente=True retorna os menos rentáveis primeiro.
    Cada item: {'convenio': str, 'total_valor': float, 'qtd': int}
    """
    ordem = "ASC" if ascendente else "DESC"  # booleano → só 2 valores possíveis
    assert ordem in ("ASC", "DESC")  # guarda explícita — ORDER BY não aceita parâmetros ?
    conn = get_conn()
    try:
        rows = conn.execute(f"""
            SELECT
                convenio,
                SUM(vlr_repasse) as total_valor,
                COUNT(*) as qtd
            FROM procedimentos
            WHERE crm = ? AND competencia = ?
              AND convenio IS NOT NULL AND TRIM(convenio) != ''
              AND LOWER(TRIM(convenio)) != 'nan'
            GROUP BY convenio
            ORDER BY total_valor {ordem}
        """, (crm, competencia)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _top_convenios_historico(crm: str, ascendente: bool = False, ano: Optional[int] = None) -> list:
    """Retorna convenios agregados em todos os meses (histórico completo),
    ou filtrados por ano de competência quando `ano` é informado.
    Convênio vazio/'nan' (NaN do pandas em imports antigos) fica de fora do ranking."""
    ordem = "ASC" if ascendente else "DESC"
    assert ordem in ("ASC", "DESC")
    conn = get_conn()
    try:
        sql = f"""
            SELECT
                convenio,
                SUM(vlr_repasse) as total_valor,
                COUNT(*) as qtd
            FROM procedimentos
            WHERE crm = ?
              AND convenio IS NOT NULL AND TRIM(convenio) != ''
              AND LOWER(TRIM(convenio)) != 'nan'
        """
        params = [crm]
        if ano:
            sql += " AND competencia LIKE ?"
            params.append(f"{ano}-%")
        sql += f" GROUP BY convenio ORDER BY total_valor {ordem}"
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _formatar_convenios(convs: list, competencia: str, titulo: str = "Convênios que mais pagaram") -> str:
    """Formata lista de convênios em mensagem WhatsApp."""
    ano, mes = map(int, competencia.split("-"))
    mes_str = f"{MESES_PT[mes].capitalize()}/{ano}"

    if not convs:
        return f"Nenhum procedimento encontrado em *{mes_str}*."

    total_geral = sum(c["total_valor"] for c in convs)
    total_procs = sum(c["qtd"] for c in convs)

    linhas = [f"🏥 *{titulo}*"]
    linhas.append(f"📅 {mes_str}\n")

    for i, c in enumerate(convs, 1):
        nome = c["convenio"][:35]
        pct = (c["total_valor"] / total_geral * 100) if total_geral > 0 else 0
        linhas.append(
            f"{i}. {nome} — {_brl(c['total_valor'])} ({pct:.0f}%) · {c['qtd']} atendimento{'s' if c['qtd'] != 1 else ''}"
        )

    linhas.append(f"\n_Total: {_brl(total_geral)} em {total_procs} atendimentos_")
    return "\n".join(linhas)


def _formatar_convenios_historico(convs: list, titulo: str = "Convênios que mais pagaram", ano: Optional[int] = None) -> str:
    """Formata convenios históricos (sem filtro de mês) ou de um ano."""
    periodo = str(ano) if ano else "Histórico geral"
    if not convs:
        return f"Nenhum convênio encontrado em {periodo.lower()}."

    total_geral = sum(c["total_valor"] for c in convs)
    total_procs = sum(c["qtd"] for c in convs)

    linhas = [f"🏥 *{titulo} — {periodo}*\n"]

    for i, c in enumerate(convs, 1):
        nome = c["convenio"][:35]
        pct = (c["total_valor"] / total_geral * 100) if total_geral > 0 else 0
        linhas.append(
            f"{i}. {nome} — {_brl(c['total_valor'])} ({pct:.0f}%) · {c['qtd']} proc."
        )

    linhas.append(f"\n_Total geral: {_brl(total_geral)} em {total_procs} procedimentos_")
    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Acumulado histórico (Feature C)
# ---------------------------------------------------------------------------

def _acumulado_historico(crm: str) -> dict:
    conn = get_conn()
    row = conn.execute("""
        SELECT
            SUM(vlr_liquido)    as total,
            COUNT(*)            as num_meses,
            MIN(competencia)    as mes_ini,
            MAX(competencia)    as mes_fim
        FROM repasses WHERE crm = ?
    """, (crm,)).fetchone()
    conn.close()
    return dict(row) if row and row["total"] else {}


def _formatar_acumulado_historico(crm: str) -> str:
    dados = _acumulado_historico(crm)
    if not dados:
        return "Não encontrei repasses registrados para você ainda. 🤔"

    def label(mr):
        ano, mm = mr.split("-")
        return f"{MESES_PT[int(mm)].capitalize()}/{ano}"

    total   = dados["total"]
    n_meses = dados["num_meses"]
    media   = total / n_meses if n_meses else 0
    periodo = f"{label(dados['mes_ini'])} → {label(dados['mes_fim'])}"

    return "\n".join([
        "📈 *Acumulado histórico completo*\n",
        f"💰 Total líquido:    {_brl(total)}",
        f"📅 Período:          {periodo}",
        f"🗓️ Meses com dados:  {n_meses}",
        f"📊 Média por mês:    {_brl(media)}",
    ])


# ---------------------------------------------------------------------------
# Meses com glosa
# ---------------------------------------------------------------------------

def _meses_com_glosa(crm: str, ano: int = None) -> list:
    conn = get_conn()
    if ano:
        # "glosas em {ano}" = glosas nos repasses RECEBIDOS no ano (ano de pagamento),
        # pra bater com imposto/líquido anuais. Ver _comp_range_ano_pagamento.
        comp_ini, comp_fim = _comp_range_ano_pagamento(ano)
        rows = conn.execute(
            "SELECT competencia, vlr_glosa, vlr_bruto FROM repasses "
            "WHERE crm = ? AND vlr_glosa > 0 AND competencia >= ? AND competencia <= ? "
            "ORDER BY competencia DESC",
            (crm, comp_ini, comp_fim)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT competencia, vlr_glosa, vlr_bruto FROM repasses "
            "WHERE crm = ? AND vlr_glosa > 0 ORDER BY competencia DESC",
            (crm,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _formatar_meses_glosa(meses: list) -> str:
    total = sum(m["vlr_glosa"] for m in meses)
    linhas = [f"⚠️ *Meses com glosa*\n"]
    for m in meses:
        ano, mm = m["competencia"].split("-")
        pct = (m["vlr_glosa"] / m["vlr_bruto"] * 100) if m["vlr_bruto"] else 0
        linhas.append(
            f"  📅 {MESES_PT[int(mm)].capitalize()[:3]}/{ano} — "
            f"*{_brl(m['vlr_glosa'])}* ({pct:.1f}% do bruto)"
        )
    linhas.append(f"\n💸 *Total glosado: {_brl(total)}*")
    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Glosas detalhadas por procedimento
# ---------------------------------------------------------------------------

def _glosas_detalhadas(crm: str, competencia: Optional[str] = None) -> list:
    conn = get_conn()
    if competencia:
        rows = conn.execute(
            "SELECT * FROM glosas WHERE crm = ? AND competencia = ? ORDER BY vlr_desconto DESC",
            (crm, competencia)
        ).fetchall()
    else:
        # Última competência com glosa
        last = conn.execute(
            "SELECT competencia FROM glosas WHERE crm = ? ORDER BY competencia DESC LIMIT 1",
            (crm,)
        ).fetchone()
        if not last:
            conn.close()
            return []
        rows = conn.execute(
            "SELECT * FROM glosas WHERE crm = ? AND competencia = ? ORDER BY vlr_desconto DESC",
            (crm, last["competencia"])
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _formatar_glosas_detalhadas(glosas: list) -> str:
    if not glosas:
        return "Nenhuma glosa detalhada encontrada."
    competencia = glosas[0]["competencia"]
    ano, mm = competencia.split("-")
    total = sum(g["vlr_desconto"] for g in glosas)
    linhas = [f"⚠️ *Glosas em {MESES_PT[int(mm)].capitalize()}/{ano}* — {len(glosas)} item(ns)\n"]
    for g in glosas:
        motivo = g["motivo"] or ""   # motivo é nullable no schema (achado 5, 2026-07)
        motivo_curto = motivo.split(" ", 1)[1] if " " in motivo else (motivo or "—")
        paciente_curto = g["paciente"].split()[0].capitalize() if g["paciente"] else "—"
        linhas.append(
            f"  🔸 {g['procedimento'][:45]}\n"
            f"     Paciente: {paciente_curto} · {g['convenio']}\n"
            f"     Motivo: _{motivo_curto}_\n"
            f"     Desconto: *{_brl(g['vlr_desconto'])}*"
        )
    linhas.append(f"\n💸 *Total glosado: {_brl(total)}*")
    return "\n".join(linhas)


def _dicas_glosas_detalhadas(glosas: list) -> str:
    if not glosas:
        return ""
    motivos = {}
    for g in glosas:
        motivos[g["motivo"]] = motivos.get(g["motivo"], 0) + 1
    motivo_freq = max(motivos, key=motivos.get)
    return f"O motivo mais frequente foi: _{motivo_freq}_"


# ---------------------------------------------------------------------------
# Comparação entre dois meses (F8)
# ---------------------------------------------------------------------------

def _repasse_por_mes_referencia(crm: str, mes_ref: str):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM repasses WHERE crm = ? AND mes_referencia = ?",
        (crm, mes_ref)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def _resolver_mes_ref(crm: str, mes_ref: str):
    """Busca por mes_ref; se não encontrar, tenta o mesmo mês no ano anterior."""
    rep = _repasse_por_mes_referencia(crm, mes_ref)
    if rep:
        return rep, mes_ref
    ano, mm = mes_ref.split("-")
    fallback = f"{int(ano)-1}-{mm}"
    rep = _repasse_por_mes_referencia(crm, fallback)
    return (rep, fallback) if rep else (None, mes_ref)


def _formatar_comparacao(crm: str, mes_a: str, mes_b: str) -> str:
    rep_a, mes_a = _resolver_mes_ref(crm, mes_a)
    rep_b, mes_b = _resolver_mes_ref(crm, mes_b)

    def label(mr):
        ano, mm = mr.split("-")
        return f"{MESES_PT[int(mm)].capitalize()}/{ano}"

    la, lb = label(mes_a), label(mes_b)

    if not rep_a and not rep_b:
        return f"Não encontrei dados para *{la}* nem *{lb}*."
    if not rep_a:
        return f"Não encontrei dados para *{la}*."
    if not rep_b:
        return f"Não encontrei dados para *{lb}*."

    liq_a, liq_b = rep_a["vlr_liquido"], rep_b["vlr_liquido"]
    var_str = f"{((liq_b - liq_a) / abs(liq_a) * 100):+.1f}%" if liq_a else "—"
    seta = "▲" if liq_b >= liq_a else "▼"
    icon_a = "🏆" if liq_a >= liq_b else "📊"
    icon_b = "🏆" if liq_b > liq_a else "📊"
    melhor = la if liq_a >= liq_b else lb

    return "\n".join([
        f"📊 *{la} × {lb}*\n",
        f"{icon_a} *{la}*",
        f"   Líquido:       {_brl(liq_a)}",
        f"   Bruto:         {_brl(rep_a['vlr_bruto'])}",
        f"   Procedimentos: {rep_a['num_procedimentos']}\n",
        f"{icon_b} *{lb}*",
        f"   Líquido:       {_brl(liq_b)}",
        f"   Bruto:         {_brl(rep_b['vlr_bruto'])}",
        f"   Procedimentos: {rep_b['num_procedimentos']}\n",
        f"Variação no líquido: *{seta} {var_str}*",
        f"🏆 *{melhor}* foi mais forte dos dois.",
    ])


# ---------------------------------------------------------------------------
# Perfil completo do paciente (Feature E)
# ---------------------------------------------------------------------------

def _formatar_perfil_paciente(resultados: list, nome_parcial: str) -> str:
    nomes_unicos = sorted(set(r["paciente"] for r in resultados if r["paciente"]))

    if len(nomes_unicos) > 1:
        lista = "\n".join(f"  • {n.title()}" for n in nomes_unicos[:10])
        return (
            f"Encontrei mais de um paciente com esse nome:\n\n"
            f"{lista}\n\n"
            f"Qual deles? Tente com o nome mais completo."
        )

    nome_exato = nomes_unicos[0] if nomes_unicos else nome_parcial.upper()
    total = sum(r["vlr_repasse"] for r in resultados)
    visitas = len(set(r["data_realizacao"] for r in resultados if r["data_realizacao"]))
    n_procs = len(resultados)

    linhas = [
        f"🔍 *{nome_exato.title()}*\n",
        f"📋 {n_procs} atendimento{'s' if n_procs != 1 else ''} · {visitas} visita{'s' if visitas != 1 else ''}",
        f"💰 Total recebido: {_brl(total)}\n",
    ]

    for p in resultados:
        data = p["data_realizacao"] or ""
        if data:
            partes = data.split("-")
            data = f"{partes[2]}/{partes[1]}"
        icon = "🔪" if p["tipo"] == "cirurgia" else "💰" if p["tipo"] == "produtividade" else "🩺"
        proc = p["procedimento"][:38] + ("…" if len(p["procedimento"]) > 38 else "")
        conv = (p["convenio"] or "—")[:25]
        linhas.append(f"{icon} {data} — {proc}")
        linhas.append(f"   {conv} · {_brl(p['vlr_repasse'])}")

    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Respostas por intent
# ---------------------------------------------------------------------------

def resposta_boas_vindas(nome: str, crm: str = None, sexo: str = "M") -> str:
    nome_curto = nome.title()
    if crm:
        rep = _ultimo_repasse(crm)
        if rep:
            ano, mes = map(int, rep["competencia"].split("-"))
            mes_str = f"{MESES_PT[mes]}/{ano}"
            liq = _brl(rep["vlr_liquido"])
            return (
                f"Olá, {_trat(sexo)} {nome_curto}! 👋\n\n"
                f"Seu último repasse disponível é da competência *{mes_str}* — {liq} líquido.\n"
                f"Mês de pagamento de referência: {rep['mes_referencia']}.\n\n"
                f"O que deseja consultar?"
            )
    return (
        f"Olá, {_trat(sexo)} {nome_curto}! 👋\n\n"
        f"Sou o assistente financeiro da *Clínica Exemplo*.\n\n"
        f"Posso te ajudar com:\n"
        f"  📊 Repasse do último mês\n"
        f"  📅 Repasse de um mês específico\n"
        f"  🥇 Seu melhor mês histórico\n"
        f"  📈 Acumulado do ano\n\n"
        f"Como posso te ajudar?"
    )


def resposta_ajuda() -> str:
    return (
        'Posso consultar seus repasses e procedimentos. Exemplos:\n'
        '\n'
        '• Repasse: "qual meu último repasse?"\n'
        '• Histórico: "quanto acumulei em 2026?"\n'
        '• Pacientes por código: "quem fez o código 30717027 em maio de 2026?"\n'
        '• Faturamento por código: "quanto faturei com o código 30717027 em maio de 2026?"\n'
        '• Convênio: acrescente "pelo convênio" e o nome completo à consulta por código.\n'
        '• Comparação por código: após consultar um mês, peça "compare com o mês anterior".\n'
        '• Análise: "explique meu repasse" ou "por que recebi menos?"\n'
        '• Glosas: "o que foi glosado?"\n'
        '\n'
        'Nas consultas por código, o período é a data de realização; o faturamento é anterior a impostos, rateio e glosas. Confira a competência e o mês de pagamento nos repasses.\n'
        '\n'
        'Depois de consultar um código, você pode pedir "mais", "e o total?" ou "e em abril?". Use "todos os convênios" para retirar esse filtro.\n'
        '\n'
        'Comandos: /menu, /falar com gestão e /parar (sair dos disparos automáticos).'
    )


def resposta_nao_cadastrado(telefone: str) -> str:
    if NUMERO_GESTAO:
        return (
            f"Olá! 👋\n\n"
            f"Seu número ainda não está cadastrado no sistema da clínica.\n\n"
            f"Entre em contato com a gestão para solicitar o acesso:\n"
            f"📞 {NUMERO_GESTAO}"
        )
    return (
        f"Olá! 👋\n\n"
        f"Seu número ainda não está cadastrado no sistema da clínica.\n"
        f"Entre em contato com a gestão para solicitar o acesso."
    )


def processar(telefone: str, intent: dict, estado: str, texto_original: str = "", historico: list = None, falhas: int = 0) -> str:
    """Processa a intenção e retorna o texto da resposta."""

    medico = _medico_por_telefone(telefone)
    if not medico:
        return resposta_nao_cadastrado(telefone)

    if intent.get('intent') == 'link_painel':
        return 'Seu painel está em https://fluxboard.example.com/medico . Entre com seu acesso; o painel mostra somente os dados permitidos para sua conta.'
    if intent.get('intent') == 'consulta_exploratoria_invalida':
        return 'Não consigo aplicar todos os critérios dessa consulta. Informe o ranking e um mês ou ano, sem filtros adicionais; não vou substituir por outro resultado.'
    if intent.get('intent') in ('top_procedimentos', 'ranking_codigos') or (intent.get('intent') == 'top_convenios' and intent.get('_escopo_resolvido')):
        from bot.ranking_consulta import responder as responder_ranking
        conn = get_conn()
        try:
            return responder_ranking(conn, medico['crm'], intent)
        finally:
            conn.close()

    if intent.get("intent") in ("pacientes_por_codigo", "faturamento_por_codigo"):
        from bot.procedimento_codigo import responder_codigo, responder_faturamento_codigo
        conn = get_conn()
        try:
            responder_fn = responder_faturamento_codigo if intent["intent"] == "faturamento_por_codigo" else responder_codigo
            return responder_fn(conn, medico["crm"], intent)
        finally:
            conn.close()

    if intent.get("intent") == "dialogo_semantico":
        from bot.dialogo_semantico import responder_dialogo
        conn = get_conn()
        try:
            return responder_dialogo(conn, medico["crm"], intent)
        finally:
            conn.close()

    if intent.get("intent") == "analise_repasse":
        from bot.analise_repasse import responder_analise
        conn = get_conn()
        try:
            return responder_analise(conn, medico["crm"], intent)
        finally:
            conn.close()

    if intent.get("intent") == "falha_tecnica":
        return (
            "Estou com uma indisponibilidade temporária para interpretar sua pergunta. "
            "Por favor, tente novamente em instantes."
        )

    if intent.get('intent') == 'apoio_conversa':
        from bot.apoio_conversa import esclarecer
        from bot.estado import get_contexto
        return esclarecer(get_contexto(telefone), intent.get('motivo'), falhas)

    if intent.get('intent') == 'confirmacao_breve':
        return 'Certo.'
    if intent.get('intent') == 'encerramento':
        return 'Por nada. Até mais!'
    if intent.get('intent') == 'esclarecimento_financeiro':
        from bot.esclarecimentos import responder as responder_esclarecimento
        conn = get_conn()
        try:
            return responder_esclarecimento(conn, medico['crm'], intent)
        finally:
            conn.close()

    if intent.get('intent') in ('desconhecido', 'fallback_menu'):
        livre = intent.get('resposta_direta') or ''
        if livre == 'Só tenho acesso aos seus próprios dados. Não consigo consultar informações de outros médicos.':
            return livre
        from bot.estado import get_contexto
        return _repair_contextual(texto_original, medico['nome'], falhas=falhas, contexto=get_contexto(telefone))

    # Resposta direta (casual, agradecimento, etc.) — só para médicos cadastrados
    if intent.get("resposta_direta"):
        # Texto livre não pode afirmar valores, datas nem recebimentos financeiros.
        livre = intent['resposta_direta']
        from bot.procedimento_codigo import _norm
        financeiro = re.search(r'\d|R\$|%|\b(?:recebeu|recebido|recebidos|pagou|pago|pagos|credito|competencia|pagamento|janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)\b', _norm(livre))
        casual = intent.get('intent') in ('saudacao', 'desconhecido', 'resposta_direta', 'frustracao', 'sou_ia')
        if casual and not financeiro:
            return _fix_terminologia(livre)
        if intent.get('intent') in ('previsao_pagamento','desconhecido','resposta_direta'):
            from bot.esclarecimentos import SEM_BAIXAS
            return SEM_BAIXAS

    nome = medico["nome"]
    crm  = medico["crm"]
    sexo = (medico["sexo"] if "sexo" in medico.keys() else "M") if hasattr(medico, "keys") else medico.get("sexo", "M")
    try:
        notas = medico["notas"] if "notas" in medico.keys() else None
    except (KeyError, TypeError):
        notas = None
    intt = intent.get("intent", "desconhecido")

    # estado "novo" = 1º contato ou >24h parado. Dá boas-vindas só quando a
    # mensagem NÃO é uma pergunta acionável — antes, qualquer pergunta feita após
    # 24h era engolida pelo menu em vez de respondida (achado 3, 2026-07).
    if intt == "saudacao" or (estado == "novo" and intt in ("fallback_menu", "desconhecido")):
        return resposta_boas_vindas(nome, crm, sexo=sexo)

    if intt == "ajuda":
        return resposta_ajuda()

    if intt == "cancelar_consulta":
        return "Cancelei esta consulta. Seu cadastro e os relatórios automáticos continuam ativos. Pode começar outra pergunta."

    if intt == "opt_out":
        conn = get_conn()
        conn.execute("UPDATE medicos SET ativo = 0 WHERE crm = ?", (crm,))
        conn.commit()
        conn.close()
        return (
            f"Entendido, {_trat(sexo)} {nome.title()}.\n\n"
            f"Você foi removido(a) dos disparos automáticos da Olívia. "
            f"Não vou mais te enviar relatórios mensais.\n\n"
            f"Se mudar de ideia, é só falar com a gestão da clínica."
            + (f"\n📞 {os.environ.get('NUMERO_GESTAO', '')}" if os.environ.get('NUMERO_GESTAO') else "")
        )

    if intt == "frustracao":
        gestao = os.environ.get("NUMERO_GESTAO", "")
        enviado = False
        # Notifica admin com transcript
        try:
            from bot.estado import get_historico as _gh
            ultimas = _gh(telefone, n=4)
            if gestao and ultimas:
                import requests as _rq
                resumo = "\n".join(
                    f"  [{m.get('role','?')}] {(m.get('content') or '')[:140]}"
                    for m in ultimas[-4:]
                )
                aviso = (
                    f"⚠️ *Médico demonstrando frustração*\n"
                    f"Médico(a): {nome} (CRM {crm})\n"
                    f"Telefone: {telefone}\n\n"
                    f"_Últimos turnos:_\n{resumo}\n\n"
                    f"Vale dar um retorno proativo."
                )
                retorno = _rq.post(
                    f"{os.environ.get('EVOLUTION_URL','')}/message/sendText/{os.environ.get('EVOLUTION_INSTANCE','')}",
                    headers={"apikey": os.environ.get("EVOLUTION_APIKEY","")},
                    json={"number": gestao, "text": aviso},
                    timeout=8,
                )
                retorno.raise_for_status()
                enviado = True
        except Exception:
            pass

        return (
            f"Desculpa pela confusão, {_trat(sexo)} {nome.title()}. 🙏\n\n"
            + ("Enviei um aviso à equipe da clínica para solicitar conferência."
               if enviado else "Não consegui confirmar o envio de um aviso à gestão.")
            + (f"\n📞 Se preferir falar agora: *{gestao}*" if gestao else "")
        )

    if intt == "sou_ia":
        return (
            f"Sim, sou uma *assistente virtual* (IA), treinada pela equipe da clínica "
            f"e operando sob supervisão da gestão da clínica. 🤖\n\n"
            f"Eu cuido dos relatórios de repasse e respondo perguntas sobre seus dados financeiros 24h por dia. "
            f"Pra coisas além disso (RH, contracheque, assuntos pessoais), é só pedir "
            f"*\"falar com gestão\"* que te passo pra equipe humana da Clínica Exemplo."
        )

    if intt == "escalacao_humana":
        gestao = os.environ.get("NUMERO_GESTAO", "")
        enviado = False
        try:
            if gestao:
                from bot.estado import get_historico as _gh
                import requests as _rq
                ultimas = _gh(telefone, n=4)
                resumo = "\n".join(
                    f"  [{m.get('role','?')}] {(m.get('content') or '')[:140]}"
                    for m in ultimas[-4:]
                ) or "Sem histórico recente."
                aviso = (
                    f"Atendimento solicitado\nMédico(a): {nome} (CRM {crm})\n"
                    f"Telefone: {telefone}\n\nÚltimos turnos:\n{resumo}"
                )
                retorno = _rq.post(
                    f"{os.environ.get('EVOLUTION_URL','')}/message/sendText/{os.environ.get('EVOLUTION_INSTANCE','')}",
                    headers={"apikey": os.environ.get("EVOLUTION_APIKEY", "")},
                    json={"number": gestao, "text": aviso}, timeout=8,
                )
                retorno.raise_for_status()
                enviado = True
        except Exception:
            enviado = False
        if enviado:
            return (f"{_trat(sexo)} {nome.title()}, enviei sua solicitação à gestão da clínica.\n"
                    f"Contato da gestão: {gestao}")
        if gestao:
            return ("Não consegui confirmar o envio da solicitação à gestão.\n"
                    f"Você pode falar diretamente pelo contato: {gestao}")
        return "O contato da gestão não está configurado aqui. Procure o administrativo da clínica para solicitar atendimento."

    if intt == "previsao_pagamento":
        # Pagamento cai até o dia 10, sempre 3 meses após a competência (mês da
        # produção). Ex.: produção de maio → pagamento até 10/agosto.
        # ⚠️ Não escrever "mês subsequente" — contradiz o exemplo e já confundiu
        # médico em produção (conversa 2026-08-09).
        from datetime import datetime as _dt
        hoje = _dt.now()
        prox_ano, prox_mes = hoje.year, hoje.month + 1
        if prox_mes > 12:
            prox_mes = 1; prox_ano += 1
        # Competência paga no próximo mês = próximo mês - 3
        total_meses = prox_ano * 12 + prox_mes - 1 - 3
        ano_c, mes_c = total_meses // 12, (total_meses % 12) + 1
        texto = (
            f"📅 *Ciclo de pagamentos da clínica*\n"
            f"\n"
            f"O repasse é pago *até o dia 10, sempre 3 meses após a competência* "
            f"(o mês em que você realizou os atendimentos).\n"
            f"Ex.: produção de maio → pagamento até 10/agosto.\n"
            f"\n"
            f"• Próximo pagamento: *até 10/{MESES_PT[prox_mes].capitalize()}/{prox_ano}*\n"
            f"  ↳ refere-se à competência *{MESES_PT[mes_c].capitalize()}/{ano_c}*\n"
        )
        # Personaliza com o último repasse fechado do médico
        ult = _ultimo_repasse(crm)
        if ult:
            u_ano, u_mes = map(int, ult["competencia"].split("-"))
            pg_total = u_ano * 12 + (u_mes - 1) + 3
            pg_ano, pg_mes = pg_total // 12, (pg_total % 12) + 1
            texto += (
                f"\n💰 Seu último repasse fechado é da competência "
                f"*{MESES_PT[u_mes].capitalize()}/{u_ano}* — pago até "
                f"*10/{MESES_PT[pg_mes].capitalize()}/{pg_ano}*.\n"
            )
        comp_prox = f"{ano_c}-{mes_c:02d}"
        if not _repasse_por_mes(crm, comp_prox):
            texto += (
                f"\nComo o relatório do {MESES_PT[mes_c].capitalize()}/{ano_c} ainda não foi fechado pela "
                f"administração da clínica, o valor exato só fica disponível próximo da data do pagamento."
            )
        return _humanizar(nome, texto, intt, sexo=sexo, notas=notas)

    if intt == "campo_isolado":
        campo = (intent.get("campo") or "").lower()
        if campo not in _CAMPO_ISOLADO_MAP:
            return "Não entendi qual campo você quer. Pode reformular?"
        ano_param = intent.get("ano")
        total_geral = intent.get("total_geral")
        competencia = intent.get("mes")
        # Anual: total_geral=true OU (ano explicito sem mes). Cobre o caso do
        # Haiku que as vezes retorna mes herdado JUNTO com total_geral=true —
        # nesse caso o usuario pediu o ano, descartamos o mes.
        pede_anual = total_geral or (ano_param and not competencia)
        if pede_anual:
            if ano_param:
                ano_alvo = int(ano_param)
            else:
                ult = _ultimo_repasse(crm)
                ano_alvo = int(ult["competencia"].split("-")[0]) if ult else None
            if not ano_alvo:
                return "Não encontrei repasses registrados para você ainda. 🤔"
            return _formatar_campo_isolado_ano(campo, crm, ano_alvo)
        rep = _repasse_por_mes(crm, competencia) if competencia else _ultimo_repasse(crm)
        if not rep:
            if competencia:
                ano, mes = map(int, competencia.split("-"))
                return f"Não encontrei repasse para *{MESES_PT[mes]}/{ano}*."
            return "Não encontrei repasses registrados para você ainda. 🤔"
        return _formatar_campo_isolado(campo, rep)

    if intt == "ultimo_mes":
        rep = _ultimo_repasse(crm)
        if not rep:
            return "Não encontrei repasses registrados para você ainda. 🤔"
        intent["mes"] = rep["competencia"]
        return _humanizar(nome, _montar_resposta_repasse(medico, rep), intt, _dicas_repasse(crm, rep), sexo=sexo, notas=notas)

    if intt == "mes_especifico":
        competencia = intent.get("mes")
        if not _parse_competencia(competencia):
            return "Não consegui identificar o mês. Tente assim: \"janeiro de 2026\" ou \"2026-01\"."
        from bot.procedimento_codigo import _norm
        pedido = _norm(texto_original or '')
        pagamento_explicito = (not re.search(r'\bcompetencia\b', pedido) and
                              re.search(r'\b(pagamento|pago|recebi|recebido)\b', pedido))
        if pagamento_explicito:
            conn = get_conn()
            try:
                rows = conn.execute('SELECT * FROM repasses WHERE crm=? AND mes_referencia=?',
                                    (crm, competencia)).fetchall()
            finally:
                conn.close()
            if not rows:
                return f'Não encontrei repasse com mês de pagamento de referência {competencia}. Isso não confirma ausência de crédito bancário.'
            if len(rows) != 1:
                return 'Há mais de uma competência nesse mês de pagamento. Qual competência você quer consultar?'
            rep = dict(rows[0])
            intent.update(mes=rep['competencia'], base_periodo='competencia')
            return _humanizar(nome, _montar_resposta_repasse(medico, rep), intt, sexo=sexo, notas=notas)
        rep = _repasse_por_mes(crm, competencia)
        if not rep:
            ano, mes = _parse_competencia(competencia)
            mes_str = f"{MESES_PT[mes]}/{ano}"
            # Fallback: talvez médico tenha pedido o MÊS DE PAGAMENTO (junho/26 = pago a comp março/26)
            rep_pag = _repasse_por_mes_referencia(crm, competencia)
            if rep_pag:
                comp_ano, comp_mes = map(int, rep_pag["competencia"].split("-"))
                comp_str = f"{MESES_PT[comp_mes]}/{comp_ano}"
                texto = (
                    f"💡 *{mes_str}* é o mês de *pagamento*, não de competência.\n\n"
                    f"O que cai na sua conta em {mes_str} se refere à competência *{comp_str}*:\n\n"
                    f"  💰 *Líquido: {_brl(rep_pag['vlr_liquido'])}*\n"
                    f"  📊 Bruto: {_brl(rep_pag['vlr_bruto'])}\n"
                    f"  📉 Imposto: {_brl(rep_pag['vlr_imposto'])}\n"
                    f"  📉 Rateio: {_brl(rep_pag['vlr_rateio'])}\n"
                )
                if rep_pag.get('vlr_glosa', 0) > 0:
                    texto += f"  📉 Glosa: {_brl(rep_pag['vlr_glosa'])}\n"
                texto += (
                    f"\n💡 Quer ver o relatório completo de {comp_str}? "
                    f"Me peça: *\"me manda {MESES_PT[comp_mes]} de {comp_ano}\"*"
                )
                return _humanizar(nome, texto, intt, sexo=sexo, notas=notas)
            # Fallback 2: mês de PAGAMENTO futuro cuja competência (mês-3) ainda
            # não fechou — ex: "será pago em agosto?" quando junho não fechou.
            # Sem isso o bot respondia "Não encontrei repasse para agosto/2026"
            # a uma pergunta sobre o ciclo (conversa 2026-08-09).
            ult = _ultimo_repasse(crm)
            if ult:
                comp_pedida_total = ano * 12 + (mes - 1) - 3
                comp_p_ano, comp_p_mes = comp_pedida_total // 12, (comp_pedida_total % 12) + 1
                u_ano, u_mes = map(int, ult["competencia"].split("-"))
                if (comp_p_ano, comp_p_mes) > (u_ano, u_mes):
                    return _humanizar(nome, (
                        f"💡 *{mes_str}* seria o mês de *pagamento* da competência "
                        f"*{MESES_PT[comp_p_mes]}/{comp_p_ano}* (o pagamento cai até o dia 10, "
                        f"3 meses após a competência) — mas esse relatório ainda não foi "
                        f"fechado pela administração da clínica.\n\n"
                        f"Seu último repasse fechado é da competência "
                        f"*{MESES_PT[u_mes]}/{u_ano}*. Quer ver? "
                        f"Me peça: *\"me manda {MESES_PT[u_mes]} de {u_ano}\"*"
                    ), intt, sexo=sexo, notas=notas)
            return f"Não encontrei repasse para *{mes_str}*. Verifique se o mês está correto."
        return _humanizar(nome, _montar_resposta_repasse(medico, rep), intt, _dicas_repasse(crm, rep), sexo=sexo, notas=notas)

    if intt == "melhor_mes":
        rep = _melhor_mes(crm)
        if not rep:
            return "Não encontrei histórico de repasses para você ainda."
        ano, mes = map(int, rep["competencia"].split("-"))
        mes_str = f"{MESES_PT[mes]}/{ano}"
        texto = (
            f"🥇 Seu melhor mês foi *{mes_str}*\n"
            f"Líquido: *{_brl(rep['vlr_liquido'])}*"
        )
        return _humanizar(nome, texto, intt, _dicas_melhor_mes(crm, rep["competencia"]), sexo=sexo, notas=notas)

    if intt == "acumulado_ano":
        ano = intent.get("ano")
        if not ano:
            rep = _ultimo_repasse(crm)
            ano = int(rep["competencia"].split("-")[0]) if rep else 2026
        return _humanizar(nome, _formatar_acumulado_ano(crm, ano), intt, _dicas_acumulado_ano(crm, ano), sexo=sexo, notas=notas)

    if intt == "explicar_conceito":
        campo = intent.get("campo")
        return _formatar_explicar_conceito(campo)

    if intt == "acumulado_periodo":
        comp_ini = intent.get("mes_a")
        comp_fim = intent.get("mes_b")
        if not comp_ini or not comp_fim:
            return "Pra somar um período preciso de dois meses. Tenta: \"quanto acumulei de janeiro a maio?\""
        dicas = ["sugira comparar esse mês com o anterior", "sugira ver os procedimentos desse mês"]
        return _humanizar(nome, _formatar_acumulado_periodo(crm, comp_ini, comp_fim), intt, dicas, sexo=sexo, notas=notas)

    if intt == "imposto_anual":
        ano = intent.get("ano")
        if not ano:
            rep = _ultimo_repasse(crm)
            ano = int(rep["competencia"].split("-")[0]) if rep else 2026
        return _humanizar(nome, _formatar_imposto_anual(crm, ano), intt, sexo=sexo, notas=notas)

    if intt == "meses_glosa":
        meses = _meses_com_glosa(crm, ano=intent.get("ano"))
        if not meses:
            return "Nenhum mês com glosa encontrado no seu histórico. ✅"
        return _humanizar(nome, _formatar_meses_glosa(meses), intt, _dicas_meses_glosa(crm, meses), sexo=sexo, notas=notas)

    if intt == "glosas_detalhadas":
        competencia = intent.get("mes")
        glosas = _glosas_detalhadas(crm, competencia)
        if not glosas:
            msg = f"Não há glosas detalhadas registradas" + (f" em {competencia}." if competencia else ".")
            return msg
        return _humanizar(nome, _formatar_glosas_detalhadas(glosas), intt, _dicas_glosas_detalhadas(glosas), sexo=sexo, notas=notas)

    if intt == "procedimentos_ano":
        tipo = intent.get("tipo")
        if intent.get("total_geral"):
            # Histórico completo. Com detalhado=true ("mande todas as cirurgias"),
            # lista linha-a-linha — repetir o resumo agregado quando o médico
            # pediu a LISTA era o bug da conversa 2026-08-09.
            if intent.get("detalhado"):
                procs = _procedimentos_ano_detalhado(crm, None, tipo=tipo)
                return _humanizar(nome, _formatar_procedimentos_ano_detalhado(procs, None, tipo=tipo), intt, sexo=sexo, notas=notas)
            dados = _procedimentos_total(crm)
            return _humanizar(nome, _formatar_procedimentos_total(dados), intt, sexo=sexo, notas=notas)
        from datetime import datetime as _dt
        ano = intent.get("ano") or _dt.now().year
        # Quando o médico pede DETALHE/LISTA, retorna linha-a-linha por paciente
        if intent.get("detalhado"):
            procs = _procedimentos_ano_detalhado(crm, ano, tipo=tipo)
            return _humanizar(nome, _formatar_procedimentos_ano_detalhado(procs, ano, tipo=tipo), intt, sexo=sexo, notas=notas)
        dados = _procedimentos_ano(crm, ano)
        return _humanizar(nome, _formatar_procedimentos_ano(dados, ano, tipo=tipo), intt, sexo=sexo, notas=notas)

    if intt == "top_convenios":
        competencia = intent.get("mes")
        inverter = intent.get("inverter", False)
        titulo = "Convênio menos rentável" if inverter else "Convênios que mais pagaram"
        if not competencia:
            # "top convênios do ano" → filtra pelo ano; sem ano → histórico geral.
            # Antes o ano era ignorado e "do ano" devolvia o histórico inteiro
            # rotulado de "Histórico geral" (conversa 2026-08-09).
            ano_conv = intent.get("ano")
            convs = _top_convenios_historico(crm, ascendente=inverter, ano=ano_conv)
            return _humanizar(nome, _formatar_convenios_historico(convs, titulo=titulo, ano=ano_conv), intt, sexo=sexo, notas=notas)
        convs = _top_convenios(crm, competencia, ascendente=inverter)
        return _humanizar(nome, _formatar_convenios(convs, competencia, titulo=titulo), intt, _dicas_top_convenios(crm, competencia), sexo=sexo, notas=notas)

    if intt == "top_procedimentos":
        limite = intent.get("limite", 5) or 5
        ordenar_por = intent.get("ordenar_por", "valor")
        competencia = intent.get("mes")
        ano = intent.get("ano")
        # Sem qualificador de tempo → histórico geral
        if intent.get("total_geral") or (not competencia and not ano):
            procs = _top_procedimentos_total(crm, limite)
            return _humanizar(nome, _formatar_top_procedimentos_total(procs, limite), intt, sexo=sexo, notas=notas)
        if ordenar_por == "contagem":
            procs = _top_procedimentos_frequencia(crm, competencia, limite)
            return _humanizar(nome, _formatar_top_procedimentos_frequencia(procs, competencia), intt, _dicas_top_procedimentos(crm, competencia), sexo=sexo, notas=notas)
        procs = _top_procedimentos(crm, competencia, limite)
        bruto = _bruto_do_mes(crm, competencia)
        return _humanizar(nome, _formatar_top_procedimentos(procs, competencia, bruto), intt, _dicas_top_procedimentos(crm, competencia), sexo=sexo, notas=notas)

    if intt == "procedimentos_mes":
        competencia = intent.get("mes")
        if not competencia:
            conn = get_conn()
            row = conn.execute(
                "SELECT MAX(competencia) FROM procedimentos WHERE crm = ?", (crm,)
            ).fetchone()
            conn.close()
            competencia = row[0] if row and row[0] else None
        if not competencia:
            rep = _ultimo_repasse(crm)
            if rep:
                return (f"Existe repasse consolidado da competência {rep['competencia']}, mas não encontrei "
                        "procedimentos detalhados vinculados no seu cadastro. Isso não significa ausência "
                        "de atendimentos. A gestão precisa conferir o detalhamento.")
            return "Não encontrei atendimentos."

        tipo_filtro = intent.get("tipo")  # 'cirurgia', 'consulta' ou None
        procs = _procedimentos_mes(crm, competencia)
        if not procs:
            conn = get_conn()
            row = conn.execute(
                "SELECT MAX(competencia) FROM procedimentos WHERE crm = ?", (crm,)
            ).fetchone()
            conn.close()
            ultimo_comp = row[0] if row and row[0] else None
            if ultimo_comp and ultimo_comp != competencia:
                procs = _procedimentos_mes(crm, ultimo_comp)
                if procs:
                    ano_req, mes_req = map(int, competencia.split("-"))
                    aviso = f"_Não há atendimentos em {MESES_PT[mes_req]}/{ano_req} — mostrando o último mês disponível:_\n\n"
                    competencia = ultimo_comp
                else:
                    return "Não encontrei atendimentos."
            else:
                ano, mes = map(int, competencia.split("-"))
                rep = _repasse_por_mes(crm, competencia)
                if rep:
                    return (f"Existe repasse consolidado da competência {competencia}, mas não encontrei "
                            "procedimentos detalhados vinculados no seu cadastro. Isso não significa ausência "
                            "de atendimentos. A gestão precisa conferir o detalhamento.")
                return f"Nenhum atendimento encontrado em *{MESES_PT[mes]}/{ano}*."
        else:
            aviso = ""

        ano, mes = map(int, competencia.split("-"))
        cirurgias     = [p for p in procs if p["tipo"] == "cirurgia"]
        consultas     = [p for p in procs if p["tipo"] == "consulta"]
        produtividade = [p for p in procs if p["tipo"] == "produtividade"]

        def _resumo_tipos() -> str:
            partes = []
            if cirurgias:     partes.append(f"{len(cirurgias)} cir")
            if consultas:     partes.append(f"{len(consultas)} cons")
            if produtividade: partes.append(f"{len(produtividade)} prod")
            return " · ".join(partes)

        # Se o usuário pediu só cirurgias ou só consultas, mostra tudo sem corte
        if tipo_filtro == "cirurgia":
            linhas = [f"🔪 *{len(cirurgias)} cirurgias em {MESES_PT[mes]}/{ano}*\n"]
            linhas.append(f"_(Total de {len(procs)} atendimentos no mês: {_resumo_tipos()})_\n")
            for p in cirurgias:
                data = _dia_mes(p["data_realizacao"])
                linhas.append(f"  • {data} — {p['paciente'][:30]} ({p['procedimento'][:30]})")
            return _humanizar(nome, aviso + "\n".join(linhas), intt, sexo=sexo, notas=notas)

        if tipo_filtro == "consulta":
            linhas = [f"🩺 *{len(consultas)} consultas em {MESES_PT[mes]}/{ano}*\n"]
            linhas.append(f"_(Total de {len(procs)} atendimentos no mês: {_resumo_tipos()})_\n")
            for p in consultas:
                data = _dia_mes(p["data_realizacao"])
                linhas.append(f"  • {data} — {p['paciente'][:30]}")
            return _humanizar(nome, aviso + "\n".join(linhas), intt, sexo=sexo, notas=notas)

        LIMITE_POR_TIPO = 15
        linhas = [f"🔬 *Atendimentos faturados em {MESES_PT[mes]}/{ano}*\n"]
        linhas.append(f"Total: *{len(procs)}* ({_resumo_tipos()})\n")
        linhas.append(f"_As datas são de realização — podem ser de meses anteriores devido ao ciclo de faturamento._\n")

        if cirurgias:
            linhas.append(f"\n🔪 *Cirurgias ({len(cirurgias)}):*")
            for p in cirurgias[:LIMITE_POR_TIPO]:
                data = _dia_mes(p["data_realizacao"])
                linhas.append(f"  • {data} — {p['paciente'][:30]} ({p['procedimento'][:30]})")
            if len(cirurgias) > LIMITE_POR_TIPO:
                linhas.append(f"  _… +{len(cirurgias)-LIMITE_POR_TIPO} cirurgias. Peça \"lista todas as cirurgias de {MESES_PT[mes]}\" pra ver tudo._")

        if consultas:
            linhas.append(f"\n🩺 *Consultas ({len(consultas)}):*")
            for p in consultas[:LIMITE_POR_TIPO]:
                data = _dia_mes(p["data_realizacao"])
                linhas.append(f"  • {data} — {p['paciente'][:30]}")
            if len(consultas) > LIMITE_POR_TIPO:
                linhas.append(f"  _… +{len(consultas)-LIMITE_POR_TIPO} consultas. Peça \"lista todas as consultas de {MESES_PT[mes]}\" pra ver tudo._")

        if produtividade:
            linhas.append(f"\n💰 *Produtividade MR ({len(produtividade)}):*")
            for p in produtividade[:LIMITE_POR_TIPO]:
                data = _dia_mes(p["data_realizacao"])
                linhas.append(f"  • {data} — {p['paciente'][:30]} · {_brl(p['vlr_repasse'])}")
            if len(produtividade) > LIMITE_POR_TIPO:
                linhas.append(f"  _… +{len(produtividade)-LIMITE_POR_TIPO} itens. Peça os detalhes específicos se precisar._")

        return _humanizar(nome, aviso + "\n".join(linhas), intt, _dicas_procedimentos_mes(crm, competencia), sexo=sexo, notas=notas)

    if intt == "buscar_paciente":
        nome_parcial = intent.get("paciente")
        if not nome_parcial:
            return "Não consegui identificar o nome do paciente. Tente: \"o paciente João Silva está no relatório?\""

        competencia = intent.get("mes")
        resultados = _buscar_paciente(crm, nome_parcial, competencia)

        if not resultados:
            conn = get_conn()
            try:
                qtd = conn.execute('SELECT count(*) FROM procedimentos WHERE crm=?' +
                                   (' AND competencia=?' if competencia else ''),
                                   (crm, competencia) if competencia else (crm,)).fetchone()[0]
            finally:
                conn.close()
            if not qtd:
                return 'Não tenho procedimentos detalhados nesse período para confirmar a presença desse paciente. Isso não comprova ausência de atendimento; a gestão precisa conferir o detalhamento.'
            if competencia:
                ano, mes = map(int, competencia.split("-"))
                return f"Paciente *{nome_parcial.title()}* não encontrado em *{MESES_PT[mes]}/{ano}*."
            return f"Paciente *{nome_parcial.title()}* não encontrado nos relatórios."

        nomes_unicos = sorted(set(r["paciente"] for r in resultados if r["paciente"]))
        if len(nomes_unicos) > 1:
            _set_pendente_disambiguacao(telefone, {
                "candidatos": nomes_unicos,
                "competencia": competencia,
            })
        return _humanizar(nome, _formatar_perfil_paciente(resultados, nome_parcial), intt, sexo=sexo, notas=notas)

    if intt == "acumulado_historico":
        return _humanizar(nome, _formatar_acumulado_historico(crm), intt, _dicas_acumulado_historico(crm), sexo=sexo, notas=notas)

    if intt == "comparar_meses":
        mes_a = intent.get("mes_a")
        mes_b = intent.get("mes_b")
        if not mes_a or not mes_b:
            return "Não consegui identificar os dois meses. Tente: \"compara novembro com dezembro\"."
        return _humanizar(nome, _formatar_comparacao(crm, mes_a, mes_b), intt, _dicas_comparar_meses(crm, mes_a, mes_b), sexo=sexo, notas=notas)

    from bot.estado import get_contexto
    return _repair_contextual(texto_original, nome, falhas=falhas, contexto=get_contexto(telefone))
