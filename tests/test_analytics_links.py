import pytest
from db.analytics_links import link_analise, competencia_rota
from bot.analise_repasse import responder_analise
from tests.test_analise_repasse import rep
from tests.test_procedimento_codigo import banco


@pytest.mark.parametrize('value', ['2026-13', '2026-01-01', '../login', '2026-01?crm=22222'])
def test_rejects_invalid_period(value):
    with pytest.raises(ValueError):
        competencia_rota(value)


def test_link_contains_only_resolved_period_and_mode():
    assert link_analise('2026-05', 'variacao') == 'https://fluxboard.example.com/medico/repasse/2026-05-01?analise=variacao#analise'
    with pytest.raises(ValueError):
        link_analise('2026-05', 'sql')


def test_payment_question_links_to_competence_not_payment(banco):
    with banco.get_conn() as c:
        rep(c, '11111', '2026-05', '2026-08')
        out = responder_analise(c, '11111', {'mes':'2026-08', 'base_periodo':'pagamento', 'modo_analise':'composicao'})
    assert '/2026-05-01?analise=composicao#analise' in out
    assert '/2026-08-01' not in out
    assert 'crm=' not in out


def test_variation_link_uses_current_resolved_month(banco):
    with banco.get_conn() as c:
        rep(c, '11111', '2026-04', '2026-07')
        rep(c, '11111', '2026-05', '2026-08', cirurgia=50)
        out = responder_analise(c, '11111', {'mes':'2026-05', 'modo_analise':'variacao'})
    assert '/2026-05-01?analise=variacao#analise' in out
    assert 'R$ 50,00' in out


def test_no_link_when_no_record(banco):
    with banco.get_conn() as c:
        out = responder_analise(c, '11111', {'mes':'2026-05','modo_analise':'composicao'})
    assert 'https://' not in out
