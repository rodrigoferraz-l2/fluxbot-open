import importlib.util
from pathlib import Path
from tests.test_procedimento_codigo import banco
from tests.test_analise_repasse import rep

spec=importlib.util.spec_from_file_location('espelho',Path(__file__).parents[1]/'scripts/migracao_2026_09_10_espelho_teste.py')
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_simulacao_apply_e_repeticao_preservam_origem(banco):
    with banco.get_conn() as c:
        c.execute("INSERT INTO medicos(crm,nome,telefone,ativo) VALUES('15485','ORIGEM','5581000000000',1)")
        c.execute("INSERT INTO medicos(crm,nome,telefone,ativo) VALUES('999001','TESTE','5581000000001',1)")
        rep(c,'15485','2026-06','2026-09')
        rep(c,'999001','2024-01','2024-04')
        for _ in range(2):
            c.execute("INSERT INTO procedimentos(crm,competencia,tipo,vlr_repasse,paciente) VALUES('15485','2026-06','consulta',10.01,'SINTETICO')")
    report=m.executar(banco.DB_PATH)
    assert report['espelho_exato'] and not report['aplicado']
    with banco.get_conn() as c:
        assert c.execute("SELECT competencia FROM repasses WHERE crm='999001'").fetchone()[0]=='2024-01'
    assert m.executar(banco.DB_PATH,True)['contagens']['procedimentos']==2
    assert not m.executar(banco.DB_PATH,True)['alteracao_necessaria']
    with banco.get_conn() as c:
        assert c.execute("SELECT mensagem_enviada FROM repasses WHERE crm='999001'").fetchone()[0]==1
        assert c.execute("SELECT nome FROM medicos WHERE crm='999001'").fetchone()[0]=='TESTE'
