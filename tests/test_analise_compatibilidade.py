"""Respostas capturadas em c45d2be, antes da extração do domínio."""
import json
import sqlite3
from pathlib import Path

import pytest

from bot.analise_repasse import responder_analise


def banco_sintetico(rows, quantidade=0):
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    campos = ('crm', 'competencia', 'mes_referencia', 'vlr_produtividade',
              'vlr_cirurgia', 'vlr_consulta', 'vlr_bruto', 'vlr_imposto',
              'vlr_rateio', 'vlr_glosa', 'vlr_liquido')
    conn.execute('CREATE TABLE repasses (' + ','.join(campos) + ')')
    conn.execute('CREATE TABLE procedimentos (crm, competencia)')
    for row in rows:
        conn.execute('INSERT INTO repasses VALUES (' + ','.join('?' for _ in campos) + ')',
                     [row.get(k) for k in campos])
    conn.executemany('INSERT INTO procedimentos VALUES (?, ?)',
                     [('11111', '2026-02')] * quantidade)
    return conn


CASOS = json.loads((Path(__file__).parent / 'fixtures/analytics-texto-v1.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('caso', CASOS, ids=lambda c: c['nome'])
def test_resposta_e_contexto_legados(caso):
    conn = banco_sintetico(caso['registros'], caso['quantidade'])
    try:
        intent = dict(caso['intent'])
        resposta = responder_analise(conn, caso['crm'], intent)
        texto, separador, link = resposta.partition('\nVer esta análise no painel: ')
        assert texto == caso['resposta']  # texto financeiro legado permanece byte a byte
        if separador:
            modo = caso['intent'].get('modo_analise', 'composicao')
            assert link == f"https://fluxboard.example.com/medico/repasse/{intent['mes']}-01?analise={modo}#analise"
        assert intent == caso['contexto_final']
    finally:
        conn.close()
