import sqlite3
import pytest
from bot.qualidade_conversa import registrar
from bot.apoio_conversa import esclarecer


@pytest.fixture
def conn():
    c=sqlite3.connect(':memory:')
    yield c
    c.close()


@pytest.mark.parametrize('texto,tipo', [
    ('Não, outros códigos', 'correcao_explicita'),
    ('Esquece', 'desistencia'),
    ('qual código eu mais faturei?', 'possivel_reformulacao'),
])
def test_sinais_sem_transcricao(conn,texto,tipo):
    registrar(conn,'teste','qual código eu mais faturei?','Resultado', 'ranking_codigos',agora=1000)
    r=registrar(conn,'teste',texto,'Outro resultado','ranking_codigos',agora=1050)
    assert r['tipo']==tipo and r['alertar']
    assert 'faturei' not in str(conn.execute('SELECT * FROM qualidade_conversa').fetchall())


def test_cooldown_e_isolamento(conn):
    registrar(conn,'a','pergunta','resultado','ranking_codigos',agora=1000)
    assert registrar(conn,'a','Não era isso','resultado','ranking_codigos',agora=1010)['alertar']
    assert not registrar(conn,'a','Não era isso','resultado','ranking_codigos',agora=1020)['alertar']
    assert not registrar(conn,'b','Não era isso','resultado','ranking_codigos',agora=1020)['tipo']
    assert not registrar(conn,'a','Não era isso','resultado','ranking_codigos',agora=2000)['tipo']


def test_saudacao_repetida_nao_alerta(conn):
    registrar(conn,'a','bom dia','bom dia','saudacao',agora=1000)
    assert not registrar(conn,'a','bom dia','bom dia','saudacao',agora=1010)['tipo']


def test_fallbacks_consecutivos_nao_repetem():
    textos=[esclarecer(falhas=i) for i in range(5)]
    assert all(a!=b for a,b in zip(textos,textos[1:]))
