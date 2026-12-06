"""Explicações financeiras baseadas em evidências do CRM autenticado."""
from db.analytics_links import link_analise
import re
from decimal import Decimal, InvalidOperation
from bot.procedimento_codigo import _norm, _classificar_lista_codigo
from db.analise_repasse import (
    analisar_repasse, _valor, _componentes, _confere, _anterior,
    RECEITAS, DESCONTOS, AJUSTE_BRUTO, AJUSTE_LIQUIDO,
)

INTENT = 'analise_repasse'
PARAMS = ('mes', 'mes_base', 'modo_analise', 'base_periodo', 'erro_analise')


def classificar_analise(texto, contexto=None):
    t = _norm(texto)
    params = (contexto or {}).get('params') or {}
    anterior = (contexto or {}).get('intent')
    assunto = re.search(r'\b(repasse|recebi|recebido|liquido|resultado|ganhei|descontos?)\b', t)
    motivo = re.search(r'\b(por que|porque|por qual motivo|como|explique|explica|explique-me|entender|entenda)\b', t)
    continuidade = anterior == INTENT and re.fullmatch(r'e (?:por que|porque|os descontos|a diferenca|o detalhamento)\??', t)
    contexto_repasse = anterior in (INTENT, 'dialogo_semantico', 'ultimo_mes', 'mes_especifico', 'campo_isolado')
    pergunta_variacao = bool(motivo and re.search(r'\b(caiu|diminuiu|aumentou|mudou)\b', t) and contexto_repasse)
    # Continuação comum depois de "qual meu repasse?": não repita o Haiku para
    # inferir meses do calendário. O mês atual já está no contexto operacional
    # (ou será resolvido pelo último repasse), e "mês anterior" é a referência.
    variacao_relativa = bool(
        contexto_repasse
        and re.search(r'\b(?:mes anterior|mes passado|periodo anterior)\b', t)
        and re.search(r'\b(?:queda|variacao|compar\w*|diferenca|mudanca)\b', t)
    )
    if not ((assunto and motivo) or continuidade or pergunta_variacao or variacao_relativa):
        return None
    out = {'intent': INTENT, 'modo_analise': 'composicao', 'base_periodo': 'competencia'}
    if re.search(r'\b(outro medico|doutor|doutora|dr|dra)\b', t):
        return dict(out, erro_analise='Posso analisar somente os repasses vinculados ao seu cadastro.')
    if re.search(r'\b(codigo|cod|convenio|hospital|paciente)\b', t):
        return dict(out, erro_analise='Esta análise explica o repasse consolidado. Para faturamento por código ou convênio, use a consulta por código; não há líquido apurado por esses filtros.')
    if re.search(r'\b(sem|nenhum|nao|contradicao|inconsistencia)\b.*\b(atendimentos?|procedimentos?|detalhes|detalhamento)\b', t):
        out['modo_analise'] = 'cobertura'
    elif re.search(r'\b(menos|mais|caiu|queda|diminuiu|aumentou|diferenca|variacao|compar\w*)\b', t) or (continuidade and 'descontos' not in t):
        out['modo_analise'] = 'variacao'
    texto_periodo = re.sub(r'\b(competencia|pagamento)\b', '', t)
    periodo = _classificar_lista_codigo('codigo 30717027 ' + texto_periodo)
    if periodo.get('erro_periodo') or periodo.get('ano'):
        return dict(out, erro_analise='Informe um mês para analisar o repasse, por exemplo: "explique meu repasse da competência maio de 2026".')
    if periodo.get('mes'):
        out['mes'] = periodo['mes']
        if re.search(r'\b(pagamento|pago|recebi|recebido)\b', t):
            out['base_periodo'] = 'pagamento'
    elif params.get('mes') and anterior not in ('pacientes_por_codigo', 'faturamento_por_codigo'):
        out['mes'] = params['mes']
        out['base_periodo'] = params.get('base_periodo', 'competencia')
    return out

def _brl(v):
    return 'R$ ' + format(v, ',.2f').replace(',', '_').replace('.', ',').replace('_', '.')
def _explicar_variacao(partes, base, formato):
    """Resume efeitos contábeis reconciliados, sem inferir causas operacionais."""
    mudancas = sorted(((k, partes.get(k, Decimal(0)) - base.get(k, Decimal(0))) for k in dict.fromkeys((*partes, *base)) if partes.get(k, Decimal(0)) != base.get(k, Decimal(0))),
                      key=lambda item: abs(item[1]), reverse=True)
    if not mudancas:
        return ['Os componentes também permaneceram iguais.']
    positivos = sum((v for _, v in mudancas if v > 0), Decimal(0))
    negativos = -sum((v for _, v in mudancas if v < 0), Decimal(0))
    if positivos and negativos:
        resumo = f'Algumas alterações elevaram o líquido em {_brl(positivos)}; outras o reduziram em {_brl(negativos)}.'
    elif positivos:
        resumo = f'As alterações dos componentes elevaram o líquido em {_brl(positivos)}.'
    else:
        resumo = f'As alterações dos componentes reduziram o líquido em {_brl(negativos)}.'
    if formato == 'direto':
        return [resumo]
    selecionados = mudancas if formato == 'detalhado' else [
        next((item for item in mudancas if item[1] * sinal > 0), None) for sinal in (-1, 1)]
    selecionados = [item for item in selecionados if item is not None]
    linhas = [resumo, 'Contribuição de cada componente:' if formato == 'detalhado' else 'Maiores contribuições em cada direção:']
    for nome, efeito in selecionados:
        desconto = nome in ('Impostos', 'Rateio', 'Glosas')
        aumentou = efeito < 0 if desconto else efeito > 0
        movimento = 'aumento' if aumentou else 'redução'
        linhas.append(f'• {nome}: {"+" if efeito > 0 else "−"}{_brl(abs(efeito))} no líquido ({movimento} do valor registrado).')
    restantes = [v for k, v in mudancas if (k, v) not in selecionados]
    if restantes:
        saldo = sum(restantes)
        linhas.append(f'Demais alterações: {"+" if saldo > 0 else "−"}{_brl(abs(saldo))} no líquido.' if saldo else
                      'As demais alterações se compensaram no líquido.')
    linhas.append('Os registros não comprovam causas operacionais para essas mudanças.')
    return linhas

def responder_analise(conn, crm, intent):
    if intent.get('erro_analise'):
        return intent['erro_analise']
    if not crm:
        return 'Não consegui identificar seu cadastro.'
    mes = intent.get('mes')
    if mes and not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', str(mes)):
        return 'Informe um mês válido no formato AAAA-MM.'
    coluna = 'mes_referencia' if intent.get('base_periodo') == 'pagamento' else 'competencia'
    rows = conn.execute('SELECT * FROM repasses WHERE crm = ?' +
                        (f' AND {coluna} = ?' if mes else ' ORDER BY competencia DESC LIMIT 1'),
                        (crm, mes) if mes else (crm,)).fetchall()
    if not rows:
        return 'Não encontrei repasse consolidado para esse período no seu cadastro. Não é possível explicar valores sem o registro.'
    if len(rows) != 1:
        return 'Há mais de uma competência nesse mês de pagamento. Informe a competência para analisar um repasse por vez.'
    rep = dict(rows[0])
    intent['mes'] = rep['competencia']
    intent['base_periodo'] = 'competencia'
    escopo = f"Competência: {rep['competencia']}. Mês de pagamento de referência: {rep['mes_referencia']}."
    if intent.get('modo_analise') == 'periodo':
        pagamento = rep['mes_referencia'] or 'não informado'
        return (f"Competência: {rep['competencia']}. Mês de pagamento de referência: {pagamento}.\n\n"
                'Competência é o período do relatório analisado. O mês de pagamento de referência '
                'não confirma um crédito bancário efetivo.')
    n = conn.execute('SELECT count(*) FROM procedimentos WHERE crm = ? AND competencia = ?', (crm, rep['competencia'])).fetchone()[0]
    cobertura = ('Existe repasse consolidado, mas não há procedimentos detalhados vinculados a essa competência no seu cadastro. '
                 'Isso não significa que você não realizou atendimentos. A gestão precisa conferir o detalhamento.' if not n else
                 f'Encontrei {n} registros detalhados nessa competência; essa contagem não comprova conciliação nem representa atendimentos únicos.')
    if intent.get('modo_analise') == 'cobertura':
        return cobertura + '\n\n' + escopo
    modo = intent.get('modo_analise')
    operacao = modo if modo in ('composicao', 'variacao') else 'composicao'
    anterior = None
    if operacao == 'variacao':
        try:
            mes_base = _anterior(rep['competencia'])
        except (InvalidOperation, ValueError, TypeError):
            return 'Há valores inválidos ou ausentes no repasse. Solicite conferência à gestão.\n' + escopo
        anterior = conn.execute('SELECT * FROM repasses WHERE crm = ? AND competencia = ?',
                                (crm, mes_base)).fetchone()
    resultado = analisar_repasse(rep, operacao=operacao,
                                anterior=dict(anterior) if anterior is not None else None,
                                quantidade_registros=n)
    if resultado.disponibilidade == 'divergente':
        return 'Os componentes registrados não reconciliam com o total do repasse. Solicite conferência à gestão antes de atribuir uma causa.\n' + escopo
    if resultado.disponibilidade == 'invalido':
        return 'Há valores inválidos ou ausentes no repasse. Solicite conferência à gestão.\n' + escopo
    if resultado.disponibilidade == 'base_ausente':
        return f'Encontrei o repasse de {rep["competencia"]}, mas não o de {resultado.competencia_base}. Não consigo explicar uma variação entre esses meses.\n' + escopo
    if resultado.disponibilidade in ('base_divergente', 'base_incompativel'):
        return 'O repasse do mês anterior não reconcilia com seus componentes. Solicite conferência à gestão.\n' + escopo
    partes = dict(resultado.atual.componentes)
    liquido = resultado.atual.liquido
    if intent.get('modo_analise') == 'variacao':
        mes_base = resultado.competencia_base
        base = dict(resultado.base.componentes)
        delta = resultado.delta
        direcao = 'aumentou' if delta > 0 else 'diminuiu' if delta < 0 else 'não mudou'
        linhas = [f'O líquido {direcao}' + (f' {_brl(abs(delta))}' if delta else '') + f' em relação à competência {mes_base}.', escopo,
                  f'Anterior: {_brl(resultado.base.liquido)}. Atual: {_brl(liquido)}.', 'Contribuição de cada componente para a diferença:']
        if intent.get('dialogo_semantico'):
            linhas.pop()  # O resumo define seu próprio nível de detalhamento.
            linhas.extend(_explicar_variacao(partes, base, intent.get('formato', 'explicacao')))
        else:
            for nome, valor in sorted(((k, partes.get(k, Decimal(0)) - base.get(k, Decimal(0))) for k in dict.fromkeys((*partes, *base))), key=lambda item: abs(item[1]), reverse=True):
                if valor:
                    linhas.append(f'• {nome}: {"+" if valor > 0 else "−"}{_brl(abs(valor))} no líquido.')
            if not delta and partes == base:
                linhas.append('Os componentes também permaneceram iguais.')
            linhas.append('Essas são contribuições numéricas. Os registros não comprovam causas como mudança de agenda ou atraso de convênio.')
    else:
        if intent.get('dialogo_semantico'):
            bruto = resultado.atual.bruto
            descontos = -sum(partes[k] for k in DESCONTOS)
            formato = intent.get('formato', 'explicacao')
            if formato == 'direto':
                resumo = f'Seu líquido ficou em {_brl(liquido)}: {_brl(bruto)} de bruto menos {_brl(descontos)} de descontos.'
            else:
                resumo = f'Do seu bruto de {_brl(bruto)}, foram descontados {_brl(descontos)}. O líquido apurado ficou em {_brl(liquido)}.'
            linhas = [resumo, escopo]
            if formato == 'detalhado':
                linhas.append('Composição do bruto:')
                linhas += [f'• {nome}: {_brl(valor)}.' for nome, valor in partes.items() if nome in RECEITAS or nome == AJUSTE_BRUTO]
                linhas.append('Descontos registrados:')
                linhas += [f'• {nome}: {_brl(-valor)}.' for nome, valor in partes.items() if nome in DESCONTOS]
            elif formato != 'direto' or intent.get('discriminar_descontos'):
                # O conteúdo pedido neste turno prevalece sobre a brevidade.
                linhas.append('Os descontos são: ' + '; '.join(
                    f'{nome.lower()} de {_brl(-valor)}' for nome, valor in partes.items() if nome in DESCONTOS) + '.')
        else:
            linhas = [f'Seu líquido de {_brl(liquido)} resulta das receitas menos os descontos registrados.', escopo]
            linhas += [f'• {nome}: {"−" if valor < 0 else ""}{_brl(abs(valor))}.' for nome, valor in partes.items()]
            linhas.append(f'Bruto registrado: {_brl(resultado.atual.bruto)}. Líquido: {_brl(liquido)}.')
    if intent.get('modo_analise') != 'variacao' and intent.get('dialogo_semantico'):
        for chave in (AJUSTE_BRUTO, AJUSTE_LIQUIDO):
            if chave in partes and not (chave == AJUSTE_BRUTO and intent.get('formato') == 'detalhado'):
                linhas.append(f'{chave}: {"+" if partes[chave] > 0 else "−"}{_brl(abs(partes[chave]))}, reproduzido pelo cálculo original.')
    if not n and not intent.get('omitir_aviso_cobertura'):
        linhas.append(cobertura)
    texto = '\n\n'.join(linhas[:2]) + '\n' + '\n'.join(linhas[2:])
    return texto + f'\nVer esta análise no painel: {link_analise(rep["competencia"], operacao)}'
