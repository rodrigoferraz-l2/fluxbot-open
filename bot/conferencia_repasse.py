"""Conferência somente leitura, reutilizável pela conversa e por avaliações."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

from bot.analise_repasse import _anterior, _brl, _componentes, _confere, _valor, _explicar_variacao
from db.calculo_repasse import calcular


@dataclass(frozen=True)
class Conferencia:
    status: str
    competencia: str | None = None
    pagamento: str | None = None
    base: str | None = None
    liquido: Decimal | None = None
    diferenca: Decimal | None = None
    detalhes: int = 0
    motivo: str | None = None
    efeitos: tuple[str, ...] = ()


def _validar(rep):
    partes = _componentes(rep)
    esperado = calcular(*(float(rep[k]) for k in (
        'vlr_produtividade', 'vlr_cirurgia', 'vlr_consulta', 'vlr_rateio', 'vlr_glosa')))
    return partes, _confere(rep, partes) and all(_valor(rep[k]) == _valor(v) for k, v in esperado.items())


def conferir(conn, crm, mes=None, base_periodo='competencia'):
    if not crm:
        return Conferencia('indisponivel', motivo='cadastro')
    if base_periodo not in ('competencia', 'pagamento') or (
            mes is not None and not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', str(mes))):
        return Conferencia('indisponivel', motivo='periodo')
    coluna = 'mes_referencia' if base_periodo == 'pagamento' else 'competencia'
    rows = conn.execute('SELECT * FROM repasses WHERE crm=?' +
                        (f' AND {coluna}=?' if mes else ' ORDER BY competencia DESC LIMIT 1'),
                        (crm, mes) if mes else (crm,)).fetchall()
    if len(rows) != 1:
        return Conferencia('indisponivel', motivo='ambiguo' if rows else 'ausente')
    atual = dict(rows[0])
    comp = atual['competencia']
    if not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', str(comp)):
        return Conferencia('indisponivel', motivo='periodo')
    base = _anterior(comp)
    dados = dict(competencia=comp, pagamento=atual['mes_referencia'], base=base)
    try:
        partes, valido = _validar(atual)
        if not valido:
            return Conferencia('divergencia', motivo='calculo_atual', **dados)
        dados['liquido'] = _valor(atual['vlr_liquido'])
        dados['detalhes'] = conn.execute(
            'SELECT count(*) FROM procedimentos WHERE crm=? AND competencia=?', (crm, comp)).fetchone()[0]
        anterior = conn.execute('SELECT * FROM repasses WHERE crm=? AND competencia=?', (crm, base)).fetchone()
        if anterior is None:
            return Conferencia('limitada', motivo='sem_base', **dados)
        partes_base, valido_base = _validar(dict(anterior))
        if not valido_base:
            return Conferencia('divergencia', motivo='calculo_base', **dados)
        dados['diferenca'] = dados['liquido'] - _valor(anterior['vlr_liquido'])
        dados['efeitos'] = tuple(_explicar_variacao(partes, partes_base, 'explicacao'))
        return Conferencia('conferida' if dados['detalhes'] else 'limitada',
                           motivo=None if dados['detalhes'] else 'sem_detalhes', **dados)
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return Conferencia('indisponivel', motivo='valores_invalidos', **dados)


def responder_conferencia(conn, crm, intent):
    resultado = conferir(conn, crm, intent.get('mes'), intent.get('base_periodo', 'competencia'))
    if resultado.competencia:
        intent.update(mes=resultado.competencia, base_periodo='competencia',
                      resultado_conferencia=resultado.status)
    if resultado.status == 'indisponivel':
        mensagens = {
            'cadastro': 'Não consegui identificar seu cadastro.',
            'periodo': 'Informe um mês válido para conferir o repasse.',
            'ambiguo': 'Há mais de uma competência nesse mês de pagamento. Qual competência você quer conferir?',
            'ausente': 'Não encontrei repasse consolidado para o período solicitado no seu cadastro.',
            'valores_invalidos': 'Há valores inválidos ou ausentes no repasse. A gestão precisa conferir a fonte.',
        }
        return mensagens[resultado.motivo] + ' Não é possível concluir que está tudo normal.'
    escopo = (f'Competência: {resultado.competencia}. '
              f'Mês de pagamento de referência: {resultado.pagamento}.')
    if resultado.status == 'divergencia':
        alvo = 'do mês anterior' if resultado.motivo == 'calculo_base' else 'atual'
        return (f'Encontrei uma divergência no cálculo do repasse {alvo} em relação à regra financeira. '
                'Isso precisa de conferência da gestão antes de atribuir uma causa.\n\n' + escopo)
    linhas = ['Não encontrei divergência nos cálculos que conferi.', escopo]
    if intent.get('formato') == 'direto':
        if resultado.status == 'limitada':
            falta = ('o repasse do mês anterior' if resultado.motivo == 'sem_base'
                     else 'o detalhamento dessa competência')
            linhas.append(f'Mas falta {falta}; a conferência está limitada.')
        linhas.append('Isso não confirma os documentos de origem nem o crédito bancário. '
                      'Não posso garantir ausência de outros problemas.')
        return '\n\n'.join(linhas)
    linhas.append(f'O líquido apurado é {_brl(resultado.liquido)}.')
    if resultado.diferenca is not None:
        if resultado.diferenca:
            direcao = 'aumentou' if resultado.diferenca > 0 else 'diminuiu'
            linhas.append(f'Ele {direcao} {_brl(abs(resultado.diferenca))} em relação à competência {resultado.base}. '
                          'Essa variação, por si só, não comprova erro.')
            linhas.extend(resultado.efeitos)
        else:
            linhas.append(f'O líquido não mudou em relação à competência {resultado.base}.')
    else:
        linhas.append(f'Não há repasse da competência {resultado.base} para conferir a variação mensal.')
    if not resultado.detalhes:
        linhas.append('Falta o detalhamento dessa competência. A gestão precisa conferir essa cobertura; '
                      'isso não significa ausência de atendimentos.')
    linhas.append('Conferi os cálculos registrados, não os documentos de origem nem o crédito bancário. '
                  'Não posso garantir ausência de outros problemas.')
    return '\n\n'.join(linhas)
