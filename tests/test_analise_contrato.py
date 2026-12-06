"""Contrato reutilizável: números independentes, erros e fronteiras de dados."""
from copy import deepcopy
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from db.analise_repasse import analisar_repasse
from tests.test_analise_compatibilidade import banco_sintetico

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/analytics-v1.json').read_text(encoding='utf-8'))
REGISTROS = FIXTURE['registros']


def test_contrato_valores_e_variacao():
    original = deepcopy(REGISTROS)
    for row, esperado in zip(REGISTROS, FIXTURE['esperado']['liquidos']):
        r = analisar_repasse(row, quantidade_registros=3).to_dict()
        assert r['atual']['liquido'] == esperado
        assert r['reconciliacao'] == 'conferida'
        assert sum(Decimal(c['valor']) for c in r['atual']['componentes']) == Decimal(esperado)
    r = analisar_repasse(REGISTROS[1], operacao='variacao', anterior=REGISTROS[0], quantidade_registros=3).to_dict()
    assert r['versao_contrato'] == 1
    assert r['delta'] == FIXTURE['esperado']['delta_fevereiro']
    assert r['base']['competencia'] == '2026-01'
    assert r['competencia'] == '2026-02' and r['pagamento_referencia'] == '2026-05'
    assert {c['id']: c['valor'] for c in r['atual']['componentes']} == FIXTURE['esperado']['componentes_fevereiro']
    assert REGISTROS == original


def test_arredondamento_canonico_sem_corrigir_divergencia():
    r = analisar_repasse(REGISTROS[2]).to_dict()
    componentes = {c['id']: c['valor'] for c in r['atual']['componentes']}
    assert componentes['arredondamento_bruto'] == FIXTURE['esperado']['arredondamento_marco']
    r = analisar_repasse(dict(REGISTROS[2], vlr_liquido=0.02)).to_dict()
    assert r['disponibilidade'] == 'divergente'
    assert r['atual'] is None and r['delta'] is None


@pytest.mark.parametrize('valor', [None, 'ruim', float('nan'), float('inf')])
def test_valor_invalido_nao_publica_parcial(valor):
    r = analisar_repasse(dict(REGISTROS[1], vlr_cirurgia=valor)).to_dict()
    assert r['disponibilidade'] == 'invalido'
    assert r['atual'] is None
    json.dumps(r, allow_nan=False)


def test_campo_financeiro_ausente_nao_vira_zero():
    row = dict(REGISTROS[0])
    del row['vlr_glosa']
    assert analisar_repasse(row).disponibilidade == 'invalido'


def test_base_ausente_e_divergente():
    r = analisar_repasse(REGISTROS[1], operacao='variacao')
    assert r.disponibilidade == 'base_ausente'
    assert r.competencia_base == '2026-01' and r.delta is None
    r = analisar_repasse(REGISTROS[1], operacao='variacao', anterior=dict(REGISTROS[0], vlr_liquido=999))
    assert r.disponibilidade == 'base_divergente'
    assert r.base is None and r.delta is None


@pytest.mark.parametrize('alteracao', [{'crm': '22222'}, {'competencia': '2025-12'}])
def test_nao_compara_outro_medico_ou_mes(alteracao):
    r = analisar_repasse(REGISTROS[1], operacao='variacao', anterior=dict(REGISTROS[0], **alteracao))
    assert r.disponibilidade == 'base_incompativel'
    assert r.base is None and r.delta is None


def test_zero_e_negativo_sao_valores_nao_ausencia():
    zero = dict(REGISTROS[0], **{k: 0 for k in REGISTROS[0] if k.startswith('vlr_')})
    negativo = dict(REGISTROS[1], vlr_rateio=230, vlr_liquido=-40)
    r = analisar_repasse(negativo, operacao='variacao', anterior=zero).to_dict()
    assert r['base']['liquido'] == '0.00'
    assert r['atual']['liquido'] == '-40.00' and r['delta'] == '-40.00'
    assert analisar_repasse(None).to_dict()['atual'] is None


def test_cobertura_desconhecida_nao_vira_zero():
    r = analisar_repasse(REGISTROS[0]).to_dict()
    assert r['quantidade_registros'] is None
    assert 'cobertura_nao_avaliada' in r['avisos']
    assert 'sem_detalhamento' not in r['avisos']


@pytest.mark.parametrize('quantidade,aviso', [(0, 'sem_detalhamento'), (4, 'registros_nao_sao_atendimentos')])
def test_cobertura_nao_confirma_atendimentos(quantidade, aviso):
    r = analisar_repasse(REGISTROS[0], operacao='cobertura', quantidade_registros=quantidade).to_dict()
    assert r['reconciliacao'] == 'nao_avaliada'
    assert r['atual'] is None and aviso in r['avisos']


def test_periodo_nao_inventa_pagamento():
    r = analisar_repasse(dict(REGISTROS[0], mes_referencia=''), operacao='periodo').to_dict()
    assert r['pagamento_referencia'] is None
    assert r['atual'] is None
    assert r['avisos'] == ['pagamento_nao_confirma_credito']


def test_saida_nao_exporta_identidade_nem_campos_extras():
    r = analisar_repasse(dict(REGISTROS[0], paciente='PACIENTE PRIVADO', token='SEGREDO')).to_dict()
    encoded = json.dumps(r, ensure_ascii=False, allow_nan=False)
    assert all(text not in encoded for text in ('11111', 'PACIENTE', 'SEGREDO', 'crm', 'token'))


def test_import_independe_de_config_modelo_e_transporte():
    script = """
import sys
class Bloquear:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('bot', 'dotenv', 'anthropic', 'config'):
            raise AssertionError(fullname)
sys.meta_path.insert(0, Bloquear())
from db.analise_repasse import analisar_repasse
assert analisar_repasse(None).disponibilidade == 'ausente'
"""
    env = {k: v for k, v in os.environ.items() if 'API' not in k and not k.startswith('EVOLUTION')}
    subprocess.run([sys.executable, '-c', script], check=True, env=env, capture_output=True, timeout=10)


def test_facade_nao_le_preliminar():
    from bot.analise_repasse import responder_analise
    conn = banco_sintetico([])
    try:
        conn.execute('CREATE TABLE repasses_preliminar AS SELECT * FROM repasses')
        row = REGISTROS[0]
        conn.execute('INSERT INTO repasses_preliminar VALUES (' + ','.join('?' for _ in row) + ')', list(row.values()))
        assert 'Não encontrei repasse consolidado' in responder_analise(conn, '11111', {})
    finally:
        conn.close()
