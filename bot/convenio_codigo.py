"""Filtros de convênio resolvidos apenas nos registros do médico autenticado."""
import re
import unicodedata


def normalizar_convenio(texto):
    t = ''.join(c for c in unicodedata.normalize('NFD', str(texto or '').lower())
                if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', t).split())


def extrair_convenio(t, opcoes=()):
    """Retorna nome solicitado, texto restante, remoção explícita e erro de filtro."""
    limpar = re.search(r'\b(?:todos os convenios|todos convenios|qualquer convenio|sem filtro de convenio)\b', t)
    if limpar:
        return None, (t[:limpar.start()] + ' ' + t[limpar.end():]).strip(), True, False
    if re.search(r'\b(?:exceto|excluindo|menos)\b|\bsem\s+(?:unimed|bradesco|convenio)\b', t):
        return None, t, False, True
    # Resposta à desambiguação: somente uma das opções já oferecidas.
    for opcao in opcoes or ():
        if normalizar_convenio(t) == normalizar_convenio(opcao):
            return normalizar_convenio(opcao), '', False, False
    inicio = re.search(r'\b(?:(?:so|somente|apenas)\s+)?(?:(?:do|da|pelo|pela|no|na)\s+)?(?:convenio|operadora)\s*:?\s+', t)
    if not inicio:
        inicio = re.search(r'\b(?:so|somente|apenas)\s+(?:(?:da|do|pelo|pela)\s+)?', t)
        if inicio and re.match(r'(?:total|faturamento|pacientes?|hospital|hospitais)\b', t[inicio.end():]):
            inicio = None
    if inicio:
        a, nome_inicio = inicio.start(), inicio.end()
    else:
        inicio = re.search(r'\b(?:(?:da|do|pela|pelo)\s+)?(?=(?:real bradesco|bradesco|unimed|sulamerica|sul america|geap|assefaz|cassi|amil|hapvida|mediservice)\b)', t)
        if not inicio:
            if re.search(r'\b(?:convenio|operadora)\s*:?$', t):
                return '', t, False, True
            return None, t, False, False
        a, nome_inicio = inicio.start(), inicio.end()
    restante = t[nome_inicio:]
    fim = re.search(r'\s+(?:em|no mes|no ano|para|desde|entre|ate|codigo|cod\.?|procedimento)\b', restante)
    b = nome_inicio + fim.start() if fim else len(t)
    nome = normalizar_convenio(t[nome_inicio:b])
    # Não escolher silenciosamente o primeiro de vários convênios.
    if not nome or re.search(r'\b(?:e|ou|exceto|excluindo)\b', nome):
        return None, t, False, True
    return nome, (t[:a] + ' ' + t[b:]).strip(), False, False


class ConvenioNaoResolvido(ValueError):
    def __init__(self, mensagem, opcoes=()):
        super().__init__(mensagem)
        self.opcoes = list(opcoes)


def resolver_convenio(conn, where, params, pedido):
    """Sem aliases globais; diferença de nome exige escolha quando ambígua."""
    if pedido is None:
        return None
    chave = normalizar_convenio(pedido)
    if not chave:
        raise ConvenioNaoResolvido('Informe o nome do convênio.')
    catalogo = {}
    for row in conn.execute('SELECT DISTINCT convenio FROM procedimentos WHERE ' + where, params):
        nome = row[0]
        normalizado = normalizar_convenio(nome)
        if normalizado and normalizado not in ('nan', 'none', 'null'):
            catalogo.setdefault(normalizado, str(nome).strip())
    if chave in catalogo:
        return catalogo[chave]
    tokens = set(chave.split())
    candidatos = sorted(nome for k, nome in catalogo.items() if tokens.issubset(set(k.split())))
    if len(candidatos) == 1:
        return candidatos[0]
    if len(candidatos) > 1:
        opcoes = candidatos[:8]
        texto = ('Encontrei mais de um convênio com esse nome nos seus registros deste código e período. '
                 'Informe o nome completo, por exemplo "convênio NOME":\n' + '\n'.join('• ' + n for n in opcoes))
        if len(candidatos) > len(opcoes):
            texto += '\nHá outras opções; informe um nome mais específico.'
        raise ConvenioNaoResolvido(texto, opcoes)
    raise ConvenioNaoResolvido('Não encontrei esse convênio nos seus registros deste código e período. Confira o nome ou diga "todos os convênios" para remover o filtro.')
