"""Esclarecimentos curtos com estado validado, sem gerar fatos financeiros."""
import re
from bot.procedimento_codigo import _norm

INTENT = 'apoio_conversa'


def classificar(texto, contexto=None):
    t = _norm(texto).strip(' ?!.,')
    p = (contexto or {}).get('params') or {}
    if t in ('ia testar', 'vou testar', 'estou testando', 'so testando', 'era so um teste'):
        return {'intent': INTENT, 'motivo': 'teste'}
    if t in ('entendi', 'perfeito', 'beleza', 'combinado', '👍', '👌'):
        return {'intent': INTENT, 'motivo': 'pendencia' if p.get('pendencia') else 'confirmacao'}
    if re.fullmatch(r'\d', t):
        return {'intent': INTENT, 'motivo': 'numero'}
    if re.fullmatch(r'(?:me )?(?:mostra|mostre|quero ver)(?: o)?(?: de)? outros meses', t):
        return {'intent': INTENT, 'motivo': 'periodo'}
    return None


def esclarecer(contexto=None, motivo=None, falhas=0):
    p = (contexto or {}).get('params') or {}
    anterior = (contexto or {}).get('intent')
    if motivo == 'teste':
        return 'Pode testar. Faça a pergunta como faria normalmente; eu consulto os seus registros.'
    if motivo == 'confirmacao':
        return 'Certo.'
    if p.get('pendencia') == 'confirmar_pacientes':
        return 'Você quer consultar os pacientes que aparecem mais nos seus registros?'
    if p.get('pendencia') == 'esclarecer_referencia':
        return 'Você quer entender os descontos ou comparar com o mês anterior?'
    if motivo == 'numero':
        return 'A que esse número se refere? Pode escrever o que deseja consultar.'
    if motivo == 'periodo':
        return 'Qual mês e ano você quer consultar?'
    if falhas >= 2:
        if falhas % 2 == 0:
            return 'Não consegui resolver essa pergunta. Pode dizer qual informação faltou na resposta anterior?'
        return 'Ainda não consegui resolver. Você pode iniciar outra consulta ou procurar o administrativo da clínica para revisar este pedido.'
    if falhas:
        return 'Ainda não consegui identificar a consulta. Pode escrever a pergunta completa, incluindo o período?'
    if anterior in ('pacientes_por_codigo', 'faturamento_por_codigo'):
        return 'O que deseja ver sobre esse código: os pacientes ou o faturamento nos seus registros?'
    if anterior == 'buscar_paciente':
        return 'Qual informação sobre esse paciente você quer conferir?'
    if anterior == 'dialogo_semantico' and p.get('objetivo') == 'escopo_clinica':
        return 'Posso consultar somente os seus resultados. Qual informação do seu repasse você quer ver?'
    if anterior in ('analise_repasse', 'dialogo_semantico', 'mes_especifico', 'ultimo_mes', 'campo_isolado'):
        return 'Qual parte do seu repasse você quer entender melhor?'
    if anterior in ('procedimentos_mes', 'procedimentos_ano', 'top_procedimentos'):
        return 'O que você quer conferir nessa consulta de procedimentos?'
    return 'O que você gostaria de conferir nos seus resultados?'
