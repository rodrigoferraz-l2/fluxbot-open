"""Controles explícitos precedem consultas de dados."""
import re
import unicodedata


def classificar_controle(texto):
    t = ''.join(c for c in unicodedata.normalize('NFD', texto.lower())
                if not unicodedata.combining(c))
    t = re.sub(r'[!?.,:;]+', ' ', t)
    t = ' '.join(t.split())
    if re.fullmatch(r'(?:por favor )?(?:esquece|esqueca|deixa pra la|deixe para la|nao outros codigos)(?: por favor)?', t):
        return {'intent': 'cancelar_consulta'}
    if re.fullmatch(r'(?:por favor )?(?:cancela|cancelar|cancele|para|parar|pare|encerra|encerrar|encerre) (?:a |essa |esta |esse |este )?(?:analise|consulta|comparacao|conversa)(?: por favor)?', t):
        return {'intent': 'cancelar_consulta'}
    if re.match(r'^/?(parar|cancelar|sair|stop|descadastrar|opt[ -]?out)\b', t) or re.search(
            r'\bnao\s+(?:quero|desejo)\s+mais\s+receber\b|\bpare\s+de\s+(?:me\s+)?(?:enviar|mandar)\b', t):
        return {'intent': 'opt_out', 'mes': None, 'paciente': None, 'resposta_direta': None}
    negou_gestao = re.search(r'\bnao\s+(?:quero|preciso|desejo)\s+(?:de\s+)?falar\b', t)
    if not negou_gestao and (re.search(
            r'\b(?:falar|conversar)\s+com\s+(?:(?:a|o|um|uma)\s+)?(?:gestao|humano|humana|atendente|equipe|administrativo)\b|\batendimento\s+humano\b', t)
            or re.match(r'^/?preciso\s+de\s+ajuda\b', t)):
        return {'intent': 'escalacao_humana', 'mes': None, 'paciente': None, 'resposta_direta': None}
    if re.match(r'^/?(?:menu|comandos|opcoes|ajuda)\b', t):
        return {'intent': 'ajuda', 'mes': None, 'paciente': None, 'resposta_direta': None}
    if re.fullmatch(r'(?:muito )?obrigad[oa]|valeu|ate (?:mais|logo)|nao esta tudo bem|vou falar contigo no teu', t):
        return {'intent': 'encerramento'}
    return None
