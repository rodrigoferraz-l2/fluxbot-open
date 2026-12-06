"""Espelho autorizado para a conta de teste; não envia mensagens nem sincroniza BI."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

ORIGEM = '15485'
DESTINO = '999001'
TABELAS = ('repasses', 'procedimentos', 'glosas')
IGNORAR = {'id', 'crm', 'mensagem_enviada', 'data_envio'}


def conteudo(c, tabela, crm):
    cols = [r[1] for r in c.execute(f'PRAGMA table_info({tabela})') if r[1] not in IGNORAR]
    return Counter(tuple(r) for r in c.execute(f'SELECT {",".join(cols)} FROM {tabela} WHERE crm=?', (crm,)))


def protegidos(c):
    h = hashlib.sha256()
    for tabela in (*TABELAS, 'repasses_preliminar', 'medicos'):
        sql = f'SELECT * FROM {tabela}'
        args = ()
        if tabela != 'medicos':
            sql += ' WHERE crm<>?'; args = (DESTINO,)
        sql += ' ORDER BY ' + ('crm' if tabela == 'medicos' else 'id')
        h.update(repr(c.execute(sql, args).fetchall()).encode())
    return h.hexdigest()


def executar(path, apply=False):
    path = Path(path)
    c = sqlite3.connect(path, timeout=30)
    c.execute('PRAGMA foreign_keys=ON')
    backup = None
    if apply:
        backup = path.parent / ('medicos-before-espelho-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f') + '.db')
        with sqlite3.connect(backup) as b:
            c.backup(b)
        backup.chmod(0o600)
    try:
        c.execute('BEGIN IMMEDIATE')
        assert c.execute('SELECT count(*) FROM medicos WHERE crm IN (?,?)', (ORIGEM, DESTINO)).fetchone()[0] == 2
        assert c.execute('SELECT count(*) FROM repasses WHERE crm=?', (ORIGEM,)).fetchone()[0] > 0
        assert not c.execute('SELECT count(*) FROM repasses_preliminar WHERE crm=?', (DESTINO,)).fetchone()[0], 'Teste tem preliminares: revisar antes'
        before = protegidos(c)
        expected = {t: conteudo(c,t,ORIGEM) for t in TABELAS}
        igual = all(conteudo(c,t,DESTINO) == expected[t] for t in TABELAS)
        if not igual:
            for t in TABELAS:
                cols = [r[1] for r in c.execute(f'PRAGMA table_info({t})') if r[1] != 'id']
                values = ['?' if col == 'crm' else '1' if col == 'mensagem_enviada' else 'NULL' if col == 'data_envio' else col for col in cols]
                c.execute(f'DELETE FROM {t} WHERE crm=?', (DESTINO,))
                c.execute(f'INSERT INTO {t} ({",".join(cols)}) SELECT {",".join(values)} FROM {t} WHERE crm=?', (DESTINO, ORIGEM))
            # Sem período antigo preso no próximo pedido. Cadastro e histórico ficam intactos.
            phones = [r[0] for r in c.execute('SELECT telefone FROM medicos WHERE crm=? UNION SELECT telefone FROM mensagens_log WHERE crm=?',(DESTINO,DESTINO)) if r[0]]
            for phone in phones:
                c.execute('DELETE FROM conversa_contexto WHERE telefone=?',(phone,))
                c.execute('DELETE FROM pendente_disambiguacao WHERE telefone=?',(phone,))
        assert protegidos(c) == before, 'Cadastro ou dados de outro médico mudaram'
        assert all(conteudo(c,t,DESTINO) == expected[t] for t in TABELAS), 'Conteúdo do espelho diverge da origem'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
        report = {'aplicado':apply, 'alteracao_necessaria':not igual, 'origem_preservada':True,
                  'espelho_exato':True, 'contagens':{t:sum(expected[t].values()) for t in TABELAS},
                  'ultima_competencia':c.execute('SELECT max(competencia) FROM repasses WHERE crm=?',(DESTINO,)).fetchone()[0],
                  'backup':str(backup) if backup else None}
        if apply: c.commit()
        else: c.rollback()
        return report
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--db', required=True)
    p.add_argument('--apply', action='store_true')
    a=p.parse_args()
    print(json.dumps(executar(a.db,a.apply),ensure_ascii=False))
