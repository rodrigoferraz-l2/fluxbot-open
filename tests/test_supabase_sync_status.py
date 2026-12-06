from db.supabase_sync import map_repasse

BASE_ROW = {
    "crm": "12345", "competencia": "2026-04",
    "vlr_bruto": 100.0, "vlr_imposto": 20.0, "vlr_rateio": 0.0,
    "vlr_glosa": 0.0, "vlr_liquido": 80.0,
    "vlr_consulta": 50.0, "vlr_cirurgia": 30.0, "vlr_produtividade": 20.0,
}
CLINIC = "11111111-1111-1111-1111-111111111111"


def test_map_repasse_default_status_final():
    payload = map_repasse(dict(BASE_ROW), CLINIC)
    assert payload["status"] == "final"


def test_map_repasse_status_preliminar():
    payload = map_repasse(dict(BASE_ROW), CLINIC, status="preliminar")
    assert payload["status"] == "preliminar"
