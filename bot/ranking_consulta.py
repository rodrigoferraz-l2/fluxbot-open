"""Rankings com critério, direção e período explícitos, restritos ao CRM autenticado."""
import re
from bot.procedimento_codigo import _norm, _classificar_lista_codigo, _CODIGO, _CODIGO_EXPLICITO
from db.codigos import normalizar_cod_proc

INTENTS = {'top_procedimentos', 'top_convenios', 'ranking_codigos'}
PARAMS = ('mes', 'ano', 'tipo', 'limite', 'inverter', 'ordenar_por', 'base_periodo')


def classificar(texto, contexto=None):
    t = _norm(texto).strip(' ?!.,')
    # Variante observada na conversa; não altera números nem tenta corrigir nomes.
    t = re.sub(r'\bcdigo(s?)\b', r'codigo\1', t)
    if re.search(r'\b(?:link|painel|dashboard|power bi|fluxboard)\b', t):
        if re.search(r'\b(?:outro|dr|dra|doutor|doutora|clinica|tope)\b', t):
            return {'intent': 'consulta_exploratoria_invalida'}
        return {'intent': 'link_painel'}
    if _CODIGO.search(t) or _CODIGO_EXPLICITO.search(t):
        return None
    # Pessoas e a ambiguidade médicos/pacientes pertencem ao fluxo semântico.
    if re.search(r'\b(pacientes?|medicos?|quem)\b', t):
        return None
    if re.search(r'\b(repasse|recebi|liquido|descontos?|impostos?|glosas?)\b', t):
        return None
    ctx = contexto or {}
    p = ctx.get('params') or {}
    anterior = ctx.get('intent')
    entidade = ('ranking_codigos' if re.search(r'\bcodigos?\b', t) else
                'top_convenios' if re.search(r'\bconvenios?\b', t) else
                'top_procedimentos' if re.search(r'\b(procedimentos?|atendimentos?|cirurgias?|consultas?)\b', t) else
                anterior if anterior in INTENTS else None)
    ranking = re.search(r'\b(mais|menos|maior|menor|melhor|pior|top|ranking)\b', t)
    codigos_do_ranking = anterior == 'top_procedimentos' and re.search(r'\bcodigos?\b.*\b(des[st]es|procedimentos)\b', t)
    if codigos_do_ranking:
        return {'intent': anterior, **{k: p[k] for k in PARAMS if k in p}, '_escopo_resolvido': True}
    if not ranking or not entidade:
        return None
    if re.search(r'\b(outro|dr|dra|doutor|doutora|medicos?|clinica|tope|hospital|hospitais|paciente|exceto|excluindo)\b', t):
        return {'intent': 'consulta_exploratoria_invalida'}
    if entidade != 'top_convenios' and re.search(r'\b(convenio|operadora)\b', t):
        return {'intent': 'consulta_exploratoria_invalida'}
    criterio = ('media' if 'ticket' in t or 'medio' in t else
                'contagem' if re.search(r'\b(realiz\w*|frequen\w*|quantidade|vezes|atendi\w*)\b', t) else
                'valor' if re.search(r'\b(fatur\w*|rentav\w*|rende\w*|pag\w*|valor\w*)\b', t) else
                p.get('ordenar_por', 'valor'))
    limite = re.search(r'\b(?:top|primeiros?|ultimos?|os|as)\s+(\d{1,3})\b', t)
    n = int(limite[1]) if limite else 1 if re.search(r'\bqual\b', t) else 5
    out = {'intent': entidade, 'ordenar_por': criterio, 'limite': min(max(n, 1), 25),
           'inverter': bool(re.search(r'\b(menos|menor|pior)\b', t)), '_escopo_resolvido': True}
    if re.search(r'\bcirurgias?\b', t):
        out['tipo'] = 'cirurgia'
    elif re.search(r'\bconsultas?\b', t):
        out['tipo'] = 'consulta'
    historico = bool(re.search(r'\b(historico|sempre|todos os meses|todo o periodo)\b', t))
    texto_periodo = re.sub(r'\b(?:do|no) ano\b', 'deste ano', t)
    periodo = _classificar_lista_codigo('codigo 30717027 ' + re.sub(r'\bcompetencia\b', '', texto_periodo))
    if periodo.get('erro_periodo'):
        return {'intent': 'consulta_exploratoria_invalida'}
    for k in ('mes', 'ano'):
        if periodo.get(k):
            out[k] = periodo[k]
    if not out.get('mes') and not out.get('ano') and not historico and anterior in INTENTS:
        out.update({k: p[k] for k in ('mes', 'ano', 'tipo', 'base_periodo') if p.get(k)})
    if entidade == 'ranking_codigos':
        out['base_periodo'] = 'realizacao'
        if not historico and not out.get('mes') and not out.get('ano') and anterior in ('faturamento_por_codigo', 'pacientes_por_codigo'):
            out.update({k: p[k] for k in ('mes', 'ano') if p.get(k)})
    return out


def responder(conn, crm, intent):
    if not crm:
        return 'Não consegui identificar seu cadastro.'
    mes, ano = intent.get('mes'), intent.get('ano')
    if (mes and not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', str(mes))) or (ano and not re.fullmatch(r'20\d{2}', str(ano))):
        return 'Informe um mês ou ano válido para o ranking.'
    criterio = intent.get('ordenar_por') or 'valor'
    if criterio not in ('valor', 'contagem', 'media') or intent.get('convenio') or intent.get('paciente'):
        return 'Não consigo aplicar esse critério ou filtro no ranking. Não vou mostrar um resultado que o ignore.'
    try:
        limite = min(max(int(intent.get('limite') or 5), 1), 25)
    except (TypeError, ValueError):
        return 'Informe uma quantidade válida para o ranking.'
    entidade = intent.get('intent')
    conn.create_function('normalizar_cod_proc', 1, normalizar_cod_proc, deterministic=True)
    grupo = {'top_procedimentos': 'procedimento', 'top_convenios': 'convenio',
             'ranking_codigos': 'normalizar_cod_proc(cod_proc)'}.get(entidade)
    if not grupo:
        return 'Não consegui identificar o ranking solicitado.'
    where, args = 'crm = ?', [crm]
    if entidade == 'top_procedimentos':
        # O import legado grava produtividade sem identificar o procedimento.
        where += """ AND UPPER(TRIM(COALESCE(procedimento, ''))) != 'PRODUTIVIDADE MR'
            AND NOT (LOWER(TRIM(COALESCE(tipo, ''))) = 'produtividade'
                     AND normalizar_cod_proc(cod_proc) = '')"""
    coluna = 'data_realizacao' if entidade == 'ranking_codigos' else 'competencia'
    if mes:
        where += f' AND {coluna} LIKE ?'
        args.append(str(mes) + ('-%' if coluna == 'data_realizacao' else '%'))
    elif ano:
        where += f' AND {coluna} LIKE ?'
        args.append(str(ano) + '-%')
    if intent.get('tipo'):
        if intent['tipo'] not in ('cirurgia', 'consulta', 'produtividade'):
            return 'Não consigo aplicar esse tipo de procedimento.'
        where += ' AND tipo = ?'
        args.append(intent['tipo'])
    where += f" AND {grupo} IS NOT NULL AND LOWER(TRIM({grupo})) NOT IN ('', 'nan', 'none')"
    ordem = {'valor': 'total', 'contagem': 'qtd', 'media': 'media'}[criterio]
    direcao = 'ASC' if intent.get('inverter') else 'DESC'
    rows = conn.execute(f'''SELECT {grupo} AS nome, COUNT(*) AS qtd,
        SUM(vlr_repasse) AS total, AVG(vlr_repasse) AS media,
        GROUP_CONCAT(DISTINCT normalizar_cod_proc(cod_proc)) AS codigos
        FROM procedimentos WHERE {where} GROUP BY {grupo}
        ORDER BY {ordem} {direcao}, nome ASC LIMIT ?''', (*args, limite)).fetchall()
    base = 'Realização' if coluna == 'data_realizacao' else 'Competência'
    escopo = f'{base}: {mes or ano}.' if mes or ano else 'Histórico geral disponível.'
    if intent.get('tipo'):
        escopo += f" Tipo: {intent['tipo']}."
    if entidade == 'top_procedimentos':
        escopo += ' Produtividade agregada ou sem código de procedimento não entra neste ranking; continua no repasse.'
    if not rows:
        return 'Não encontrei registros para esse ranking no seu cadastro.\n' + escopo
    de = {'top_procedimentos': 'procedimentos', 'top_convenios': 'convênios', 'ranking_codigos': 'códigos'}[entidade]
    rotulo = {'valor': 'valor registrado', 'contagem': 'quantidade de registros', 'media': 'valor médio por registro'}[criterio]
    linhas = [f"Ranking de {de} por {rotulo} ({'menor para maior' if direcao == 'ASC' else 'maior para menor'}).", escopo]
    def brl(v):
        return 'R$ ' + f'{float(v or 0):,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')
    for n, row in enumerate(rows, 1):
        linhas.append(f"{n}. {row['nome']}: {row['qtd']} registros; total {brl(row['total'])}; média {brl(row['media'])}.")
        if entidade == 'top_procedimentos' and row['codigos']:
            linhas.append(f"Códigos registrados: {row['codigos']}.")
    linhas.append('Valores antes de impostos, rateio e glosas. Registros não representam necessariamente atendimentos únicos.')
    return '\n'.join(linhas)
