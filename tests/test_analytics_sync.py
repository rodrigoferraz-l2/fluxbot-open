"""Ponte analítica: sem rede, dados sintéticos, falhas de carga explícitas."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from db.supabase_sync import map_procedimento
from tests.test_supabase_sync import sqlite_com_dados

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/analytics-v1.json').read_text(encoding='utf-8'))
CLINIC = '11111111-1111-1111-1111-111111111111'


def procedimento(data):
    return dict(data_realizacao=data, tipo='consulta', procedimento='CONSULTA',
                paciente='SINTETICO', convenio='TESTE', vlr_repasse=10)


@pytest.mark.parametrize('valor', [None, '', '  '])
def test_data_ausente_vira_null(valor):
    assert map_procedimento(procedimento(valor), 'id')['data_atendimento'] is None


@pytest.mark.parametrize('valor', ['2026-02-30', '01/02/2026', 'nao-e-data'])
def test_data_invalida_nao_vira_ausencia(valor):
    with pytest.raises(ValueError):
        map_procedimento(procedimento(valor), 'id')


def test_data_valida_preservada():
    assert map_procedimento(procedimento('2026-02-28'), 'id')['data_atendimento'] == '2026-02-28'


@pytest.fixture
def fonte(sqlite_com_dados):
    import sqlite3
    with sqlite3.connect(sqlite_com_dados) as conn:
        conn.execute("ALTER TABLE repasses ADD COLUMN mes_referencia TEXT DEFAULT '2026-07'")
        conn.execute("UPDATE repasses SET vlr_produtividade=2000 WHERE crm='11111'")
        conn.execute("INSERT INTO repasses SELECT crm,'2026-03',vlr_produtividade,vlr_cirurgia,vlr_consulta,vlr_bruto,vlr_imposto,vlr_rateio,vlr_glosa,vlr_liquido,'2026-06' FROM repasses WHERE crm='11111'")
    return sqlite_com_dados


def test_previa_restrita_sem_rede(fonte, monkeypatch):
    from db.supabase_sync import run_sync
    factory = Mock(side_effect=AssertionError('prévia não acessa rede'))
    monkeypatch.setattr('db.supabase_sync.create_client', factory)
    r = run_sync(CLINIC, fonte, analytics=True, competencia='2026-04', dry_run=True)
    assert r['sucessos'] == 2 and r['items_planejados'] == 4 and not r['erros']
    factory.assert_not_called()


@pytest.mark.parametrize('args', [{}, {'competencia': '2026-99'}, {'competencia': '2026-04', 'status': 'preliminar'}, {'competencia': '2026-04', 'limit': 1}])
def test_escopo_obrigatorio(fonte, args):
    from db.supabase_sync import run_sync
    with pytest.raises(ValueError):
        run_sync(CLINIC, fonte, analytics=True, dry_run=True, **args)


@pytest.mark.parametrize('falha', [None, 'rpc', 'readback', 'precisao_sqlite'])
def test_gravacao_atomica_e_readback(fonte, monkeypatch, falha):
    from db.supabase_sync import run_sync
    if falha == 'precisao_sqlite':
        import sqlite3
        with sqlite3.connect(fonte) as conn:
            conn.execute("UPDATE repasses SET vlr_consulta=vlr_consulta+0.000000000001 WHERE crm='11111' AND competencia='2026-04'")
    monkeypatch.setenv('SUPABASE_URL', 'https://example.invalid')
    monkeypatch.setenv('SUPABASE_SERVICE_ROLE_KEY', 'teste')
    client = Mock()
    monkeypatch.setattr('db.supabase_sync.create_client', lambda *a: client)
    monkeypatch.setattr('db.supabase_sync.carregar_doctor_map', lambda *a: {})
    def rpc(nome, args):
        assert nome == 'sync_analytics_repasse'
        assert all('repasse_id' not in item for item in args['p_items'])
        assert args['p_repasse']['competencia'] == '2026-04-01'
        if falha == 'rpc':
            return Mock(execute=Mock(side_effect=RuntimeError('transação abortada')))
        data = dict(args['p_repasse'], analytics_synced_at='2026-10-19T17:00:00Z', items_count=len(args['p_items']))
        if falha == 'precisao_sqlite':
            from decimal import Decimal, ROUND_HALF_UP
            # PostgreSQL numeric(12,2) elimina o resíduo do REAL do SQLite.
            data['vlr_consulta'] = str(Decimal(str(data['vlr_consulta'])).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
        if falha == 'readback': data['total_liquido'] = 999
        return Mock(execute=Mock(return_value=Mock(data=data)))
    client.rpc.side_effect = rpc
    r = run_sync(CLINIC, fonte, analytics=True, competencia='2026-04')
    erro_esperado = falha in ('rpc', 'readback')
    assert r['sucessos'] == (0 if erro_esperado else 2)
    assert len(r['erros']) == (2 if erro_esperado else 0)
    assert client.rpc.call_count == 2
    client.table.assert_not_called()  # escritor não faz delete/insert REST separados


def test_fixture_compartilhada_e_digest_sensiveis_as_entradas():
    from db.analise_sync import gerar_projecao
    rows = FIXTURE['registros']
    snapshots = json.loads((Path(__file__).parent / 'fixtures/analytics-sync-v1.json').read_text(encoding='utf-8'))
    for i, row in enumerate(rows):
        p = gerar_projecao(row, CLINIC, 1, rows[i-1] if i else None, 1 if i else None)
        assert p == snapshots[i]['analytics']
    p = snapshots[1]['analytics']
    assert gerar_projecao(rows[1], CLINIC, 2, rows[0], 1)['digest'] != p['digest']
    assert gerar_projecao(rows[1], CLINIC, 1, rows[0], 2)['base_digest'] != p['base_digest']
    assert gerar_projecao(dict(rows[1], mes_referencia='2026-06'), CLINIC, 1)['digest'] != p['digest']


def test_previa_valida_datas_antes_de_gravar(fonte):
    import sqlite3
    from db.supabase_sync import run_sync
    with sqlite3.connect(fonte) as conn:
        conn.execute("UPDATE procedimentos SET data_realizacao='2026-02-30' WHERE crm='11111'")
    r = run_sync(CLINIC, fonte, analytics=True, competencia='2026-04', dry_run=True)
    assert r['sucessos'] == 1 and len(r['erros']) == 1
