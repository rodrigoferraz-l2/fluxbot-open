"""Revisão autorizada: rateio junho de 788,14 para 888,14 por médico."""
import argparse
import json
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import migracao_2026_09_09_rateio_junho as m

NEW = Decimal('888.14')
WORK = m.WORK / 'revisao-888'


def main(apply=False):
    c = m.connect(m.ROOT / 'db/medicos.db')
    sb = m.create_client(m.os.environ['SUPABASE_URL'], m.os.environ['SUPABASE_SERVICE_ROLE_KEY'])
    before = m.rows(c, 'repasses')
    remote = m.board_rows(sb)
    m.compare_board(before, remote, 'final')
    if all(m.cents(r['vlr_rateio']) == NEW for r in before):
        print('Já aplicado; nenhuma alteração.'); return
    assert len(before) == 35
    assert all(m.cents(r['vlr_rateio']) == m.RATE and m.cents(r['vlr_glosa']) == 0 for r in before)
    proposed = []
    for row in before:
        n = dict(row)
        n['vlr_rateio'] = float(NEW)
        n['vlr_liquido'] = float(m.cents(row['vlr_bruto']) - m.cents(row['vlr_imposto']) - NEW)
        assert m.cents(row['vlr_liquido']) - m.cents(n['vlr_liquido']) == Decimal('100.00')
        n['variacao_pct'] = m.calcular_variacao(c, row['crm'], m.COMP, n['vlr_liquido'])
        proposed.append(n)
    report = {'medicos': len(before), 'rateio_individual': str(NEW), 'rateio_total': str(35 * NEW),
              'liquido_total': str(sum(m.cents(r['vlr_liquido']) for r in proposed)), 'aplicado': False}
    print(json.dumps(report), flush=True)
    if not apply:
        return
    WORK.mkdir(mode=0o700, exist_ok=True)
    assert not (WORK / 'before.db').exists(), 'Backup existente: revisar estado antes de retomar'
    with sqlite3.connect(WORK / 'before.db') as backup:
        c.backup(backup)
    (WORK / 'board-before.json').write_text(json.dumps(remote))
    hashes = m.history(c)
    procedures = [tuple(r) for r in c.execute('SELECT * FROM procedimentos ORDER BY id')]
    token = m.get_token(); site = m.get_site_id(token)
    base = f'https://graph.microsoft.com/v1.0/sites/{site}/drive/root:/RateioMensal/Rateio0125xlsx.xlsx:'
    headers = {'Authorization': 'Bearer ' + token}
    url = base + "/workbook/worksheets/Planilha1/range(address='A21:B21')"
    response = m.requests.get(url, headers=headers, timeout=60); response.raise_for_status()
    assert response.json()['values'] == [[46174, float(m.RATE)]]
    backup = m.requests.get(base + '/content', headers=headers, timeout=60); backup.raise_for_status()
    (WORK / 'rateio-before.xlsx').write_bytes(backup.content)
    response = m.requests.patch(base + "/workbook/worksheets/Planilha1/range(address='B21')",
                                headers=headers, json={'values': [[float(NEW)]]}, timeout=60)
    response.raise_for_status()
    response = m.requests.get(url, headers=headers, timeout=60); response.raise_for_status()
    assert response.json()['values'] == [[46174, float(NEW)]]
    c.execute('BEGIN IMMEDIATE')
    try:
        assert m.rows(c, 'repasses') == before
        for row in proposed:
            c.execute('UPDATE repasses SET vlr_rateio=?,vlr_liquido=?,variacao_pct=? WHERE crm=? AND competencia=?',
                      (row['vlr_rateio'], row['vlr_liquido'], row['variacao_pct'], row['crm'], m.COMP))
        assert m.history(c) == hashes
        c.commit()
    except Exception:
        c.rollback(); raise
    ids = {r['doctor_crm']: r['id'] for r in remote}
    for row in proposed:
        result = sb.table('repasses').update({'rateio': float(NEW), 'total_liquido': row['vlr_liquido']}).eq(
            'id', ids[row['crm']]).eq('clinic_id', m.CLINIC).eq('competencia', m.DATE).eq('rateio', float(m.RATE)).execute()
        assert len(result.data) == 1
    m.compare_board(m.rows(c, 'repasses'), m.board_rows(sb), 'final')
    assert procedures == [tuple(r) for r in c.execute('SELECT * FROM procedimentos ORDER BY id')]
    assert m.history(c) == hashes
    assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    for _ in range(3):
        result = m.requests.get(base + '/content', headers=headers, timeout=60); result.raise_for_status()
        w = m.openpyxl.load_workbook(m.BytesIO(result.content))
        if m.cents(w['Planilha1']['B21'].value) == NEW:
            break
    else:
        raise RuntimeError('Download SharePoint ainda não reflete o rateio confirmado na API')
    original = m.openpyxl.load_workbook(WORK / 'rateio-before.xlsx')
    assert original.sheetnames == w.sheetnames
    for sheet in original:
        for cells in sheet:
            for cell in cells:
                if cell.coordinate != 'B21' or sheet.title != 'Planilha1':
                    assert cell.value == w[sheet.title][cell.coordinate].value
    (WORK / 'rateio-after.xlsx').write_bytes(result.content)
    report['aplicado'] = True
    (WORK / 'resultado.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    main(parser.parse_args().apply)
