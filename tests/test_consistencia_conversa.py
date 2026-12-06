from datetime import datetime
from unittest.mock import Mock

import pytest

from tests.test_procedimento_codigo import banco


def test_abertura_preserva_relatorio_sem_modelo(monkeypatch):
    from bot import responder
    modelo = Mock(side_effect=AssertionError("Não enviar relatório ao modelo"))
    monkeypatch.setattr(responder._ai.messages, "create", modelo)
    corpo = "Paciente TESTE PRIVADO\nR$ -10,50\nR$ 0,00"
    out = responder._humanizar("MARIA TESTE COMPLETO", corpo, "buscar_paciente",
                              dicas=["sugira comparar"], sexo="F", notas="NOTA PRIVADA")
    assert out == "Dra. Maria Teste Completo,\n\n" + corpo
    modelo.assert_not_called()


def test_data_do_classificador_atualiza_sem_restart(monkeypatch):
    from bot import intent
    class Relogio:
        @staticmethod
        def now():
            return datetime(2027, 1, 2)
    monkeypatch.setattr(intent, "datetime", Relogio)
    assert "Data de hoje: 02/01/2027. Ano atual: 2027." in intent.construir_system_prompt()


@pytest.mark.parametrize("texto,mes", [("e em maio?", "2025-05"), ("março", "2025-03"),
                                       ("em abril de 2026", "2026-04")])
def test_mes_preserva_operacao_ano_e_ordenacao(texto, mes):
    from bot.contexto_consultas import continuacao_mensal
    ctx = {"intent": "top_procedimentos", "params": {
        "mes": "2025-02", "tipo": "cirurgia", "inverter": True, "limite": 3,
        "paciente": "NAO HERDAR", "convenio": "NAO HERDAR"}}
    assert continuacao_mensal(texto, ctx) == {
        "intent": "top_procedimentos", "mes": mes, "tipo": "cirurgia", "inverter": True, "limite": 3}


@pytest.mark.parametrize("texto", ["quanto recebi em maio?", "maio e junho", "maio de 2026 pelo convenio X"])
def test_pergunta_completa_nao_e_continuacao(texto):
    from bot.contexto_consultas import continuacao_mensal
    assert continuacao_mensal(texto, {"intent": "top_convenios", "params": {}}) is None


def test_heranca_nao_mistura_anos_nem_pacientes():
    from bot.webhook import _herdar_params_contexto
    novo = {"intent": "top_convenios", "mes": "2026-04"}
    _herdar_params_contexto(novo, {"ano": 2025, "paciente": "PRIVADO", "campo": "glosa"})
    assert novo == {"intent": "top_convenios", "mes": "2026-04"}


def test_webhook_multiturno_e_privacidade(banco, monkeypatch):
    from bot import webhook as wh, estado
    from bot.privacidade import REGISTRO_PACIENTES_PRIVADO
    tel = "5581999990001"
    monkeypatch.setattr(wh, "_verificar_ou_registrar_jid", lambda *a: False)
    monkeypatch.setattr(wh, "_enviar_digitando", lambda *a: None)
    monkeypatch.setattr(wh, "filtrar_cross_tenant", lambda resposta, crm: (resposta, []))
    monkeypatch.setattr(wh, "_crm_autenticado", lambda *a: "11111")
    classificador = Mock(return_value={"intent": "procedimentos_mes", "mes": "2025-03", "tipo": "cirurgia"})
    monkeypatch.setattr(wh, "classificar_completo", classificador)
    recebidos = []
    def responder(tel, intent, *a, **kw):
        recebidos.append(dict(intent))
        return "Paciente TESTE PRIVADO\n" + intent["mes"]
    monkeypatch.setattr(wh, "processar", responder)
    enviados = []
    def enviar(jid, texto, **kw):
        enviados.append(texto)
        estado.gravar_mensagem_log(tel, "out", texto, **kw)
    monkeypatch.setattr(wh, "enviar", enviar)
    for i, texto in enumerate(["liste as cirurgias de março de 2025", "e em maio?"]):
        wh._processar_webhook({"event": "messages.upsert", "data": {
            "key": {"remoteJid": tel + "@s.whatsapp.net", "fromMe": False, "id": f"consistencia-{i}"},
            "message": {"conversation": texto}}})
    assert [i["mes"] for i in recebidos] == ["2025-03", "2025-05"]
    assert recebidos[1]["tipo"] == "cirurgia"
    assert classificador.call_count == 1
    assert len(enviados) == 2
    assert "TESTE PRIVADO" in enviados[1]
    assert all(t["content"] == REGISTRO_PACIENTES_PRIVADO for t in estado.get_historico(tel))
    conn = estado._conn()
    rows = conn.execute("SELECT conteudo FROM mensagens_log WHERE telefone = ?", (tel,)).fetchall()
    conn.close()
    assert len(rows) == 4
    assert all(r[0] == REGISTRO_PACIENTES_PRIVADO for r in rows)


def test_menu_apresenta_consultas_e_limites():
    from bot.responder import resposta_ajuda
    texto = resposta_ajuda()
    for trecho in ("código", "faturei", "data de realização", "todos os convênios", "/parar"):
        assert trecho in texto
