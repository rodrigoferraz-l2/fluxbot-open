"""Busca determinística de procedimentos do médico autenticado."""
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional

from db.codigos import normalizar_cod_proc
from bot.controle_conversa import classificar_controle
from bot.convenio_codigo import extrair_convenio, resolver_convenio, normalizar_convenio, ConvenioNaoResolvido

INTENT = "pacientes_por_codigo"
INTENT_FATURAMENTO = "faturamento_por_codigo"
INTENTS_CODIGO = {INTENT, INTENT_FATURAMENTO}
PAGINA_TAMANHO = 5
PARAMS_CONTEXTO = ("cod_proc", "mes", "ano", "pagina", "erro_periodo", "erro_filtro", "convenio", "convenio_opcoes", "mes_base")
REGISTRO_PRIVADO = "[Consulta de pacientes por código: conteúdo omitido]"
_CODIGO = re.compile(r"(?<![\w.,])([0-9]{8}(?:\.0+)?)(?![\w]|[.,][0-9])")
_CODIGO_EXPLICITO = re.compile(
    r"\b(?:codigo|cod\.?)(?:\s+(?:do\s+)?(?:procedimento|proc\.?))?"
    r"[\s:#-]+([0-9]{1,8}(?:\.0+)?)(?![\w]|[.,][0-9])"
)
_MESES = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4,
    "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
    "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
}


def _norm(texto: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", texto.lower())
                            if unicodedata.category(c) != "Mn").split())


def _classificar_lista_codigo(texto: str, contexto: Optional[dict] = None) -> Optional[dict]:
    """Código explícito reinicia a busca; continuação só usa contexto próprio."""
    t = _norm(texto).strip(" !?.,")
    codigos = list(dict.fromkeys(normalizar_cod_proc(m) for m in (_CODIGO.findall(t) + _CODIGO_EXPLICITO.findall(t))))
    continuar = t in ("ver mais", "mais", "proxima pagina", "proximos", "continuar")
    listar = t in ("pacientes", "listar pacientes", "lista de pacientes", "detalhes")
    if not codigos:
        if continuar or (listar and contexto and contexto.get("intent") == INTENT):
            params = (contexto or {}).get("params") or {}
            if contexto and contexto.get("intent") == INTENT and params.get("cod_proc"):
                return {"intent": INTENT, **{k: params[k] for k in PARAMS_CONTEXTO if k in params},
                        "pagina": int(params.get("pagina", 0)) + 1 if continuar else 0}
            return {"intent": INTENT, "cod_proc": None, "pagina": 0}
        return None
    resultado = {"intent": INTENT, "cod_proc": codigos[0], "pagina": 0,
                 "mes": None, "ano": None}
    if len(codigos) != 1:
        resultado["erro_periodo"] = "Consulte um código de procedimento por vez."
        return resultado

    # Períodos se referem à realização, nunca ao pagamento ou à competência.
    t = _CODIGO.sub("", _CODIGO_EXPLICITO.sub("", t))
    anos = set(re.findall(r"\b(20[0-9]{2})\b", t))
    meses = [_MESES[m] for m in re.findall(r"\b(" + "|".join(_MESES) + r")\b", t)]
    numericos = re.findall(r"\b(20[0-9]{2})-(0[1-9]|1[0-2])\b", t)
    numericos += [(a, m) for m, a in re.findall(r"\b(0[1-9]|1[0-2])[/\-](20[0-9]{2})\b", t)]
    anos_curtos = re.findall(r"\b(?:" + "|".join(_MESES) + r")(?:\s+de)?[ /]+([0-9]{2})\b", t)
    anos.update("20" + a for a in anos_curtos)
    relativo = re.search(r"\b(?:nes[st]e|es[st]e|des[st]e) mes\b|\bmes passado\b", t)
    relativo_ano = re.search(r"\b(?:nes[st]e|es[st]e|des[st]e) ano\b|\bano passado\b", t)
    invalido = (
        len(anos) > 1 or len(meses) > 1 or len(numericos) > 1
        or (bool(meses) and bool(numericos))
        or bool(re.search(r"\b(entre|desde|ate|ultimos?|ultimas?|semestre|trimestre|hoje|ontem)\b", t))
        or bool(re.search(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b20\d{2}-\d{2}-\d{2}\b", t))
        or bool(re.search(r"\b\d{1,2}\s+de\s+(?:" + "|".join(_MESES) + r")\b", t))
        or bool(re.search(r"\b(pagamento|competencia)\b", t))
        or (bool(re.search(r"\b\d+[/-]\d+\b", t)) and not numericos)
        or bool(re.search(r"\b(19\d{2}|21\d{2})\b", t))
        or (bool(relativo) and bool(meses or numericos or anos))
    )
    if invalido:
        resultado["erro_periodo"] = (
            "Informe um único mês ou ano de realização, por exemplo: código "
            + codigos[0] + " em abril de 2026."
        )
        return resultado
    hoje = date.today()
    ano = int(next(iter(anos))) if anos else hoje.year - (1 if "ano passado" in t else 0)
    if numericos:
        resultado["mes"] = "-".join(numericos[0])
    elif meses:
        resultado["mes"] = f"{ano}-{meses[0]:02d}"
    elif relativo:
        mes_atual = hoje.replace(day=1)
        if "mes passado" in t:
            mes_atual = date(hoje.year - (hoje.month == 1), (hoje.month - 2) % 12 + 1, 1)
        resultado["mes"] = mes_atual.strftime("%Y-%m")
    elif anos or relativo_ano:
        resultado["ano"] = ano
    return resultado


_ERRO_FILTRO = (
    "Não consegui aplicar todos os filtros pedidos. Nesta consulta, aceito um convênio por vez; hospital, paciente específico e exclusões ainda não são suportados. "
    "Não vou mostrar um total ou lista que ignore o filtro pedido. "
    'Para consultar todos os registros desse código e período, diga "sem filtros adicionais".'
)


def _restricao_adicional(t):
    return bool(re.search(
        r"\b(convenios?|operadora|hospital|hospitais|unimed|bradesco|sulamerica|sul america|geap|assefaz|cassi|amil|hapvida|mediservice)\b"
        r"|\b(so|somente|apenas|exceto|excluindo)\s+(?!(?:o\s+)?total\b|(?:o\s+)?faturamento\b|(?:os\s+)?pacientes\s*$)"
        r"|\b(?:do|da|pelo|pela)\s+paciente\s+(?!com\s+(?:o\s+)?(?:cod(?:igo)?|procedimento)\b)\w+"
        r"|\b(?:no|na|pelo|pela)\s+(?!ano\b|mes\b|codigo\b|cod\b|procedimento\b)\w+", t))


def _mudanca_periodo(t):
    meses = "|".join(_MESES)
    periodo = (r"(?:" + meses + r")(?:\s+de)?(?:[ /]+(?:20\d{2}|\d{2}))?"
               r"|20\d{2}(?:-\d{1,2})?|\d{1,2}[/-](?:20\d{2}|\d{2})"
               r"|(?:este|esse|neste|nesse) (?:mes|ano)|(?:mes|ano) passado")
    return bool(re.fullmatch(r"(?:(?:e|agora|entao)\s+)?(?:(?:em|no|na|de|para)\s+)?(?:" + periodo + r")", t))


def classificar_codigo(texto: str, contexto: Optional[dict] = None) -> Optional[dict]:
    """Mantém escopo explícito e não executa uma consulta parcialmente entendida."""
    if classificar_controle(texto):
        return None
    t = _norm(texto).strip(" ?!.,")
    tem_codigo = bool(_CODIGO.search(t) or _CODIGO_EXPLICITO.search(t))
    contexto_codigo = bool(contexto and contexto.get("intent") in INTENTS_CODIGO)
    params = (contexto.get("params") or {}) if contexto_codigo else {}
    if not tem_codigo and re.search(r'\bqual(?: e o)? codigo\b.*\b(mais|menos|maior|menor)\b', t):
        return None
    filtro_hospital = bool(re.search(r"\b(hospital|hospitais)\b", t))
    convenio, t, limpar_convenio, erro_convenio = extrair_convenio(t, params.get("convenio_opcoes", ()))
    tem_convenio = convenio is not None or limpar_convenio or erro_convenio
    texto = t
    financeiro = bool(re.search(
        r"\b(faturamento|faturei|faturou|faturado|valor|valores|recebi|recebido|rendeu|rendimento|liquido|soma)\b|\bquanto\b", t))
    if not re.search(r"\b(pacientes?|liste|listar|lista|quem|quais)\b", t):
        financeiro = financeiro or bool(re.search(r"\btotal\b", t))
    limpar_filtro = t in ("sem filtros adicionais", "sem filtros", "sem filtro")
    restricao = (filtro_hospital or _restricao_adicional(t) or erro_convenio) and not limpar_filtro
    mudar_periodo = _mudanca_periodo(t)
    ctx_lista = dict(contexto, intent=INTENT) if contexto_codigo else contexto
    if contexto_codigo and contexto.get("intent") == INTENT_FATURAMENTO:
        ctx_lista["params"] = {**params, "pagina": -1}
    from bot.comparacao_codigo import classificar_comparacao
    comparacao = classificar_comparacao(t, params)
    if comparacao is not None:
        if convenio is not None:
            comparacao["convenio"] = convenio
        elif not tem_codigo and not limpar_convenio and params.get("convenio"):
            comparacao["convenio"] = params["convenio"]
        if restricao or (not tem_codigo and params.get("erro_filtro")):
            comparacao["erro_filtro"] = _ERRO_FILTRO
        return comparacao
    resultado = _classificar_lista_codigo(texto, ctx_lista)
    if resultado and tem_codigo and contexto_codigo:
        # Completar o código pedido não muda a operação nem apaga o período.
        apenas_codigo = bool(re.fullmatch(r'(?:codigo\s+)?[0-9]{1,8}(?:\.0+)?', t))
        if apenas_codigo and contexto['intent'] == INTENT_FATURAMENTO:
            resultado['intent'] = INTENT_FATURAMENTO
        mesmo_codigo = resultado.get('cod_proc') == params.get('cod_proc') or not params.get('cod_proc')
        if mesmo_codigo and not resultado.get('mes') and not resultado.get('ano') and not resultado.get('erro_periodo') and not re.search(r'\b(historico|sempre|todo)\b', t):
            resultado.update({k: params[k] for k in ('mes', 'ano') if params.get(k)})
    continuar_financeiro = financeiro and (
        re.search(r"\b(codigo|cod|desse|deste|disso)\b", t)
        or t in ("total", "valor", "faturamento", "qual o total", "quanto deu")
        or re.match(r"^e\s", t))
    continuar_pacientes = (not financeiro and bool(re.search(r'\b(pacientes?|quem)\b', t))
                          and bool(re.search(r'\b(?:esse|este|desse|deste|mesmo)\s+(?:codigo|procedimento)\b', t)))
    if not tem_codigo and contexto_codigo and params.get("cod_proc") and (
            mudar_periodo or restricao or limpar_filtro or continuar_financeiro or continuar_pacientes or tem_convenio):
        texto_periodo = texto if not limpar_filtro else ""
        # Um mês novo herda o ano explicitado da consulta anterior, não o ano atual.
        if mudar_periodo and re.search(r"\b(?:" + "|".join(_MESES) + r")\b", t) and not re.search(r"\d", t):
            ano_contexto = params.get("ano") or str(params.get("mes") or "")[:4]
            if ano_contexto:
                texto_periodo += " de " + str(ano_contexto)
        resultado = _classificar_lista_codigo("codigo " + params["cod_proc"] + " " + texto_periodo)
        resultado["intent"] = INTENT_FATURAMENTO if financeiro else INTENT if continuar_pacientes else contexto["intent"]
        if not resultado.get("mes") and not resultado.get("ano") and not resultado.get("erro_periodo"):
            resultado.update({k: params[k] for k in ("mes", "ano") if params.get(k)})
    if financeiro:
        if resultado is None and re.search(r"\b(codigo|cod\.?)\b", t):
            resultado = _classificar_lista_codigo('codigo 30717027 ' + texto)
            resultado = {k: v for k, v in resultado.items() if v is not None}
            resultado['cod_proc'] = None
        if resultado is not None:
            resultado["intent"] = INTENT_FATURAMENTO
            if re.search(r"\b(liquido|impostos?|rateio|glosas?|descontos?)\b", t):
                resultado["erro_periodo"] = "Por código, posso informar o total registrado antes de impostos, rateio e glosas. Não há líquido apurado por código."
    if resultado is not None:
        if limpar_filtro or limpar_convenio:
            resultado.pop("convenio", None)
            resultado.pop("convenio_opcoes", None)
        elif convenio is not None:
            resultado["convenio"] = convenio
            resultado.pop("convenio_opcoes", None)
        elif not tem_codigo and params.get("convenio"):
            resultado["convenio"] = params["convenio"]
            if params.get("convenio_opcoes"):
                resultado["convenio_opcoes"] = params["convenio_opcoes"]
        if not tem_codigo and tem_convenio and params.get("mes_base") and not mudar_periodo:
            resultado["mes_base"] = params["mes_base"]
        if restricao or (not tem_codigo and params.get("erro_filtro") and not limpar_filtro):
            resultado["erro_filtro"] = _ERRO_FILTRO
        elif limpar_filtro:
            resultado.pop("erro_filtro", None)
    return resultado


def _filtro_codigo(conn, crm, codigo, mes=None, ano=None, convenio=None):
    codigo = normalizar_cod_proc(codigo)
    if not crm or not codigo:
        raise ValueError("CRM e código são obrigatórios")
    if mes is not None and not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", str(mes)):
        raise ValueError("Mês inválido")
    if ano is not None and not re.fullmatch(r"20[0-9]{2}", str(ano)):
        raise ValueError("Ano inválido")
    conn.create_function("normalizar_cod_proc", 1, normalizar_cod_proc, deterministic=True)
    where = "crm = ? AND normalizar_cod_proc(cod_proc) = ?"
    params = [crm, codigo]
    periodo = mes or (str(ano) if ano else None)
    if periodo:
        where += " AND data_realizacao LIKE ?"
        params.append(periodo + "-%")
    resolvido = resolver_convenio(conn, where, params, convenio)
    if resolvido is not None:
        conn.create_function("normalizar_convenio", 1, normalizar_convenio, deterministic=True)
        where += " AND normalizar_convenio(convenio) = ?"
        params.append(normalizar_convenio(resolvido))
    return where, params, resolvido


def faturamento_por_codigo(conn, crm, codigo, mes=None, ano=None, convenio=None):
    """Sum recorded line values, including duplicates; never multiply by quantity."""
    where, params, resolvido = _filtro_codigo(conn, crm, codigo, mes, ano, convenio)
    rows = conn.execute("SELECT vlr_repasse FROM procedimentos WHERE " + where, params).fetchall()
    return {**somar_faturamento(rows), "convenio": resolvido}


def somar_faturamento(rows):
    """Soma valores registrados, preservando duplicatas e valores inválidos."""
    total = Decimal("0")
    ausentes = 0
    for row in rows:
        try:
            valor = Decimal(str(row[0]))
            if not valor.is_finite():
                raise InvalidOperation
            total += valor
        except (InvalidOperation, ValueError):
            ausentes += 1
    return {"registros": len(rows), "total": None if ausentes else total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "valores_ausentes": ausentes}


def responder_faturamento_codigo(conn, crm, intent):
    if intent.get("mes_base"):
        from bot.comparacao_codigo import responder_comparacao
        return responder_comparacao(conn, crm, intent)
    if intent.get("erro_filtro"):
        return intent["erro_filtro"]
    if intent.get("erro_periodo"):
        return intent["erro_periodo"]
    codigo = normalizar_cod_proc(intent.get("cod_proc"))
    if not codigo:
        return "Envie o código do procedimento. Exemplo: qual meu faturamento do código 30717027 em abril de 2026?"
    try:
        dados = faturamento_por_codigo(conn, crm, codigo, intent.get("mes"), intent.get("ano"), intent.get("convenio"))
    except ConvenioNaoResolvido as exc:
        intent["convenio_opcoes"] = exc.opcoes
        return str(exc)
    except (ValueError, TypeError):
        return "Informe um código e um mês ou ano de realização válidos."
    periodo = intent.get("mes") or intent.get("ano")
    escopo = f"Realização: {periodo}." if periodo else "Todo o seu histórico disponível."
    intent.pop("convenio_opcoes", None)
    if dados.get("convenio"):
        intent["convenio"] = dados["convenio"]
        escopo += " Convênio: " + dados["convenio"] + "."
    else:
        escopo += " Convênios: todos."
    if not dados["registros"]:
        return f"Não encontrei registros do código {codigo} vinculados ao seu CRM.\n{escopo}"
    linhas = [f"*Faturamento registrado do código {codigo}*", escopo,
              f"{dados['registros']} registros vinculados ao seu CRM."]
    if dados["valores_ausentes"]:
        linhas.append(f"Há {dados['valores_ausentes']} registros sem valor válido. Não é possível confirmar o total; solicite a conferência à gestão.")
    else:
        moeda = format(dados["total"], ",.2f").replace(",", "_").replace(".", ",").replace("_", ".")
        linhas.extend([f"Total registrado: R$ {moeda}", "Antes de impostos, rateio e glosas."])
    linhas.append('Envie "listar pacientes" para ver os registros.')
    return "\n".join(linhas)


def buscar_por_codigo(conn, crm: str, codigo: str, mes=None, ano=None, pagina=0, convenio=None) -> dict:
    """Consulta somente o CRM obrigatório; paginação estável, sem alterar dados."""
    where, params, resolvido = _filtro_codigo(conn, crm, codigo, mes, ano, convenio)
    # Linhas não equivalem a cirurgias. Nome é fallback apenas sem código de paciente.
    resumo = dict(conn.execute(f"""
        SELECT COUNT(*) AS registros,
               COUNT(DISTINCT CASE WHEN TRIM(COALESCE(cod_paciente, '')) != ''
                   THEN 'id:' || COALESCE(NULLIF(normalizar_cod_proc(cod_paciente), ''), TRIM(cod_paciente))
                   WHEN TRIM(COALESCE(paciente, '')) != '' THEN 'nome:' || UPPER(TRIM(paciente)) END)
                   AS pacientes
        FROM procedimentos WHERE {where}
    """, params).fetchone())
    pagina = max(0, min(int(pagina), max(0, (resumo["registros"] - 1) // PAGINA_TAMANHO)))
    rows = conn.execute(f"""
        SELECT id, paciente, data_realizacao, procedimento, convenio
        FROM procedimentos WHERE {where}
        ORDER BY data_realizacao DESC, paciente, id
        LIMIT ? OFFSET ?
    """, params + [PAGINA_TAMANHO, pagina * PAGINA_TAMANHO]).fetchall()
    return {**resumo, "linhas": [dict(r) for r in rows], "pagina": pagina, "convenio": resolvido}


def responder_codigo(conn, crm: str, intent: dict) -> str:
    if intent.get("erro_filtro"):
        return intent["erro_filtro"]
    if intent.get("erro_periodo"):
        return intent["erro_periodo"]
    codigo = normalizar_cod_proc(intent.get("cod_proc"))
    if not codigo:
        return "Envie o código do procedimento para consultar seus pacientes. Exemplo: 30717027."
    try:
        dados = buscar_por_codigo(conn, crm, codigo, intent.get("mes"), intent.get("ano"),
                                  intent.get("pagina", 0), intent.get("convenio"))
    except ConvenioNaoResolvido as exc:
        intent["convenio_opcoes"] = exc.opcoes
        return str(exc)
    except (ValueError, TypeError):
        return "Informe um código e um mês ou ano de realização válidos."
    intent["pagina"] = dados["pagina"]
    periodo = intent.get("mes") or intent.get("ano")
    escopo = f"Realização: {periodo}." if periodo else "Todo o seu histórico disponível."
    intent.pop("convenio_opcoes", None)
    if dados.get("convenio"):
        intent["convenio"] = dados["convenio"]
        escopo += " Convênio: " + dados["convenio"] + "."
    else:
        escopo += " Convênios: todos."
    if not dados["registros"]:
        return f"Não encontrei registros do código {codigo} vinculados ao seu CRM.\n{escopo}"
    linhas = [f"🔎 *Procedimento {codigo}*", escopo,
              f"{dados['registros']} registros vinculados ao seu CRM.",
              f"{dados['pacientes']} pacientes distintos identificados."]
    inicio = dados["pagina"] * PAGINA_TAMANHO
    for i, row in enumerate(dados["linhas"], inicio + 1):
        data = row["data_realizacao"] or "Data não informada"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", data):
            data = "/".join(reversed(data.split("-")))
        linhas.append(f"\n{i}. {row['paciente'] or 'Paciente não informado'}\n"
                      f"Data: {data}\n"
                      f"Procedimento: {row['procedimento'] or 'Descrição não informada'}\n"
                      f"Convênio: {row['convenio'] or 'Não informado'}")
    fim = inicio + len(dados["linhas"])
    linhas.append(f"\nRegistros {inicio + 1} a {fim} de {dados['registros']}.")
    if fim < dados["registros"]:
        linhas.append('Envie "ver mais" para a próxima página (contexto válido por 10 minutos).')
    else:
        linhas.append("Fim dos registros encontrados.")
    return "\n".join(linhas)
