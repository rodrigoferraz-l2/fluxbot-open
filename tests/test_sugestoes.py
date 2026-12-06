"""Testes do bloco de sugestões follow-up (H)."""
import os
import sys

_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _root)

from bot.sugestoes import sugestoes_para


def test_intent_conhecido_retorna_bloco_formatado():
    out = sugestoes_para("ultimo_mes")
    assert "💡 Você também pode perguntar" in out
    assert "•" in out
    # Uma sugestão por resposta
    assert out.count("•") == 1


def test_intent_desconhecido_retorna_string_vazia():
    assert sugestoes_para("foo_bar_inexistente") == ""


def test_intent_sistemico_nao_tem_sugestao():
    # Intents conversacionais/sistêmicos não estão no mapa
    for i in ("saudacao", "ajuda", "opt_out", "fallback_menu"):
        assert sugestoes_para(i) == ""


def test_todos_intents_db_tem_mapping():
    """Intents do banco devem ter pelo menos uma sugestão pra justificar H."""
    from bot.webhook import _INTENTS_DB
    sem_mapping = [i for i in _INTENTS_DB if sugestoes_para(i) == ""]
    # Permite uma minoria sem mapping (intents raras), mas não a maioria
    assert len(sem_mapping) < len(_INTENTS_DB) / 2, (
        f"Maioria dos intents_DB sem sugestão: {sem_mapping}"
    )


def test_sugestoes_sao_strings_nao_vazias():
    from bot.sugestoes import _MAPA
    for intent, sugs in _MAPA.items():
        assert len(sugs) >= 1, f"{intent} sem sugestões"
        for s in sugs:
            assert isinstance(s, str) and len(s) > 0
