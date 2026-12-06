import json
import sqlite3
from pathlib import Path

import pytest

from db.revisao_repasses import CAMPOS, RevisaoNecessaria, validar_comunicados
from db import importar_tudo, schema


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(schema, 'DB_PATH', str(tmp_path / 'test.db'))
    schema.init_db()
    conn = schema.get_conn()
    conn.execute("INSERT INTO medicos (crm,nome,telefone) VALUES ('1','TESTE','000')")
    conn.execute("INSERT INTO repasses (crm,competencia,mes_referencia,vlr_produtividade,vlr_bruto,vlr_imposto,vlr_liquido,num_procedimentos,mensagem_enviada) VALUES ('1','2026-04','2026-07',1000,500,100,400,2,1)")
    conn.commit()
    yield conn, tmp_path
    conn.close()


def candidato(conn):
    row = dict(conn.execute('SELECT * FROM repasses').fetchone())
    return tuple(row[k] for k in CAMPOS)


def test_identico_preserva_flag_e_valores(base):
    conn, pasta = base
    antes = tuple(conn.execute('SELECT * FROM repasses').fetchone())
    validar_comunicados(conn, '2026-04', [candidato(conn)], pasta)
    assert tuple(conn.execute('SELECT * FROM repasses').fetchone()) == antes
    assert not (pasta / 'revisoes_repasses').exists()


@pytest.mark.parametrize('campo,valor', [('vlr_liquido', 400.01), ('vlr_glosa', 1), ('num_procedimentos',3), ('mes_referencia','2026-08')])
def test_divergencia_bloqueada_com_evidencia_privada(base,campo,valor):
    conn,pasta = base
    novo = list(candidato(conn)); novo[CAMPOS.index(campo)] = valor
    antes = tuple(conn.execute('SELECT * FROM repasses').fetchone())
    for _ in range(2):
        with pytest.raises(RevisaoNecessaria) as erro:
            validar_comunicados(conn,'2026-04',[novo],pasta)
    arquivo = Path(erro.value.caminho)
    evidencia = json.loads(arquivo.read_text())
    assert evidencia['revisoes'][0]['campos'] == [campo]
    assert evidencia['revisoes'][0]['proposto'][campo] == valor
    assert arquivo.stat().st_mode & 0o777 == 0o600
    assert len(list(arquivo.parent.glob('*.json'))) == 1
    assert tuple(conn.execute('SELECT * FROM repasses').fetchone()) == antes


def test_ausente_na_fonte_exige_revisao(base):
    conn,pasta = base
    with pytest.raises(RevisaoNecessaria) as erro:
        validar_comunicados(conn,'2026-04',[],pasta)
    assert json.loads(Path(erro.value.caminho).read_text())['revisoes'][0]['motivo'] == 'ausente_na_fonte'


def test_nao_comunicado_nao_bloqueia(base):
    conn,pasta = base
    conn.execute('UPDATE repasses SET mensagem_enviada=0'); conn.commit()
    novo=list(candidato(conn)); novo[CAMPOS.index('vlr_liquido')]=401
    validar_comunicados(conn,'2026-04',[novo],pasta)


def test_import_bloqueia_lote_antes_da_primeira_escrita(base,monkeypatch):
    conn,pasta=base
    monkeypatch.setattr(importar_tudo,'ler_produtividade',lambda *a: ({'a novo':100,'z teste':1002},{'a novo':1,'z teste':2}))
    monkeypatch.setattr(importar_tudo,'ler_cirurgia',lambda *a: ({},{}))
    monkeypatch.setattr(importar_tudo,'ler_consulta',lambda *a: ({},{}))
    monkeypatch.setattr(importar_tudo,'ler_rateio',lambda *a: 0)
    monkeypatch.setattr(importar_tudo,'ler_glosa',lambda *a: {})
    antes=[tuple(r) for r in conn.execute('SELECT * FROM repasses')]
    # A entrada nova vem antes da divergência na ordem alfabética.
    with pytest.raises(RuntimeError,match='já comunicado'):
        importar_tudo.importar_competencia(conn,str(pasta),2026,4,2026,7,{'a novo':'2','z teste':'1'})
    conn.commit()
    assert [tuple(r) for r in conn.execute('SELECT * FROM repasses')] == antes
