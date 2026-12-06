import importlib.util
import sqlite3
from pathlib import Path

import pytest
from db.procedimento_reference import resolve, reference, VERSION

@pytest.mark.parametrize('code', ['1010', 'nan', '', '52220100', '01010101'])
def test_unknown_codes_keep_original(code):
    assert resolve(code, 'Texto original', '2026-06')['procedimento'] == 'Texto original'
    assert resolve(code, 'Texto original', '2026-06')['procedimento_referencia'] is None

def test_exact_reference_and_provenance():
    expected=reference()['10101012']['nome']
    mapped=resolve('10101012.0','Texto corrompido','2026-06')
    assert mapped == {'procedimento':expected,'codigo_procedimento':'10101012',
                      'procedimento_original':'Texto corrompido','procedimento_referencia':VERSION}
    assert resolve('10101012',expected.lower(),'2026-06')['procedimento'] == expected.lower()

def test_unverified_period_and_productivity_keep_original():
    for period,kind in [('1900-01','consulta'),(None,'consulta'),('2026-06','mr')]:
        assert resolve('10101012','Original',period,kind)['procedimento'] == 'Original'

def migration():
    path=Path(__file__).parents[1]/'scripts/migracao_2026_09_09_procedimentos_tuss.py'
    spec=importlib.util.spec_from_file_location('tuss_migration',path)
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod

def fixture_db():
    conn=sqlite3.connect(':memory:')
    conn.executescript('''
      CREATE TABLE repasses (crm TEXT, vlr_liquido REAL);
      INSERT INTO repasses VALUES ('123', 80.00);
      CREATE TABLE procedimentos (id INTEGER PRIMARY KEY, crm TEXT, competencia TEXT,
        tipo TEXT, cod_proc TEXT, procedimento TEXT, vlr_repasse REAL, qtd INTEGER);
      INSERT INTO procedimentos VALUES (1,'123','2026-06','consulta','10101012','Corrompido',50,1);
      INSERT INTO procedimentos VALUES (2,'123','2026-06','consulta','10101012','Corrompido',50,1);
      INSERT INTO procedimentos VALUES (3,'123','2026-06','consulta','1010','Local',10,1);
    ''')
    return conn

def test_migration_preserves_duplicate_amounts_and_rollback():
    mod=migration(); conn=fixture_db()
    before=mod.protected_snapshot(conn)
    assert mod.migrate(conn,2)['changed']==2
    assert mod.migrate(conn,2)['changed']==0
    assert mod.protected_snapshot(conn)==before
    assert conn.execute('SELECT COUNT(*) FROM procedimentos').fetchone()[0]==3
    assert conn.execute('SELECT procedimento FROM procedimentos WHERE id=3').fetchone()[0]=='Local'
    assert mod.migrate(conn,2,rollback=True)['changed']==2
    assert [r[0] for r in conn.execute('SELECT procedimento FROM procedimentos ORDER BY id')]==['Corrompido','Corrompido','Local']
    assert mod.protected_snapshot(conn)==before

def test_wrong_count_rolls_back():
    conn=fixture_db(); mod=migration()
    with pytest.raises(ValueError,match='Expected'):
        mod.migrate(conn,3)
    assert conn.execute('SELECT procedimento FROM procedimentos WHERE id=1').fetchone()[0]=='Corrompido'

def test_one_cent_mutation_aborts_transaction():
    conn=fixture_db(); mod=migration()
    conn.executescript('''CREATE TRIGGER bad_amount AFTER UPDATE OF procedimento ON procedimentos
      BEGIN UPDATE repasses SET vlr_liquido=vlr_liquido+0.01; END;''')
    with pytest.raises(ValueError,match='Protected business fields'):
        mod.migrate(conn,2)
    assert conn.execute('SELECT vlr_liquido FROM repasses').fetchone()[0]==80
    assert conn.execute('SELECT procedimento FROM procedimentos WHERE id=1').fetchone()[0]=='Corrompido'

def test_sync_uses_source_code_and_preserves_money():
    from db.supabase_sync import map_procedimento
    row={'tipo':'consulta','competencia':'2026-06','cod_proc':'10101012',
         'procedimento':'Corrompido','data_realizacao':'2026-02-01',
         'paciente':'Teste','convenio':'Teste','vlr_repasse':133.68}
    mapped=map_procedimento(row,'id')
    assert mapped['procedimento']==reference()['10101012']['nome']
    assert mapped['procedimento_original']=='Corrompido'
    assert mapped['codigo_procedimento']=='10101012'
    assert mapped['valor']==133.68
