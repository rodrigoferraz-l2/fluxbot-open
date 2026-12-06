"""
Testa _brl, _alerta_liquido_negativo e formatar_mensagem de db/mensagem.py.
"""
import pytest
from db.mensagem import _brl, _alerta_liquido_negativo, formatar_mensagem


# ---------------------------------------------------------------------------
# _brl
# ---------------------------------------------------------------------------

def test_brl_valor_padrao():
    assert _brl(1234.56) == "R$ 1.234,56"


def test_brl_zero():
    assert _brl(0) == "R$ 0,00"


def test_brl_milhoes():
    assert _brl(1_000_000) == "R$ 1.000.000,00"


def test_brl_negativo():
    result = _brl(-1234.56)
    assert "1.234,56" in result
    assert "-" in result


# ---------------------------------------------------------------------------
# _alerta_liquido_negativo
# ---------------------------------------------------------------------------

def test_alerta_liquido_positivo_retorna_vazio():
    repasse = {"vlr_liquido": 7749.19}
    assert _alerta_liquido_negativo(repasse) == ""


def test_alerta_liquido_negativo_contem_texto():
    repasse = {"vlr_liquido": -69.81}
    result = _alerta_liquido_negativo(repasse)
    assert "Atenção" in result
    assert "negativo" in result.lower()
    assert "rateio" in result.lower()


def test_alerta_liquido_zero_retorna_vazio():
    repasse = {"vlr_liquido": 0}
    assert _alerta_liquido_negativo(repasse) == ""


# ---------------------------------------------------------------------------
# formatar_mensagem — integração
# ---------------------------------------------------------------------------

def test_mensagem_normal_contem_basicos(medico_exemplo, repasse_normal):
    msg = formatar_mensagem(medico_exemplo, repasse_normal)
    assert "Teste Silva" in msg
    assert "R$ 7.749,19" in msg
    assert "janeiro" in msg.lower()
    assert "powerbi" in msg.lower()


def test_mensagem_sem_glosa_nao_mostra_linha(medico_exemplo, repasse_normal):
    msg = formatar_mensagem(medico_exemplo, repasse_normal)
    assert "Glosa:" not in msg


def test_mensagem_com_glosa_mostra_linha(medico_exemplo, repasse_normal):
    repasse_normal["vlr_glosa"]   = 150.00
    repasse_normal["vlr_liquido"] = repasse_normal["vlr_liquido"] - 150.00
    msg = formatar_mensagem(medico_exemplo, repasse_normal)
    assert "Glosa:" in msg
    assert "R$ 150,00" in msg


def test_mensagem_liquido_negativo_tem_alerta(medico_exemplo, repasse_liquido_negativo):
    msg = formatar_mensagem(medico_exemplo, repasse_liquido_negativo)
    assert "Atenção" in msg
    assert "negativo" in msg.lower()
    # Alerta deve aparecer ANTES do cumprimento
    assert msg.index("Atenção") < msg.index("Olá")


def test_mensagem_liquido_positivo_sem_alerta(medico_exemplo, repasse_normal):
    msg = formatar_mensagem(medico_exemplo, repasse_normal)
    # "Atenção" do alerta de líquido negativo não deve aparecer
    # (nota: "Atenção: queda acima de 20%" pode aparecer, mas variacao_pct=5.2 não dispara)
    assert "negativo" not in msg.lower()
