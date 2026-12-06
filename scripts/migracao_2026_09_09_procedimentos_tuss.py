"""Normalize audited procedure labels, preserving records and monetary fields.

Defaults to an in-memory dry run. --apply creates a private SQLite backup first.
Use --competencia 2026-06 only for the preliminary preview database.
Never import preliminary procedures into the live database with this script.
"""
import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db.procedimento_reference import VERSION, ensure_columns, resolve

ALLOWED = {'procedimento', 'procedimento_original', 'procedimento_referencia'}

def protected_snapshot(conn):
    """Every existing business field except the three permitted label fields."""
    result = {}
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='procedimento_tuss_audit'")]
    for table in tables:
        cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
        if table == 'procedimentos':
            cols = [c for c in cols if c not in ALLOWED]
        select = ','.join('"'+c+'"' for c in cols)
        rows = sorted((tuple(r) for r in conn.execute(f'SELECT {select} FROM "{table}"')), key=repr)
        result[table] = hashlib.sha256(repr(rows).encode()).hexdigest()
    return result

def migrate(conn, expected, competencia=None, rollback=False):
    conn.row_factory = sqlite3.Row
    conn.execute('BEGIN IMMEDIATE')
    try:
        before = protected_snapshot(conn)
        liquid_before = [tuple(r) for r in conn.execute('SELECT crm, SUM(vlr_liquido) FROM repasses GROUP BY crm ORDER BY crm')]
        ensure_columns(conn)
        conn.execute('CREATE TABLE IF NOT EXISTS procedimento_tuss_audit (id INTEGER PRIMARY KEY, original TEXT, normalized TEXT NOT NULL, reference TEXT NOT NULL)')
        changes = []
        if rollback:
            for row in conn.execute('SELECT p.*, a.original AS audit_original, a.normalized AS audit_normalized FROM procedimentos p JOIN procedimento_tuss_audit a ON a.id=p.id'):
                if competencia and row['competencia'] != competencia:
                    continue
                if row['procedimento'] != row['audit_normalized'] or row['procedimento_referencia'] != VERSION or row['procedimento_original'] != row['audit_original']:
                    raise ValueError('Rollback refused: record changed after migration')
                changes.append((row['id'], row['audit_original'], row['procedimento']))
        else:
            for row in conn.execute('SELECT * FROM procedimentos ORDER BY id'):
                if competencia and row['competencia'] != competencia:
                    continue
                if str(row['crm']).startswith('T') or row['crm'] in ('0001','999001','999002','nan'):
                    continue
                if row['procedimento_referencia']:
                    continue
                mapped = resolve(row['cod_proc'], row['procedimento'], row['competencia'], row['tipo'])
                if mapped['procedimento_referencia'] and mapped['procedimento'] != row['procedimento']:
                    changes.append((row['id'], row['procedimento'], mapped['procedimento']))
        if len(changes) != expected:
            # A repeated application must have exactly the audited expected rows.
            already = conn.execute('SELECT COUNT(*) FROM procedimento_tuss_audit').fetchone()[0]
            if changes or rollback or already != expected:
                raise ValueError(f'Expected {expected} changes; found {len(changes)} (audited {already})')
        for row_id, original, normalized in changes:
            if rollback:
                conn.execute('UPDATE procedimentos SET procedimento=?, procedimento_original=NULL, procedimento_referencia=NULL WHERE id=?', (original, row_id))
                conn.execute('DELETE FROM procedimento_tuss_audit WHERE id=?', (row_id,))
            else:
                conn.execute('INSERT INTO procedimento_tuss_audit VALUES (?,?,?,?)', (row_id,original,normalized,VERSION))
                conn.execute('UPDATE procedimentos SET procedimento=?, procedimento_original=?, procedimento_referencia=? WHERE id=?', (normalized,original,VERSION,row_id))
        if before != protected_snapshot(conn):
            raise ValueError('Protected business fields changed; transaction aborted')
        liquid_after = [tuple(r) for r in conn.execute('SELECT crm, SUM(vlr_liquido) FROM repasses GROUP BY crm ORDER BY crm')]
        if liquid_before != liquid_after:
            raise ValueError('Net amounts changed; transaction aborted')
        conn.commit()
        return {'changed':len(changes),'protected_fields_equal':True,'net_amounts_equal':True,'rollback':rollback}
    except BaseException:
        conn.rollback()
        raise

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database',type=Path)
    parser.add_argument('--expected',type=int,required=True)
    parser.add_argument('--competencia')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--rollback',action='store_true')
    args=parser.parse_args()
    if not args.database.is_file():
        parser.error('Database must already exist')
    source=sqlite3.connect(f'file:{args.database}?mode=ro',uri=True)
    backup_path=None
    if args.apply:
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        backup_path=args.database.with_name(args.database.name+'.before-tuss-'+stamp+'.bak')
        backup_path.touch(mode=0o600,exist_ok=False)
        backup=sqlite3.connect(backup_path)
        source.backup(backup); backup.close()
        conn=sqlite3.connect(args.database,timeout=30)
    else:
        conn=sqlite3.connect(':memory:'); source.backup(conn)
    source.close()
    try:
        result=migrate(conn,args.expected,args.competencia,args.rollback)
        print(json.dumps({**result,'applied':args.apply,'backup':str(backup_path) if backup_path else None}))
    finally:
        conn.close()

if __name__=='__main__':
    main()
