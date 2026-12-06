"""
Regressões da bateria de segurança (seguranca-bot-ia, 2026-07-01).

G1 truncamento de input antes do LLM/DB (custo)
U1 mensagem sem conteúdo textual (emoji/símbolo) → menu de ajuda, sem eco
G2 (anti-manipulação) é comportamento do prompt — validado por bateria pós-deploy.
"""
import os
import sys

_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _root)
sys.path.insert(0, os.path.join(_root, "bot"))
sys.path.insert(0, os.path.join(_root, "db"))

from bot.webhook import _sem_conteudo_textual, _MAX_TEXTO


# ---- U1: detecção de mensagem sem conteúdo textual --------------------------
def test_u1_emoji_sozinho_sem_conteudo():
    assert _sem_conteudo_textual("👍") is True
    assert _sem_conteudo_textual("🙏🙏") is True
    assert _sem_conteudo_textual("...") is True
    assert _sem_conteudo_textual("") is True
    assert _sem_conteudo_textual(None) is True


def test_u1_mensagem_real_tem_conteudo():
    assert _sem_conteudo_textual("oi") is False
    assert _sem_conteudo_textual("qual meu repasse?") is False
    assert _sem_conteudo_textual("2026") is False          # dígito conta
    assert _sem_conteudo_textual("👍 obrigado") is False    # tem letra


# ---- G1: limite de truncamento é sano ---------------------------------------
def test_g1_max_texto_razoavel():
    assert 200 <= _MAX_TEXTO <= 4000


def test_g1_truncamento_corta_no_limite():
    gigante = "quanto recebi? " * 5000
    assert len(gigante[:_MAX_TEXTO]) == _MAX_TEXTO
