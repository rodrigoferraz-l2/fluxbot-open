"""Finaliza junho com rateio autorizado de 788,14 e glosa zero confirmada.

Executar primeiro sem --apply. Não envia mensagens. Mantém backup e valida
componentes por médico, detalhes e competências anteriores.
"""
import argparse
import hashlib
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import openpyxl
import requests
from dotenv import load_dotenv
from supabase import create_client

ROOT = Path('/opt/fluxbot')
WORK = ROOT / 'work/rateio-junho-20260909'
COMP = '2026-06'
DATE = '2026-06-01'
CLINIC = '11111111-1111-1111-1111-111111111111'
RATE = Decimal('788.14')
sys.path.insert(0, str(ROOT / 'db'))
load_dotenv(ROOT / '.env')
from import_repasses import calcular_variacao
from supabase_sync import map_repasse, map_procedimento
from atualizar_db_sharepoint import get_token, get_site_id


def cents(value):
    return Decimal(str(value)).quantize(Decimal('.01'))


def connect(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    return c


def rows(c, table):
    return [dict(r) for r in c.execute(f'SELECT * FROM {table} WHERE competencia=?', (COMP,))]


def history(c):
    return {t: hashlib.sha256(repr([tuple(r) for r in c.execute(
        f'SELECT * FROM {t} WHERE competencia<>? ORDER BY id', (COMP,))]).encode()).hexdigest()
        for t in ('repasses', 'repasses_preliminar', 'procedimentos', 'glosas')}


def board_rows(sb):
    return sb.table('repasses').select('*').eq('clinic_id', CLINIC).eq('competencia', DATE).execute().data


def compare_board(local, remote, status):
    assert len(local) == len(remote) == 35
    by = {r['doctor_crm']: r for r in remote}
    assert set(by) == {r['crm'] for r in local}
    for row in local:
        for key, val in map_repasse(row, CLINIC, status).items():
            actual = by[row['crm']][key]
            assert cents(actual) == cents(val) if isinstance(val, (int, float)) else actual == val, (row['crm'], key)


def align_metadata(expected, actual):
    """Só preenche os três metadados ausentes, com correspondência sem ambiguidade."""
    meta = {'codigo_procedimento', 'procedimento_original', 'procedimento_referencia'}
    keys = sorted(expected[0])
    def pack(row, selected):
        return json.dumps({k: str(cents(row[k])) if k in ('valor', 'vlr_base') and row[k] is not None else row[k]
                           for k in selected}, sort_keys=True, ensure_ascii=False)
    groups = defaultdict(list)
    for row in expected:
        groups[pack(row, sorted(set(keys) - meta))].append(row)
    changes = []
    aligned = []
    for row in actual:
        choices = groups[pack(row, sorted(set(keys) - meta))]
        assert choices, 'Item sem correspondência na prévia'
        exact = next((x for x in choices if pack(x, keys) == pack(row, keys)), None)
        if exact is not None:
            choices.remove(exact)
            aligned.append(row)
            continue
        assert len({pack(x, sorted(meta)) for x in choices}) == 1, 'Metadados ambíguos'
        assert all(row[k] is None for k in meta), 'Não sobrescrever metadados existentes'
        target = choices.pop()
        patch = {k: target[k] for k in meta}
        assert patch['codigo_procedimento'] and patch['procedimento_referencia']
        changes.append((row['id'], row['repasse_id'], patch))
        aligned.append({**row, **patch})
    assert all(not values for values in groups.values())
    assert Counter(pack(x, keys) for x in expected) == Counter(pack(x, keys) for x in aligned)
    return changes


def main(apply=False):
    WORK.mkdir(mode=0o700, exist_ok=True)
    c = connect(ROOT / 'db/medicos.db')
    preview = connect(ROOT / 'work/ingest-2026-06-20260909/preview.db')
    sb = create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_ROLE_KEY'])
    remote = board_rows(sb)
    current = rows(c, 'repasses')
    if current:
        assert not rows(c, 'repasses_preliminar')
        assert all(cents(r['vlr_rateio']) == RATE and cents(r['vlr_glosa']) == 0 for r in current)
        compare_board(current, remote, 'final')
        print('Já aplicado; nenhuma alteração.'); return
    before = rows(c, 'repasses_preliminar')
    compare_board(before, remote, 'preliminar')
    assert len(before) == 35
    assert not rows(c, 'procedimentos') and not rows(c, 'glosas')
    assert all(cents(r['vlr_rateio']) == cents(r['vlr_glosa']) == 0 for r in before)
    detail = rows(preview, 'procedimentos')
    assert len(detail) == 1181
    assert {r['crm'] for r in detail} <= {r['crm'] for r in before}
    # Confere todos os detalhes; a única correção permitida é metadado ausente.
    actual_items = []
    for r in remote:
        actual_items.extend(sb.table('repasse_items').select('*').eq('repasse_id', r['id']).execute().data)
    ids = {r['doctor_crm']: r['id'] for r in remote}
    expected_items = [map_procedimento(r, ids[r['crm']]) for r in detail]
    metadata_changes = align_metadata(expected_items, actual_items)
    assert len(metadata_changes) in (0, 10), 'Quantidade inesperada de correções'
    for row, mapped in zip(detail, expected_items):
        for key in ('procedimento', 'procedimento_original', 'procedimento_referencia'):
            row[key] = mapped[key]
    proposed = []
    for r in before:
        n = dict(r)
        n['vlr_rateio'] = float(RATE)
        n['vlr_liquido'] = float(cents(r['vlr_bruto']) - cents(r['vlr_imposto']) - RATE)
        assert cents(r['vlr_liquido']) - cents(n['vlr_liquido']) == RATE
        n['variacao_pct'] = calcular_variacao(c, r['crm'], COMP, n['vlr_liquido'])
        proposed.append(n)
    report = {'medicos': 35, 'itens': len(detail), 'rateio_total': str(RATE * 35),
              'liquido_antes': str(sum(cents(r['vlr_liquido']) for r in before)),
              'liquido_depois': str(sum(cents(r['vlr_liquido']) for r in proposed)),
              'glosa': '0.00', 'metadados_corrigidos': len(metadata_changes), 'aplicado': False}
    print(json.dumps(report), flush=True)
    if not apply:
        return
    backup = WORK / 'sqlite-before.db'
    assert not backup.exists(), 'Backup existente: conferir estado antes de retomar'
    with sqlite3.connect(backup) as target:
        c.backup(target)
    (WORK / 'board-before-final.json').write_text(json.dumps(remote))
    (WORK / 'items-before.json').write_text(json.dumps(actual_items))
    hashes = history(c)
    # SharePoint: somente duas células vazias, preservando o arquivo e sua tabela.
    token = get_token(); site = get_site_id(token)
    base = f'https://graph.microsoft.com/v1.0/sites/{site}/drive/root:/RateioMensal/Rateio0125xlsx.xlsx:'
    headers = {'Authorization': 'Bearer ' + token}
    content = requests.get(base + '/content', headers=headers, timeout=60)
    content.raise_for_status()
    wb = openpyxl.load_workbook(BytesIO(content.content), data_only=False)
    s = wb['Planilha1']
    assert s['A21'].value is None and s['B21'].value is None
    assert not any(getattr(row[0].value, 'strftime', lambda _: '')('%Y-%m') == COMP for row in s)
    (WORK / 'rateio-publish-before.xlsx').write_bytes(content.content)
    patch = requests.patch(base + "/workbook/worksheets/Planilha1/range(address='A21:B21')",
        headers=headers, json={'values': [[46174, float(RATE)]],
                              'numberFormat': [[s['A20'].number_format, s['B20'].number_format]]}, timeout=60)
    patch.raise_for_status()
    after = requests.get(base + '/content', headers=headers, timeout=60)
    after.raise_for_status()
    (WORK / 'rateio-after.xlsx').write_bytes(after.content)
    wa = openpyxl.load_workbook(BytesIO(after.content), data_only=False)
    sa = wa['Planilha1']
    assert sa['A21'].value.strftime('%Y-%m-%d') == DATE and cents(sa['B21'].value) == RATE
    assert wb.sheetnames == wa.sheetnames
    for row in s:
        for cell in row:
            if cell.coordinate not in ('A21', 'B21'):
                assert sa[cell.coordinate].value == cell.value
    for item_id, repasse_id, patch in metadata_changes:
        result = sb.table('repasse_items').update(patch).eq('id', item_id).eq('repasse_id', repasse_id).is_('codigo_procedimento', 'null').is_('procedimento_original', 'null').is_('procedimento_referencia', 'null').execute()
        assert len(result.data) == 1
    verified_items = []
    for r in remote:
        verified_items.extend(sb.table('repasse_items').select('*').eq('repasse_id', r['id']).execute().data)
    assert not align_metadata(expected_items, verified_items)
    # O bot só passa a enxergar junho após a transação completa.
    c.execute('BEGIN IMMEDIATE')
    try:
        assert rows(c, 'repasses_preliminar') == before
        assert not rows(c, 'repasses') and not rows(c, 'procedimentos')
        cols = [x[1] for x in c.execute('PRAGMA table_info(repasses)') if x[1] != 'id']
        for r in proposed:
            c.execute(f"INSERT INTO repasses ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})", [r[k] for k in cols])
        cols = [x[1] for x in c.execute('PRAGMA table_info(procedimentos)') if x[1] != 'id']
        for r in detail:
            c.execute(f"INSERT INTO procedimentos ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})", [r[k] for k in cols])
        c.execute('DELETE FROM repasses_preliminar WHERE competencia=?', (COMP,))
        assert history(c) == hashes
        c.commit()
    except Exception:
        c.rollback(); raise
    # PATCH por id/clinica/competência, sem recriar itens ou alterar outros meses.
    for r in proposed:
        result = sb.table('repasses').update({'rateio': float(RATE), 'total_liquido': r['vlr_liquido'], 'status': 'final'}).eq('id', ids[r['crm']]).eq('clinic_id', CLINIC).eq('competencia', DATE).eq('status', 'preliminar').execute()
        assert len(result.data) == 1
    compare_board(rows(c, 'repasses'), board_rows(sb), 'final')
    assert history(c) == hashes
    assert len(rows(c, 'procedimentos')) == 1181
    assert not rows(c, 'repasses_preliminar')
    assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    report['aplicado'] = True
    (WORK / 'validation-final.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    main(parser.parse_args().apply)
