"""Comparação mensal de faturamento, sempre restrita ao médico autenticado."""
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from db.codigos import normalizar_cod_proc
from bot.convenio_codigo import resolver_convenio, normalizar_convenio, ConvenioNaoResolvido

ERRO_MESES = ('Informe dois meses de realização, por exemplo: "compare o código '
              '30717027 em maio de 2026 com abril de 2026". Após consultar um mês, '
              'você também pode pedir "compare com o mês anterior".')


def classificar_comparacao(t, params):
    from bot.procedimento_codigo import _CODIGO, _CODIGO_EXPLICITO, _MESES
    if not re.search(r"\b(compar\w*|diferenca|variacao|versus|vs)\b", t):
        return None
    codigos = list(dict.fromkeys(normalizar_cod_proc(c) for c in
                                 _CODIGO.findall(t) + _CODIGO_EXPLICITO.findall(t)))
    if not codigos and not params.get("cod_proc"):
        return None
    out = {"intent": "faturamento_por_codigo", "cod_proc": codigos[0] if codigos else params["cod_proc"],
           "pagina": 0}
    if len(codigos) > 1:
        return dict(out, erro_periodo="Compare um código de procedimento por vez.")
    if re.search(r"\b(pacientes?|quantidade|atendimentos?)\b", t):
        return dict(out, erro_periodo="Esta comparação informa faturamento por código. Para consultar pacientes, peça a lista de um mês por vez.")
    texto = _CODIGO.sub("", _CODIGO_EXPLICITO.sub("", t))
    if re.search(r"\b(liquido|impostos?|rateio|glosas?|descontos?|pagamento|competencia)\b", texto):
        return dict(out, erro_periodo="A comparação por código usa faturamento registrado por data de realização, antes de impostos, rateio e glosas; não é repasse líquido.")
    if re.search(r"\b(entre|desde|ate|semestre|trimestre|ultimos?|ultimas?|hoje|ontem)\b|\d{1,2}/\d{1,2}/\d{2,4}|20\d{2}-\d{2}-\d{2}", texto):
        return dict(out, erro_periodo=ERRO_MESES)
    # Consume full month tokens; remaining digits indicate unsupported/ambiguous dates.
    token = re.compile(r"\b(?:(?P<iso>20\d{2}-(?:0[1-9]|1[0-2]))|"
                       r"(?P<num>0[1-9]|1[0-2])/(?P<ny>20\d{2})|"
                       r"(?P<nome>" + "|".join(_MESES) + r")(?:\s+de\s+|[ /]+)?(?P<ano>20\d{2})?)\b")
    encontrados = list(token.finditer(texto))
    restante = token.sub("", texto)
    if re.search(r"\d|\bano\b", restante) or not 0 <= len(encontrados) <= 2:
        return dict(out, erro_periodo=ERRO_MESES)
    atual = params.get("mes") if not codigos else None
    ano_padrao = str(atual or params.get("ano") or date.today().year)[:4]
    anos_explicitos = [m['ano'] or m['ny'] or (m['iso'] or '')[:4] for m in encontrados]
    anos_explicitos = [a for a in anos_explicitos if a]
    if len(set(anos_explicitos)) == 1:
        ano_padrao = anos_explicitos[0]
    meses = []
    for m in encontrados:
        meses.append(m['iso'] or f"{m['ano'] or m['ny'] or ano_padrao}-{int(m['num'] or _MESES.get(m['nome'], 0)):02d}")
    anterior = bool(re.search(r"\bmes anterior\b", restante))
    if anterior and len(meses) <= 1:
        alvo = meses[0] if meses else atual
        if alvo:
            a, m = map(int, alvo.split('-'))
            base = f"{a - (m == 1)}-{(m - 2) % 12 + 1:02d}"
            return dict(out, mes=alvo, mes_base=base)
    elif len(meses) == 2:
        return dict(out, mes=meses[0], mes_base=meses[1])
    elif len(meses) == 1 and atual:
        return dict(out, mes=atual, mes_base=meses[0])
    return dict(out, erro_periodo=ERRO_MESES)


def _moeda(valor):
    return format(valor, ',.2f').replace(',', '_').replace('.', ',').replace('_', '.')


def responder_comparacao(conn, crm, intent):
    from bot.procedimento_codigo import somar_faturamento
    if intent.get('erro_filtro') or intent.get('erro_periodo'):
        return intent.get('erro_filtro') or intent['erro_periodo']
    codigo = normalizar_cod_proc(intent.get('cod_proc'))
    alvo, base = intent.get('mes'), intent.get('mes_base')
    if not crm or not codigo or not all(re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', str(m)) for m in (alvo, base)):
        return ERRO_MESES
    conn.create_function('normalizar_cod_proc', 1, normalizar_cod_proc, deterministic=True)
    where = 'crm = ? AND normalizar_cod_proc(cod_proc) = ? AND (data_realizacao LIKE ? OR data_realizacao LIKE ?)'
    args = [crm, codigo, alvo + '-%', base + '-%']
    try:
        # Resolve once across both months so a missing month cannot select another insurer.
        convenio = resolver_convenio(conn, where, args, intent.get('convenio'))
    except ConvenioNaoResolvido as exc:
        intent['convenio_opcoes'] = exc.opcoes
        return str(exc)
    intent.pop('convenio_opcoes', None)
    if convenio:
        intent['convenio'] = convenio
        conn.create_function('normalizar_convenio', 1, normalizar_convenio, deterministic=True)
        where += ' AND normalizar_convenio(convenio) = ?'
        args.append(normalizar_convenio(convenio))
    rows = conn.execute('SELECT data_realizacao, vlr_repasse FROM procedimentos WHERE ' + where, args).fetchall()
    dados = {mes: somar_faturamento([(r[1],) for r in rows if r[0].startswith(mes + '-')]) for mes in (alvo, base)}
    linhas = [f'*Comparação do faturamento registrado — código {codigo}*',
              'Período: data de realização. Convênio: ' + (convenio or 'todos') + '.']
    for titulo, mes in (('Mês consultado', alvo), ('Base de comparação', base)):
        d = dados[mes]
        valor = ('sem registros' if not d['registros'] else
                 'total indisponível: há valores inválidos ou ausentes' if d['valores_ausentes'] else
                 'R$ ' + _moeda(d['total']))
        linhas.append(f"{titulo} ({mes}): {valor} — {d['registros']} registros.")
    a, b = dados[alvo], dados[base]
    if any(not d['registros'] or d['valores_ausentes'] for d in (a, b)):
        linhas.append('Não calculei a diferença: falta uma base completa para comparar. Solicite a conferência à gestão.')
    else:
        delta = a['total'] - b['total']
        linhas.append(f"Diferença ({alvo} menos {base}): {'+' if delta > 0 else ''}R$ {_moeda(delta)}.")
        if b['total'] > 0:
            pct = (delta / b['total'] * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            linhas.append(f"Variação sobre {base}: {'+' if pct > 0 else ''}{_moeda(pct)}%.")
        else:
            linhas.append('Percentual não calculado: o valor da base é zero ou negativo.')
    linhas.append('Antes de impostos, rateio e glosas. Os registros não equivalem necessariamente a atendimentos únicos.')
    return '\n'.join(linhas)
