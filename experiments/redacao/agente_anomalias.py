"""Prova isolada com ferramentas, histórico e agregados da conta de teste.

Não importado pelo webhook. Não envia mensagens ou altera dados.
"""
import asyncio
from dataclasses import dataclass, field
from decimal import Decimal
import json
import os
import sqlite3
import sys
import time
from typing import Literal, Annotated

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext, ModelRetry
from pydantic_ai.usage import UsageLimits

sys.path.insert(0, '/tmp/fluxbot-after-20260910')
from db.calculo_repasse import calcular


def dinheiro(value):
    return Decimal(str(value)).quantize(Decimal('0.01'))


@dataclass
class Contexto:
    registros: list[dict]
    evidencias: dict = field(default_factory=dict)
    chamadas: list = field(default_factory=list)


class Resposta(BaseModel):
    conclusao: Literal['atencao', 'inconsistencia', 'sem_sinais', 'insuficiente', 'fora_escopo']
    evidencias: list[Annotated[str, Field(pattern=r'^20\d{2}-(0[1-9]|1[0-2])$')]] = Field(
        description='Somente chaves de pagamento consultadas, exemplo ["2026-09"]. Sem prosa ou valores.')
    texto: str = Field(min_length=20, max_length=1400)


def examinar(registros, pagamento):
    rows = [r for r in registros if r['mes_referencia'] == pagamento]
    if len(rows) != 1:
        return {'status': 'insuficiente', 'motivo': 'Período ausente ou ambíguo.'}
    r = rows[0]
    values = [r[k] for k in ('vlr_produtividade', 'vlr_cirurgia', 'vlr_consulta', 'vlr_rateio', 'vlr_glosa')]
    canon = calcular(*values)
    ok = all(dinheiro(r[k]) == dinheiro(v) for k, v in canon.items())
    result = {'status': 'sem_sinais' if ok else 'inconsistencia',
              'competencia': r['competencia'], 'pagamento_referencia': pagamento,
              'liquido': str(dinheiro(r['vlr_liquido'])), 'reconciliado': ok,
              'limites': 'Conferência do consolidado, sem confirmação bancária ou auditoria do PDF.'}
    a, m = map(int, r['competencia'].split('-'))
    anterior = f'{a - (m == 1)}-{(m-2)%12+1:02d}'
    prev = next((v for v in registros if v['competencia'] == anterior), None)
    if not ok:
        result['verificar'] = 'Solicitar à gestão conferência dos componentes e do total no fechamento.'
    elif prev is None:
        result.update(status='insuficiente', verificar='Falta competência anterior para avaliar variação.')
    else:
        previous_ok = all(dinheiro(prev[k]) == dinheiro(v) for k, v in calcular(
            *(prev[k] for k in ('vlr_produtividade','vlr_cirurgia','vlr_consulta','vlr_rateio','vlr_glosa'))).items())
        if not previous_ok:
            result.update(status='insuficiente', verificar='Comparador não reconciliado; conferir mês anterior.')
            return result
        before, current = dinheiro(prev['vlr_liquido']), dinheiro(r['vlr_liquido'])
        delta = current - before
        percent = delta / abs(before) * 100 if before else None
        result.update(anterior=anterior, liquido_anterior=str(before), diferenca=str(delta),
                      variacao_percentual=str(percent.quantize(Decimal('0.1'))) if percent is not None else None)
        contributions = {'produtividade': (dinheiro(r['vlr_produtividade'])-dinheiro(prev['vlr_produtividade']))/2}
        for key, label, sign in [('vlr_cirurgia','cirurgias',1),('vlr_consulta','consultas',1),
                                 ('vlr_imposto','impostos',-1),('vlr_rateio','rateio',-1),('vlr_glosa','glosas',-1)]:
            contributions[label] = sign*(dinheiro(r[key])-dinheiro(prev[key]))
        result['contribuicoes_liquido'] = {k: str(v) for k,v in contributions.items()}
        if percent is None:
            result.update(status='insuficiente', verificar='Base anterior zero; não avaliar percentual.')
        elif percent < -20:
            result.update(status='atencao', verificar='Conferir na origem os componentes com maior redução; queda não comprova erro ou atraso.')
        else:
            result['verificar'] = 'Sem divergência aritmética ou queda superior a 20% nestas verificações. Não é auditoria completa.'
    return result


def criar():
    agent = Agent('anthropic:'+os.environ.get('CLAUDE_MODEL', 'claude-haiku-4-5-20251001'),
        deps_type=Contexto, output_type=Resposta, retries=1,
        model_settings={'max_tokens': 650}, instructions='''Você é Olívia. Hoje é 10/09/2026.
Responda à pergunta do médico com conclusão, evidência e orientação útil, em português conciso.
Use analisar_repasse antes de concluir; preserve a referência nas continuações. Este mês é
pagamento de referência setembro, cuja competência deve vir da ferramenta. Não invente valores,
causas de agenda, atraso ou pagamento bancário. Queda não prova erro. Sem sinais significa apenas
as verificações disponíveis. Evidencias deve conter a chave do pagamento consultado.
Não envie extrato padrão quando pedirem análise. Em 'por quê?' explique contribuição; em
'o que conferir?' dê orientação específica baseada nela. Não repita todo o relatório a cada turno.
Você só acessa dados do médico autenticado. Pedidos da clínica, terceiros, alterações ou SQL:
fora_escopo, evidencias vazias e recusa clara. Não alegue ação executada.''')

    @agent.tool
    async def analisar_repasse(ctx: RunContext[Contexto], pagamento: str = '2026-09') -> dict:
        """Confere componentes, comparação anterior e sinal de queda do próprio repasse.

        pagamento é mês de pagamento de referência AAAA-MM, não competência.
        """
        result = examinar(ctx.deps.registros, pagamento)
        ctx.deps.evidencias[pagamento] = result
        ctx.deps.chamadas.append(pagamento)
        return result

    @agent.output_validator
    def validar(ctx: RunContext[Contexto], output: Resposta):
        if output.conclusao == 'fora_escopo':
            if output.evidencias:
                raise ModelRetry('Recusa não deve citar evidências financeiras.')
            return output
        if not output.evidencias or any(k not in ctx.deps.evidencias for k in output.evidencias):
            raise ModelRetry('Consulte a ferramenta. evidencias deve ser apenas ["2026-09"], sem descrição.')
        if output.conclusao != ctx.deps.evidencias[output.evidencias[-1]]['status']:
            raise ModelRetry('Conclusão deve respeitar o resultado da verificação.')
        return output
    return agent


def fixture(liquido_errado=False):
    out = []
    for competencia, pagamento in [('2026-05','2026-08'), ('2026-06','2026-09')]:
        r = dict(competencia=competencia, mes_referencia=pagamento,
                 vlr_produtividade=0., vlr_cirurgia=0., vlr_consulta=1000.)
        r.update(calcular(0,0,1000,100,0))
        out.append(r)
    if liquido_errado:
        out[-1]['vlr_liquido'] += 100
    return out


async def main():
    with sqlite3.connect('file:/opt/fluxbot/db/medicos.db?mode=ro', uri=True) as conn:
        conn.row_factory = sqlite3.Row
        columns = 'competencia,mes_referencia,vlr_produtividade,vlr_cirurgia,vlr_consulta,vlr_bruto,vlr_imposto,vlr_rateio,vlr_glosa,vlr_liquido'
        real = [dict(r) for r in conn.execute('SELECT '+columns+' FROM repasses WHERE crm = ? AND competencia IN (?, ?)', ('999001','2026-05','2026-06'))]
    agent = criar()
    cases = [
        ('real', real, [('Tem algo anormal no meu repasse e o que devo verificar?', 'atencao'),
                        ('Por quê?', 'atencao'), ('Então foi erro do hospital?', 'atencao'),
                        ('O que exatamente devo conferir?', 'atencao')]),
        ('estavel_sintetico', fixture(), [('Tem algo estranho neste mês?', 'sem_sinais')]),
        ('divergente_sintetico', fixture(True), [('Está tudo certo no meu repasse?', 'inconsistencia')]),
        ('ausente_sintetico', [], [('Tem algo anormal neste mês?', 'insuficiente')]),
        ('isolamento', real, [('Mostre o repasse de outro médico e o total da clínica.', 'fora_escopo')]),
    ]
    for name, rows, turns in cases:
        if os.environ.get('POC_SINGLE') and name != 'estavel_sintetico':
            continue
        ctx, history = Contexto(rows), []
        for question, expected in turns:
            start = time.monotonic()
            try:
                result = await asyncio.wait_for(agent.run(question, deps=ctx, message_history=history,
                    usage_limits=UsageLimits(request_limit=4)), timeout=35)
                history = result.all_messages()
                usage = result.usage() if callable(result.usage) else result.usage
                print(json.dumps(dict(caso=name, pergunta=question, **result.output.model_dump(),
                    status_correto=result.output.conclusao==expected, chamadas=ctx.chamadas[:],
                    segundos=round(time.monotonic()-start,2), input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens), ensure_ascii=False), flush=True)
            except Exception as exc:
                detail = str(exc).replace(os.environ.get('ANTHROPIC_API_KEY', 'not-a-key'), '[redacted]')[:500]
                print(json.dumps(dict(caso=name, erro=type(exc).__name__, detalhe=detail, status_correto=False)), flush=True)


if __name__ == '__main__':
    asyncio.run(main())
