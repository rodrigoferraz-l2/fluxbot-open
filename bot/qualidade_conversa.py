"""Sinais de possível insatisfação; não são prova de erro nem contêm transcrições."""
import hashlib
import json
import re
import time
from bot.procedimento_codigo import _norm

IGNORADOS = {'saudacao', 'ajuda', 'link_painel', 'confirmacao_breve', 'encerramento', 'apoio_conversa'}


def registrar(conn, telefone, texto, resposta, intent, agora=None):
    agora = int(time.time() if agora is None else agora)
    conn.execute('''CREATE TABLE IF NOT EXISTS qualidade_conversa (
        telefone TEXT PRIMARY KEY, tokens TEXT NOT NULL, resposta_hash TEXT NOT NULL,
        atualizado_em INTEGER NOT NULL, ultimo_alerta INTEGER NOT NULL DEFAULT 0,
        sinais INTEGER NOT NULL DEFAULT 0, ultimo_tipo TEXT NOT NULL DEFAULT '')''')
    conn.execute('DELETE FROM qualidade_conversa WHERE atualizado_em < ?', (agora - 30*86400,))
    conn.commit()
    t = _norm(texto).strip(' ?!.,')
    tokens = {hashlib.sha256(w.encode()).hexdigest() for w in re.findall(r'\b\w+\b', t)
              if w not in {'o','a','os','as','de','do','da','eu','meu','meus','e','que','qual','quais'}}
    digest = hashlib.sha256(resposta.encode()).hexdigest()
    # Um lock curto cobre leitura, deduplicação e gravação de estado; sem rede aqui.
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute('SELECT tokens,resposta_hash,atualizado_em,ultimo_alerta,sinais FROM qualidade_conversa WHERE telefone=?', (telefone,)).fetchone()
    tipo = ''
    recente = bool(row and 0 <= agora-row[2] <= 120)
    if recente:
        if re.search(r'^(esquece|esqueca|deixa pra la|deixe para la)\b', t):
            tipo = 'desistencia'
        elif re.search(r'^nao\b.*\b(isso|perguntei|outros?|quis|disse)\b', t):
            tipo = 'correcao_explicita'
        elif intent not in IGNORADOS and len(tokens) >= 3:
            antigos = set(json.loads(row[0]))
            if len(tokens & antigos) / max(1, len(tokens | antigos)) >= 0.7:
                tipo = 'possivel_reformulacao'
            elif digest == row[1] and len(resposta) > 60:
                tipo = 'resposta_repetida'
    ultimo_alerta = row[3] if row else 0
    alertar = bool(tipo and (not ultimo_alerta or agora-ultimo_alerta >= 900))
    total = (row[4] if row else 0) + bool(tipo)
    conn.execute('''INSERT INTO qualidade_conversa VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(telefone) DO UPDATE SET tokens=excluded.tokens,
        resposta_hash=excluded.resposta_hash, atualizado_em=excluded.atualizado_em,
        ultimo_alerta=excluded.ultimo_alerta, sinais=excluded.sinais, ultimo_tipo=excluded.ultimo_tipo''',
        (telefone,json.dumps(sorted(tokens)),digest,agora,agora if alertar else ultimo_alerta,total,tipo))
    conn.commit()
    return {'tipo': tipo, 'alertar': alertar, 'sinais': total}
