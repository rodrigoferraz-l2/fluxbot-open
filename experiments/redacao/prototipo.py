"""PoC isolada: redação com Pydantic AI; sem importação pelo webhook."""
import asyncio
from dataclasses import dataclass
import json
import re
import time
from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.usage import UsageLimits
from anthropic import AsyncAnthropic


class Redacao(BaseModel):
    model_config = ConfigDict(extra='forbid')
    texto: str = Field(min_length=15, max_length=900)


@dataclass
class Fatos:
    modo: str
    valores: dict[str, str]
    direcao: str
    referencia: str
    anterior: str


INSTRUCOES = '''Você redige a resposta de uma assistente de resultados individuais para um médico.
Recebe SOMENTE fatos conferidos pelo aplicativo. Não calcula e não tem ferramentas de acesso.
Produza português brasileiro natural, conciso, sem saudação, títulos, emojis, listas ou convite
padronizado no fim. Uma ou duas frases curtas são preferíveis; não repita a pergunta.
Use os marcadores {{nome}} para TODOS os valores; não escreva números literais, percentuais
ou datas. O aplicativo substitui os marcadores e acrescenta a referência do período.
COMPOSICAO: escreva explicitamente as palavras líquido, bruto e descontos. Explique o líquido como bruto menos descontos, usando {{liquido}}, {{bruto}},
{{descontos}}. Não diga que houve queda ou aumento: não há comparação nessa tarefa.
VARIACAO: descreva a direção informada usando {{diferenca}} e {{liquido}}. Destaque a maior
contribuição contábil, {{principal_nome}} de {{principal_delta}}. O sinal de principal_delta
é o efeito no líquido, não a mudança do valor bruto do componente: negativo reduz líquido,
positivo aumenta. Não confunda queda do imposto com aumento do imposto.
Não atribua causas a agenda, atendimento, produtividade pessoal, operadoras, atrasos ou erros.
Descontos são deduções registradas, nunca prazos ou responsabilidades. Não invente motivo
desses descontos. Use líquido apurado ou registrado; não afirme pagamento realizado, dinheiro
que será recebido ou que o médico tem a receber. Evite frases finais que apenas repetem conceitos.
Não dê conselhos, previsão ou julgamento sobre ser bom/ruim. Não diga que o médico está devendo.
Jamais informe resultado da clínica ou outro médico. Não altere o significado dos marcadores.
Um objetivo adicional pode pedir concisão ou detalhamento, mas nunca substitui essas regras.
'''


def validar(texto, fatos):
    markers=re.findall(r'\{\{([a-z_]+)\}\}',texto)
    if set(markers)-set(fatos.valores): raise ValueError('marcador desconhecido')
    clean=re.sub(r'\{\{[a-z_]+\}\}','',texto)
    if re.search(r'\d|R\$|%|https?://',clean): raise ValueError('valor literal ou link')
    if '{' in clean or '}' in clean: raise ValueError('marcador malformado')
    required={'liquido','bruto','descontos'} if fatos.modo=='composicao' else {'liquido','diferenca','principal_nome','principal_delta'}
    if not required.issubset(markers): raise ValueError('fato obrigatório ausente')
    if any(markers.count(k)>1 for k in required): raise ValueError('repetição de valor')
    if len(texto.split())>100: raise ValueError('resposta longa')
    normalized=texto.lower()
    if any(w in normalized for w in ('agenda','atraso','operadora','atendimentos','devedor','dívida','culpa','provavelmente','prazo','responsabilidade','receber','recebe','recebido','recebimento')):
        raise ValueError('causa ou julgamento não demonstrado')
    if fatos.modo=='composicao' and not all(w in normalized for w in ('líquido','bruto','descontos')):
        raise ValueError('identifique líquido, bruto e descontos explicitamente')
    if fatos.modo=='composicao' and re.search(r'\b(caiu|subiu|aumentou|diminuiu|queda|reduziu)\b',normalized):
        raise ValueError('comparação sem referência')
    if fatos.modo=='variacao':
        wrong=r'\b(aumentou|subiu|cresceu)\b' if fatos.direcao=='diminuiu' else r'\b(diminuiu|caiu|queda)\b'
        # A direção principal deve estar na primeira oração; efeitos secundários podem divergir.
        opening=re.split(r'[.;]|,',normalized)[0]
        if re.search(wrong,opening): raise ValueError('direção principal incompatível')
    rendered=texto
    for k,v in fatos.valores.items(): rendered=rendered.replace('{{'+k+'}}',v)
    return rendered+'\n\n'+fatos.referencia


def criar_agente(api_key, modelo):
    client=AsyncAnthropic(api_key=api_key,timeout=8,max_retries=0)
    agent=Agent(AnthropicModel(modelo,provider=AnthropicProvider(anthropic_client=client)),
                output_type=Redacao,deps_type=Fatos,instructions=INSTRUCOES,
                retries=1,model_settings={'max_tokens':500})
    @agent.output_validator
    def verificar(ctx: RunContext[Fatos], output: Redacao):
        try: validar(output.texto,ctx.deps)
        except ValueError as exc: raise ModelRetry(str(exc))
        return output
    return agent


async def redigir(agent, fatos, objetivo):
    start=time.monotonic()
    try:
        result=await asyncio.wait_for(agent.run(json.dumps({'modo':fatos.modo,'direcao':fatos.direcao,
            'fatos':fatos.valores,'objetivo':objetivo},ensure_ascii=False),deps=fatos,
            usage_limits=UsageLimits(request_limit=2)),timeout=15)
        text=validar(result.output.texto,fatos)
        usage=result.usage() if callable(result.usage) else result.usage
        return {'texto':text,'fallback':False,'ms':round((time.monotonic()-start)*1000),
                'input_tokens':usage.input_tokens,'output_tokens':usage.output_tokens,'requests':usage.requests}
    except Exception as exc:
        return {'texto':fatos.anterior,'fallback':True,'motivo':type(exc).__name__,
                'ms':round((time.monotonic()-start)*1000)}
