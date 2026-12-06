"""Versioned, exact-code procedure labels. Never infer codes from descriptions."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

VERSION = 'ANS_TUSS22_202605'

def normalize_code(value):
    text = str(value or '').strip()
    return re.sub(r'\.0$', '', text)

def comparable_name(value):
    text = ''.join(c for c in unicodedata.normalize('NFD', str(value or '').upper())
                   if not unicodedata.combining(c))
    return re.sub(r'[^A-Z0-9]+', ' ', text).strip()

@lru_cache(maxsize=1)
def reference():
    return json.loads((Path(__file__).parent / 'data' / 'tuss22_202605.json').read_text())['codes']

def resolve(code, description, competencia, tipo='consulta'):
    """Return display name and provenance; unknown/contextual codes are untouched."""
    original = description
    canonical = normalize_code(code)
    entry = reference().get(canonical) if re.fullmatch(r'\d{8}', canonical) else None
    if tipo not in ('consulta', 'cirurgia') or not re.fullmatch(r'\d{4}-\d{2}', str(competencia or '')):
        entry = None
    if entry and ((entry['inicio'] and competencia < entry['inicio'][:7])
                  or (entry['fim'] and competencia > entry['fim'][:7])):
        entry = None
    if not entry:
        return {'procedimento': original, 'codigo_procedimento': None,
                'procedimento_original': None, 'procedimento_referencia': None}
    display = original if comparable_name(original) == comparable_name(entry['nome']) else entry['nome']
    return {'procedimento': display, 'codigo_procedimento': canonical,
            'procedimento_original': original, 'procedimento_referencia': VERSION}

def ensure_columns(conn):
    existing = {r[1] for r in conn.execute('PRAGMA table_info(procedimentos)')}
    for column in ('procedimento_original', 'procedimento_referencia'):
        if column not in existing:
            conn.execute(f'ALTER TABLE procedimentos ADD COLUMN {column} TEXT')

def normalize_insert(conn, row_id):
    """Keep the source text on newly imported rows, in the caller's transaction."""
    old_factory = conn.row_factory
    import sqlite3
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute('SELECT * FROM procedimentos WHERE id=?', (row_id,)).fetchone()
        if row is None:
            raise ValueError('Imported procedure not found')
        if str(row['crm']).startswith('T') or row['crm'] in ('0001','999001','999002','nan'):
            return
        mapped = resolve(row['cod_proc'], row['procedimento'], row['competencia'], row['tipo'])
        if mapped['procedimento_referencia']:
            conn.execute('UPDATE procedimentos SET procedimento=?, procedimento_original=?, procedimento_referencia=? WHERE id=?',
                         (mapped['procedimento'], mapped['procedimento_original'], mapped['procedimento_referencia'], row_id))
    finally:
        conn.row_factory = old_factory
