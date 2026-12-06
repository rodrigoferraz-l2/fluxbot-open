"""Respostas verificáveis para dúvidas de conceito e continuidade financeira."""
import re
from bot.procedimento_codigo import _norm, _classificar_lista_codigo, _MESES
from db.codigos import normalizar_cod_proc

INTENT = 'esclarecimento_financeiro'
SEM_BAIXAS = ('Tenho registros de faturamento e referências de pagamento, mas não tenho '
              'confirmação bancária de quais valores já foram recebidos. Por isso, não consigo '
              'separar valores pagos de valores ainda a receber. A gestão pode confirmar essas baixas.')


def classificar(texto, contexto=None):
    t = _norm(texto).strip(' ?!.,')
    p = (contexto or {}).get('params') or {}
    anterior = p.get('assunto') if (contexto or {}).get('intent') == INTENT else None
    if anterior == 'cirurgia_ambigua':
        if t in ('valor', 'o valor', 'quanto', 'valor faturado'):
            return {'intent':INTENT, 'assunto':'cirurgia', **{k:p[k] for k in ('mes',) if p.get(k)}}
        if t in ('mes', 'meses', 'os meses', 'quando', 'datas'):
            return {'intent':INTENT, 'assunto':'meses_cirurgia'}
    if t in ('ok','certo','tudo bem') and not p.get('pendencia'):
        return {'intent':'confirmacao_breve'}
    if re.fullmatch(r'(?:faca |mostre |me mostre )?(?:um |o )?comparativo de todos os meses',t):
        return {'intent':INTENT,'assunto':'evolucao'}
    if re.search(r'\b(?:producao|receita|faturamento|resultado) (?:total |geral )?da clinica\b',t) or re.search(r'\btotal da clinica\b',t):
        return {'intent':'dialogo_semantico','objetivo':'escopo_clinica'}
    if re.search(r'\b(?:recebi|recebemos|foi pago|foi recebido)\b.*\bpaciente\b', t):
        return {'intent': INTENT, 'assunto': 'baixa_paciente', **{k:p[k] for k in ('mes',) if p.get(k)}}
    if not texto.rstrip().endswith('?') and re.fullmatch(r'(?:(?:esses|estes|isso|isto) )?(?:eu )?ja recebi', t):
        return {'intent': INTENT, 'assunto': 'recebimento_informado'}
    if re.search(r'\ba receber\b|\bainda nao recebi\b|\bja recebi\b|\bja foram (?:pagos|recebidos)\b', t):
        return {'intent': INTENT, 'assunto': 'baixas_repetidas' if anterior in ('baixas', 'baixas_repetidas') else 'baixas'}
    if re.fullmatch(r'(?:quando voce fala |o que (?:e|significa) |explique (?:a )?)participacao(?:,? o que quer dizer)?(?:\?? explique melhor,? por favor)?', t):
        return {'intent': INTENT, 'assunto': 'participacao'}
    if re.fullmatch(r'(?:sera pago (?:que|em qual) mes|(?:e )?esse (?:repasse )?(?:sera pago quando|paga quando))',t):
        return {'intent': INTENT, 'assunto': 'referencia', **{k:p[k] for k in ('mes','base_periodo') if p.get(k)}}
    if re.fullmatch(r'(?:no caso )?esse (?:repasse )?(?:sera )?pago em (?:'+'|'.join(_MESES)+r')',t):
        return {'intent':INTENT,'assunto':'referencia',**{k:p[k] for k in ('mes','base_periodo') if p.get(k)}}
    if re.fullmatch(r'quando (?:eu )?faturei (?:por|com|em) cirurgias?',t):
        return {'intent':INTENT,'assunto':'cirurgia_ambigua',**{k:p[k] for k in ('mes',) if p.get(k)}}
    if re.fullmatch(r'quanto (?:eu )?faturei (?:por|com|em) cirurgias?',t):
        return {'intent':INTENT,'assunto':'cirurgia',**{k:p[k] for k in ('mes',) if p.get(k)}}
    ciclo=re.search(r'\bproducao de ('+'|'.join(_MESES)+r')\b',t)
    if ciclo and re.search(r'\b(pago|paga|feito|pagamento)\b',t):
        from datetime import date
        ano=re.search(r'\b20\d{2}\b',t)
        return {'intent':INTENT,'assunto':'ciclo','mes':f'{ano[0] if ano else date.today().year}-{_MESES[ciclo[1]]:02d}'}
    if re.fullmatch(r'(?:um |o |me (?:mande|mostre) (?:um |o )?)?(?:relatorio|detalhe|detalhamento) de glosas',t) and p.get('ano'):
        return {'intent':'campo_isolado','campo':'glosa','ano':p['ano'],'total_geral':True}
    if re.search(r'\b(?:quais (?:os )?codigos|list[ae] (?:os |meus )?codigos)\b',t):
        if re.search(r'\b(convenio|hospital|paciente|exceto|excluindo|somente|apenas)\b',t):
            return {'intent':INTENT,'assunto':'filtro_codigos'}
        periodo=_classificar_lista_codigo('codigo 30717027 '+re.sub(r'\b(?:no |do |o )?ultimo mes\b','',t))
        out={'intent':INTENT,'assunto':'codigos'}
        if periodo.get('erro_periodo') or periodo.get('ano'):
            out['assunto']='periodo_codigos';return out
        if periodo.get('mes'):out['mes']=periodo['mes']
        elif 'ultimo mes' not in t and p.get('mes') and (contexto or {}).get('intent') not in ('pacientes_por_codigo','faturamento_por_codigo'):
            out['mes']=p['mes']
        return out
    if re.search(r'\b(?:capaz|consegue|pode)\b.*\b(?:paciente)\b.*\b(?:codigo)\b',t):
        return {'intent':INTENT,'assunto':'ajuda_codigo'}
    return None


def responder(conn, crm, intent):
    if not crm:return 'Não consegui identificar seu cadastro.'
    assunto=intent.get('assunto')
    if assunto=='baixas':return SEM_BAIXAS
    if assunto=='baixas_repetidas':
        return 'Ainda não consigo determinar o saldo a receber sem as baixas bancárias. Para confirmar o que falta, peça ao administrativo a conciliação dos pagamentos. Posso consultar o faturamento de uma competência que você indicar.'
    if assunto=='recebimento_informado':
        return 'Entendi: você informa que esses valores já foram recebidos. Não alterei os registros financeiros nem confirmei uma baixa bancária. Se quiser conferir outros valores, indique a competência; para saber o saldo pendente, é necessária a conciliação do administrativo.'
    if assunto=='cirurgia_ambigua':
        return 'Você quer saber o valor faturado em cirurgias ou os meses em que houve faturamento? Pode responder "valor" ou "meses".'
    if assunto=='meses_cirurgia':
        rows=conn.execute('SELECT competencia FROM repasses WHERE crm=? AND vlr_cirurgia != 0 ORDER BY competencia', (crm,)).fetchall()
        if not rows:
            return 'Não encontrei repasses com valor de cirurgia diferente de zero no seu histórico. Isso não comprova ausência de cirurgias realizadas.'
        return ('Competências com faturamento de cirurgias no seu histórico: ' + ', '.join(r[0] for r in rows) +
                '. São meses de competência, não datas de realização nem confirmação de recebimento bancário.')
    if assunto=='participacao':
        return ('No extrato, participação é a porcentagem do seu bruto que vem de cada origem: '
                'produtividade, cirurgias e consultas. A produtividade considera somente a sua parcela. '
                'Não é uma comparação com outros médicos nem com o faturamento total da clínica.')
    if assunto=='ajuda_codigo':return 'Sim. Informe o código do procedimento para eu buscar os pacientes nos seus registros. Você também pode indicar o mês de realização.'
    if assunto in ('filtro_codigos','periodo_codigos'):
        return 'Consigo listar seus códigos por competência, um mês por vez. Informe a competência sem filtros adicionais.'
    if assunto=='evolucao':
        from bot.analise_repasse import _brl, _valor
        rows=conn.execute('SELECT competencia,vlr_liquido FROM repasses WHERE crm=? ORDER BY competencia',(crm,)).fetchall()
        if not rows:return 'Não encontrei repasses registrados no seu cadastro.'
        linhas=['Seu líquido por competência — histórico disponível:'];anterior=None
        for comp,valor in rows:
            valor=_valor(valor);linha=f'• {comp}: {_brl(valor)}'
            if anterior is not None:
                delta=valor-anterior;linha+=f' ({"+" if delta>=0 else "−"}{_brl(abs(delta))} versus o registro anterior)'
            linhas.append(linha);anterior=valor
        return '\n'.join(linhas)
    mes=intent.get('mes')
    if mes and not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])',str(mes)):return 'Informe uma competência válida.'
    if assunto=='baixa_paciente':
        total=conn.execute('SELECT count(*) FROM procedimentos WHERE crm=?'+(' AND competencia=?' if mes else ''),(crm,mes) if mes else (crm,)).fetchone()[0]
        cobertura=('Não tenho procedimentos detalhados nesse período para confirmar a presença desse paciente. Isso não comprova ausência de atendimento. ' if not total else '')
        return cobertura+SEM_BAIXAS
    if assunto=='ciclo':
        ano,m=map(int,mes.split('-'));n=ano*12+m-1+3
        return f'A produção da competência {mes} tem mês de pagamento de referência {n//12}-{n%12+1:02d}. Essa referência não confirma que o crédito já ocorreu.'
    if assunto=='cirurgia':
        row=conn.execute('SELECT competencia,vlr_cirurgia FROM repasses WHERE crm=?'+(' AND competencia=?' if mes else ' ORDER BY competencia DESC LIMIT 1'),(crm,mes) if mes else (crm,)).fetchone()
        if not row:return 'Não encontrei repasse para confirmar o faturamento de cirurgias nesse período.'
        from bot.analise_repasse import _brl, _valor
        intent['mes']=row[0]
        return f'Cirurgias no seu repasse da competência {row[0]}: {_brl(_valor(row[1]))}, antes dos descontos. O registro não confirma recebimento bancário.'
    if assunto=='referencia':
        coluna='mes_referencia' if intent.get('base_periodo')=='pagamento' else 'competencia'
        rows=conn.execute('SELECT competencia,mes_referencia FROM repasses WHERE crm=?'+
                         (f' AND {coluna}=?' if mes else ' ORDER BY competencia DESC LIMIT 1'),(crm,mes) if mes else (crm,)).fetchall()
        if len(rows)!=1:return 'Não consegui identificar um único repasse. Informe a competência que deseja consultar.'
        intent.update(mes=rows[0][0],base_periodo='competencia')
        return f'O repasse da competência {rows[0][0]} tem mês de pagamento de referência {rows[0][1]}. Não tenho confirmação de que o crédito já ocorreu.'
    if assunto=='codigos':
        if not mes:
            row=conn.execute('SELECT max(competencia) FROM procedimentos WHERE crm=?',(crm,)).fetchone();mes=row[0]
        if not mes:return 'Não encontrei procedimentos detalhados no seu cadastro para listar os códigos.'
        rows=conn.execute('SELECT cod_proc FROM procedimentos WHERE crm=? AND competencia=?',(crm,mes)).fetchall()
        if not rows:return f'Não encontrei procedimentos detalhados na competência {mes}. Isso não confirma ausência de atendimentos.'
        grupos={}
        for row in rows:
            cod=normalizar_cod_proc(row[0])
            if cod:grupos[cod]=grupos.get(cod,0)+1
        if not grupos:return f'Os registros da competência {mes} não têm códigos identificados.'
        intent['mes']=mes
        itens=sorted(grupos.items(),key=lambda item:(-item[1],item[0]))
        return f'Códigos nos seus registros — competência {mes}:\n'+ '\n'.join(f'• {cod}: {qtd} registro{"s" if qtd != 1 else ""}.' for cod,qtd in itens)+ '\nCada registro representa um procedimento, não necessariamente um atendimento único.'
    return 'Não consegui confirmar essa informação com os dados disponíveis.'
