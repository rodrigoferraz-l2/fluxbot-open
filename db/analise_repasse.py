"""Cálculo analítico puro sobre registros já autorizados pelo chamador."""
from dataclasses import replace
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from db.constants import FATOR_SPLIT_MR
from db.calculo_repasse import calcular
from db.analise_contrato import ResultadoAnalise, ValoresRepasse, Operacao

CENTAVO = Decimal('0.01')
RECEITAS = ('Produtividade (parcela do médico)', 'Cirurgias', 'Consultas')
DESCONTOS = ('Impostos', 'Rateio', 'Glosas')
AJUSTE_BRUTO = 'Arredondamento do bruto'
AJUSTE_LIQUIDO = 'Arredondamento do líquido'


def _valor(v):
    d = Decimal(str(v))
    if not d.is_finite():
        raise InvalidOperation
    return d.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _componentes(rep):
    partes = {
        'Produtividade (parcela do médico)': _valor(Decimal(str(rep['vlr_produtividade'])) / Decimal(str(FATOR_SPLIT_MR))),
        'Cirurgias': _valor(rep['vlr_cirurgia']), 'Consultas': _valor(rep['vlr_consulta']),
        'Impostos': -_valor(rep['vlr_imposto']), 'Rateio': -_valor(rep['vlr_rateio']),
        'Glosas': -_valor(rep['vlr_glosa']),
    }

    # Só identifica arredondamento quando TODOS os valores reproduzem o cálculo
    # canônico. Uma divergência pequena, sozinha, não autoriza ajuste.
    canonico = calcular(*(float(rep[k]) for k in ('vlr_produtividade', 'vlr_cirurgia',
                        'vlr_consulta', 'vlr_rateio', 'vlr_glosa')))
    if all(_valor(rep[k]) == _valor(v) for k, v in canonico.items()):
        ajuste_bruto = _valor(rep['vlr_bruto']) - sum(partes[k] for k in RECEITAS)
        ajuste_liquido = _valor(rep['vlr_liquido']) - (_valor(rep['vlr_bruto']) + sum(partes[k] for k in DESCONTOS))
        if ajuste_bruto:
            partes[AJUSTE_BRUTO] = ajuste_bruto
        if ajuste_liquido:
            partes[AJUSTE_LIQUIDO] = ajuste_liquido
    return partes


def _confere(rep, partes):
    bruto = sum(partes[k] for k in RECEITAS) + partes.get(AJUSTE_BRUTO, Decimal(0))
    return bruto == _valor(rep['vlr_bruto']) and sum(partes.values()) == _valor(rep['vlr_liquido'])


def _anterior(mes):
    a, m = map(int, mes.split('-'))
    return f'{a - (m == 1)}-{(m - 2) % 12 + 1:02d}'



def _valores(rep, partes):
    return ValoresRepasse(rep['competencia'], rep.get('mes_referencia') or None,
                         _valor(rep['vlr_bruto']), _valor(rep['vlr_liquido']),
                         tuple(partes.items()))


def analisar_repasse(rep, *, operacao: Operacao = 'composicao', anterior=None,
                     quantidade_registros: int | None = None) -> ResultadoAnalise:
    """Não consulta banco nem autoriza acesso. Recebe apenas registros finais.

    O adaptador escolhe o CRM autenticado e a tabela final. O registro anterior,
    quando fornecido, precisa pertencer ao mesmo CRM e ao mês imediatamente anterior.
    """
    if operacao not in ('composicao', 'variacao', 'cobertura', 'periodo'):
        raise ValueError('Operação analítica não suportada')
    if quantidade_registros is not None and (type(quantidade_registros) is not int or quantidade_registros < 0):
        raise ValueError('Quantidade de registros inválida')
    if rep is None:
        return ResultadoAnalise(operacao, 'ausente')
    avisos = ('pagamento_nao_confirma_credito',)
    if operacao != 'periodo':
        avisos += (('cobertura_nao_avaliada',) if quantidade_registros is None else
                   ('sem_detalhamento',) if not quantidade_registros else
                   ('registros_nao_sao_atendimentos',))
    r = ResultadoAnalise(operacao, 'disponivel', rep['competencia'],
                        rep.get('mes_referencia') or None,
                        quantidade_registros=quantidade_registros, avisos=avisos)
    if operacao in ('periodo', 'cobertura'):
        return r
    try:
        partes = _componentes(rep)
        if not _confere(rep, partes):
            return replace(r, disponibilidade='divergente', reconciliacao='divergente')
        r = replace(r, atual=_valores(rep, partes), reconciliacao='conferida')
        if operacao != 'variacao':
            return r
        mes_base = _anterior(rep['competencia'])
        r = replace(r, competencia_base=mes_base,
                    avisos=avisos + ('causas_operacionais_nao_comprovadas',))
        if anterior is None:
            return replace(r, disponibilidade='base_ausente')
        if (anterior.get('crm') != rep.get('crm') or
                anterior.get('competencia') != mes_base):
            return replace(r, disponibilidade='base_incompativel')
        base = _componentes(anterior)
        if not _confere(anterior, base):
            return replace(r, disponibilidade='base_divergente', reconciliacao='divergente')
        valores_base = _valores(anterior, base)
        return replace(r, base=valores_base, delta=r.atual.liquido - valores_base.liquido)
    except (InvalidOperation, ValueError, TypeError, KeyError, OverflowError):
        return replace(r, disponibilidade='invalido', reconciliacao='invalida',
                       atual=None, base=None, delta=None)
