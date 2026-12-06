"""Contrato de leitura, privacidade e limites da fila operacional."""
import sqlite3
from datetime import datetime
import pytest
from scripts.triagem_qa import coletar, main


def test_fila_agrega_sinais_sem_exportar_identidades_ou_conteudo(tmp_path):
    db = tmp_path / 'sintetico.sqlite'
    corte = datetime(2026, 10, 13)
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE qualidade_conversa (telefone TEXT, atualizado_em INTEGER, ultimo_tipo TEXT)')
        c.executemany('INSERT INTO qualidade_conversa VALUES (?,?,?)', [
            ('IDENTIDADE SECRETA', int(corte.timestamp()), 'correcao_explicita'),
            ('OUTRA IDENTIDADE', int(corte.timestamp()), 'correcao_explicita'),
            ('ANTIGO', int(corte.timestamp())-1, 'desistencia'),
            ('IGNORADO', int(corte.timestamp()), 'TEXTO SECRETO'),
        ])
        c.execute('CREATE TABLE mensagens_log (direcao TEXT, criado_em TEXT, intencao TEXT, conteudo TEXT)')
        c.execute('INSERT INTO mensagens_log VALUES (?,?,?,?)', ('in', corte.isoformat(), None, 'PACIENTE CONFIDENCIAL'))
    antes = db.read_bytes()
    r = coletar(db, corte)
    assert db.read_bytes() == antes
    assert len(r['fila']) == 1
    assert r['fila'][0]['contatos_com_ultimo_sinal'] == 2
    assert r['fila'][0]['estado'] == 'aguarda_reproducao'
    assert r['entradas_sem_intencao'] == 1 and r['bugs_confirmados'] == 0
    assert all(s not in str(r) for s in ('IDENTIDADE', 'SECRETO', 'CONFIDENCIAL'))


def test_banco_ausente_nao_e_criado(tmp_path):
    db = tmp_path / 'ausente.sqlite'
    with pytest.raises(FileNotFoundError):
        coletar(db, datetime(2026, 10, 13))
    assert not db.exists()


def test_sem_tabelas_nao_afirma_saude(tmp_path):
    db = tmp_path / 'vazio.sqlite'
    sqlite3.connect(db).close()
    r = coletar(db, datetime(2026, 10, 13))
    assert r['entradas'] is None and r['fila'] == []
    assert len(r['limites']) == 2


def test_cli_exige_janela_explicita_e_preserva_evidencia(tmp_path):
    out = tmp_path / 'evidencia'
    with pytest.raises(SystemExit):
        main(['--db', str(tmp_path / 'db'), '--saida', str(out)])
    assert not out.exists()
    out.mkdir()
    with pytest.raises(FileExistsError):
        main(['--qa', '--saida', str(out)])


def test_cli_rejeita_offset_antes_de_criar_saida(tmp_path):
    out = tmp_path / 'evidencia'
    with pytest.raises(SystemExit):
        main(['--db', 'db', '--desde', '2026-10-13T00:00:00-03:00', '--fuso', 'America/Recife', '--saida', str(out)])
    assert not out.exists()


def test_plugin_bloqueia_conexao_sem_tentar_rede(monkeypatch):
    import socket
    from scripts.qa_sem_rede import pytest_configure
    # Registra valores originais para restauração pelo fixture.
    for obj, attr in ((socket.socket, 'connect'), (socket.socket, 'connect_ex'),
                      (socket, 'create_connection')):
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    pytest_configure(None)
    with socket.socket() as sock:
        with pytest.raises(RuntimeError, match='não permite'):
            sock.connect(('127.0.0.1', 9))
        with pytest.raises(RuntimeError, match='não permite'):
            sock.connect_ex(('127.0.0.1', 9))
    with pytest.raises(RuntimeError, match='não permite'):
        socket.create_connection(('127.0.0.1', 9))


def test_sem_atividade_nao_e_tratado_como_operacao_saudavel(tmp_path):
    db = tmp_path / 'sintetico.sqlite'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE mensagens_log (direcao TEXT, criado_em TEXT, intencao TEXT)')
        c.execute("INSERT INTO mensagens_log VALUES ('in','2026-09-11T01:28:00','ajuda')")
        c.execute('CREATE TABLE qualidade_conversa (atualizado_em INTEGER, ultimo_tipo TEXT, sinais INTEGER)')
        c.execute("INSERT INTO qualidade_conversa VALUES (0,'',12)")
    r = coletar(db, datetime(2026, 10, 6))
    assert r['estado'] == 'sem_atividade_na_janela'
    assert r['ultima_entrada'] == '2026-09-11T01:28:00'
    assert r['sinais_acumulados_no_estado'] == 12
    assert 'historico_de_sinais_indisponivel' in r['lacunas']


def test_corte_com_fuso_converte_epoch_sem_depender_do_host(tmp_path):
    from zoneinfo import ZoneInfo
    db = tmp_path / 'sintetico.sqlite'
    corte = datetime(2026, 10, 6, tzinfo=ZoneInfo('America/Recife'))
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE qualidade_conversa (atualizado_em INTEGER, ultimo_tipo TEXT, sinais INTEGER)')
        c.executemany('INSERT INTO qualidade_conversa VALUES (?,?,?)', [
            (int(corte.timestamp())-1, 'correcao_explicita', 1),
            (int(corte.timestamp()), 'correcao_explicita', 1),
        ])
    assert coletar(db, corte)['fila'][0]['contatos_com_ultimo_sinal'] == 1
