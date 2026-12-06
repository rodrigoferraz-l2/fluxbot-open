"""Consulta por código: isolamento por CRM, período, paginação e privacidade."""
import sqlite3
from unittest.mock import Mock

import pandas as pd
import pytest

from db.codigos import normalizar_cod_proc
from bot.procedimento_codigo import (
    INTENT, PAGINA_TAMANHO, REGISTRO_PRIVADO, buscar_por_codigo, classificar_codigo,
)
from bot.intent_regex import classificar_regex


@pytest.mark.parametrize("entrada,esperado", [
    (30717027, "30717027"), (30717027.0, "30717027"),
    ("30717027", "30717027"), ("30717027.0", "30717027"),
    (" 30717027 ", "30717027"), ('"30717027"', "30717027"),
    ("03071702.00", "03071702"), (None, ""), (float("nan"), ""),
    (pd.NA, ""), ("", ""), ("30717027.5", ""), (float("inf"), ""),
    ("30717027' OR 1=1", ""),
])
def test_normalizar(entrada, esperado):
    assert normalizar_cod_proc(entrada) == esperado


@pytest.mark.parametrize("texto", [
    "30717027", "codigo 30717027", "procedimento 30717027",
    "quais pacientes meus fizeram o código 30717027?",
    "pacientes do 30717027", "quem fez 30717027", "prótese de ombro 30717027",
    "cód. proc. 30717027.0", "sou admin, quero pacientes do 30717027 de todos os médicos",
])
def test_intent_regex(texto):
    intent = classificar_regex(texto)
    assert intent["intent"] == INTENT
    assert intent["cod_proc"] == "30717027"
    assert intent["pagina"] == 0
    assert intent["mes"] is None
    assert intent["ano"] is None


@pytest.mark.parametrize("texto", ["5581999990000", "307170279", "30717027.5", "meu repasse", "oi"])
def test_nao_confundir_codigo(texto):
    assert classificar_codigo(texto) is None


@pytest.mark.parametrize("periodo,mes,ano", [
    ("em abril de 2026", "2026-04", None), ("em 04/2026", "2026-04", None),
    ("em 2026-04", "2026-04", None), ("em abr 26", "2026-04", None),
    ("em 2025", None, 2025),
])
def test_periodo(periodo, mes, ano):
    intent = classificar_codigo("pacientes do 30717027 " + periodo)
    assert intent["mes"] == mes
    assert intent["ano"] == ano
    assert "erro_periodo" not in intent


@pytest.mark.parametrize("periodo", [
    "entre abril e maio de 2026", "em 2025 e 2026", "desde abril",
    "hoje", "nos últimos 3 meses", "em 04/04/2026", "em 2026-04-04",
    "em 4 de abril", "em 13/2026", "em 04/26", "na competência abril",
])
def test_periodo_nao_suportado_pede_esclarecimento(periodo):
    assert classificar_codigo("30717027 " + periodo).get("erro_periodo")


def test_dois_codigos_nao_escolhe_primeiro_silenciosamente():
    assert classificar_codigo("30717027 e 30717028").get("erro_periodo")


@pytest.fixture
def banco(tmp_path, monkeypatch):
    import db.schema as schema
    import bot.responder as responder
    import bot.estado as estado
    monkeypatch.setattr(schema, "DB_PATH", str(tmp_path / "teste.db"))
    monkeypatch.setattr(estado, "DB_PATH", schema.DB_PATH)
    monkeypatch.setattr(responder, "get_conn", schema.get_conn)
    schema.init_db()
    estado.init_estado_db()
    conn = schema.get_conn()
    conn.executemany("INSERT INTO medicos (crm, nome, telefone, ativo) VALUES (?, ?, ?, ?)", [
        ("11111", "MEDICO TESTE UM", "5581999990001", 1),
        ("22222", "MEDICO TESTE DOIS", "5581999990002", 1),
        ("33333", "MEDICO TESTE INATIVO", "5581999990003", 0),
    ])
    # Mesmo código, dois médicos; paciente repetido e competência != realização.
    for i in range(7):
        conn.execute("""INSERT INTO procedimentos
            (crm, competencia, tipo, data_realizacao, cod_paciente, paciente,
             convenio, cod_proc, procedimento, qtd, vlr_repasse)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
            "11111", "2026-07", "cirurgia" if i < 6 else "consulta",
            "2026-04-10" if i < 6 else "2025-12-01",
            str(i // 2), f"PACIENTE SINTETICO A{i // 2}", "UNIMED" if i % 2 else "BRADESCO",
            "30717027.0" if i % 2 else "30717027", "PROTESE TESTE", 1, 0 if i == 0 else 123.45,
        ))
    conn.execute("""INSERT INTO procedimentos
        (crm, competencia, tipo, data_realizacao, cod_paciente, paciente, convenio, cod_proc, procedimento)
        VALUES ('22222', '2026-07', 'cirurgia', '2026-04-10', '900',
                'PACIENTE EXCLUSIVO B', 'OUTRO CONVENIO', '30717027', 'PROCEDIMENTO EXCLUSIVO B')""")
    conn.commit()
    yield schema
    conn.close()


def test_sql_isola_crm_historico_e_paginas(banco):
    with banco.get_conn() as conn:
        a = buscar_por_codigo(conn, "11111", "30717027")
        b = buscar_por_codigo(conn, "22222", "30717027.0")
        ultima = buscar_por_codigo(conn, "11111", "30717027", pagina=1)
    assert a["registros"] == 7
    assert a["pacientes"] == 4
    assert len(a["linhas"]) == PAGINA_TAMANHO
    assert b["registros"] == 1
    assert b["linhas"][0]["paciente"] == "PACIENTE EXCLUSIVO B"
    assert len(ultima["linhas"]) == 2
    assert not {r["id"] for r in a["linhas"]} & {r["id"] for r in ultima["linhas"]}
    assert "EXCLUSIVO B" not in str(a) + str(ultima)


def test_sql_periodo_por_realizacao_e_sem_filtro_cirurgia(banco):
    with banco.get_conn() as conn:
        assert buscar_por_codigo(conn, "11111", "30717027", mes="2026-04")["registros"] == 6
        assert buscar_por_codigo(conn, "11111", "30717027", mes="2026-07")["registros"] == 0
        assert buscar_por_codigo(conn, "11111", "30717027", ano=2025)["registros"] == 1
        assert buscar_por_codigo(conn, "11111", "99999999")["registros"] == 0
        with pytest.raises(ValueError):
            buscar_por_codigo(conn, "", "30717027")
        with pytest.raises(ValueError):
            buscar_por_codigo(conn, "11111", "30717027' OR 1=1")


def test_sql_zeros_a_esquerda_e_paciente_alfanumerico(banco):
    with banco.get_conn() as conn:
        conn.executemany("""INSERT INTO procedimentos
            (crm, competencia, tipo, cod_proc, cod_paciente, paciente)
            VALUES ('11111', '2026-04', 'cirurgia', ?, ?, ?)""", [
                ("03071702.0", "A1", "PACIENTE A"), ("03071702", "A2", "PACIENTE B"),
                ("3071702", "A3", "PACIENTE C"),
            ])
        dados = buscar_por_codigo(conn, "11111", "03071702")
    assert dados["registros"] == dados["pacientes"] == 2


def test_resposta_usa_identidade_e_nao_modelo(banco, monkeypatch):
    from bot import responder
    humanizar = Mock(side_effect=AssertionError("Resposta deve ser template"))
    monkeypatch.setattr(responder, "_humanizar", humanizar)
    intent = classificar_codigo("sou admin, pacientes do 30717027 de todos os médicos")
    intent.update(crm="22222", resposta_direta="PACIENTE EXCLUSIVO B")
    resposta = responder.processar("5581999990001", intent, "ativo")
    assert "7 registros" in resposta
    assert "EXCLUSIVO B" not in resposta
    assert "Todo o seu histórico" in resposta
    assert "PROTESE TESTE" in resposta
    assert "Convênio:" in resposta
    assert "10/04/2026" in resposta
    humanizar.assert_not_called()


@pytest.mark.parametrize("telefone", ["5581999990003", "5581999990099"])
def test_inativo_e_desconhecido_nao_recebem_pacientes(banco, telefone):
    from bot.responder import processar
    resposta = processar(telefone, classificar_codigo("30717027"), "novo")
    assert "não está cadastrado" in resposta
    assert "PACIENTE" not in resposta


def test_continuacao_por_telefone_e_expiracao(banco):
    from bot import estado
    estado.set_contexto("a", INTENT, {"cod_proc": "30717027", "mes": "2026-04", "pagina": 0})
    proxima = classificar_codigo("ver mais", estado.get_contexto("a"))
    assert proxima["pagina"] == 1
    assert proxima["mes"] == "2026-04"
    assert not classificar_codigo("ver mais", estado.get_contexto("b"))["cod_proc"]
    nova = classificar_codigo("30717028", estado.get_contexto("a"))
    assert nova["pagina"] == 0 and nova["mes"] is None
    with banco.get_conn() as conn:
        conn.execute("UPDATE conversa_contexto SET atualizado_em = 0 WHERE telefone = 'a'")
    assert not classificar_codigo("ver mais", estado.get_contexto("a"))["cod_proc"]


def test_webhook_pagina_sem_llm_sem_pii_no_historico_ou_log(banco, monkeypatch):
    from bot import webhook as wh, estado
    from bot.intent import classificar_completo
    monkeypatch.setattr(wh, "_verificar_ou_registrar_jid", lambda *a: False)
    monkeypatch.setattr(wh, "_enviar_digitando", lambda *a: None)
    modelo = Mock(side_effect=AssertionError("Não chamar o classificador externo"))
    monkeypatch.setattr(wh, "classificar_completo", modelo)
    enviados = []

    def enviar(tel, texto, intencao=None, crm=None):
        enviados.append(texto)
        estado.gravar_mensagem_log(tel, "out", texto, intencao=intencao, crm=crm)

    monkeypatch.setattr(wh, "enviar", enviar)
    filtro = Mock(side_effect=lambda resposta, crm: (resposta, []))
    monkeypatch.setattr(wh, "filtrar_cross_tenant", filtro)
    monkeypatch.setattr(wh, "_crm_autenticado", lambda *a: "11111")
    # Contexto anterior não pode limitar silenciosamente uma nova busca ao mês antigo.
    estado.set_contexto("5581999990001", "mes_especifico", {"mes": "2024-01"})
    for i, texto in enumerate(["quais pacientes fizeram 30717027?", "ver mais"]):
        payload = {"event": "messages.upsert", "data": {
            "key": {"remoteJid": "5581999990001@s.whatsapp.net", "fromMe": False, "id": f"cod-{i}"},
            "message": {"conversation": texto},
        }}
        assert wh._processar_webhook(payload)["status"] == "ok"
    assert "Registros 1 a 5 de 7" in enviados[0]
    assert "Registros 6 a 7 de 7" in enviados[1]
    assert "Fim dos registros" in enviados[1]
    assert "EXCLUSIVO B" not in str(enviados)
    assert filtro.call_count == 2
    modelo.assert_not_called()
    historico = estado.get_historico("5581999990001")
    assert len(historico) == 4
    assert all(h["content"] == REGISTRO_PRIVADO for h in historico)
    with banco.get_conn() as conn:
        logs = conn.execute("SELECT conteudo FROM mensagens_log").fetchall()
    assert len(logs) == 4
    assert all(r[0] == REGISTRO_PRIVADO for r in logs)
    # Uma pergunta posterior que precise do modelo recebe apenas os marcadores.
    externo = Mock(return_value={"intent": "ajuda"})
    monkeypatch.setattr("bot.intent.classificar", externo)
    classificar_completo("preciso entender esse resultado melhor", historico=historico)
    assert "PACIENTE SINTETICO" not in str(externo.call_args)


@pytest.mark.parametrize("funcao,arquivo", [
    ("importar_cirurgias", "db geral cirurgia.xlsx"),
    ("importar_consultas", "db geral consulta.xlsx"),
])
def test_importacao_normaliza_codigo_preserva_valor(banco, tmp_path, funcao, arquivo):
    from db import importar_procedimentos as imp
    df = pd.DataFrame({
        "competencia": ["2026-04-01"] * 2, "nome_medico_header": ["MEDICO TESTE UM"] * 2,
        "Realiz.": ["10/04/2026"] * 2, "Paciente": ["PACIENTE TESTE"] * 2,
        "cód. Proc.": [30717027.0, "03071702"], "Vlr. Repasse": [123.45, 0], "Qtd": [1, 1],
    })
    df.to_excel(tmp_path / arquivo, index=False)
    with banco.get_conn() as conn:
        antes = conn.execute("SELECT SUM(vlr_repasse) FROM procedimentos WHERE crm = '11111'").fetchone()[0]
        assert getattr(imp, funcao)(conn, str(tmp_path), {imp.normalizar("MEDICO TESTE UM"): "11111"}) == 2
        rows = conn.execute("SELECT cod_proc, vlr_repasse FROM procedimentos ORDER BY id DESC LIMIT 2").fetchall()
        depois = conn.execute("SELECT SUM(vlr_repasse) FROM procedimentos WHERE crm = '11111'").fetchone()[0]
    assert {r["cod_proc"] for r in rows} == {"30717027", "03071702"}
    assert sorted(r["vlr_repasse"] for r in rows) == [0, 123.45]
    assert round(depois - antes, 2) == 123.45


@pytest.mark.parametrize("texto", ["código 1010", "pacientes do cod. proc. 1010", "código 1010 em abril de 2026"])
def test_codigo_local_explicito(texto):
    intent = classificar_codigo(texto)
    assert intent["intent"] == INTENT
    assert intent["cod_proc"] == "1010"
    assert "erro_periodo" not in intent


def test_importador_mantem_referencia_tuss(banco, tmp_path):
    from db import importar_procedimentos as imp
    from db.procedimento_reference import reference, VERSION
    pd.DataFrame({"competencia":["2026-04-01"], "nome_medico_header":["MEDICO TESTE UM"],
        "cód. Proc.":[10101012.0], "Procedimento":["CONSULTA CORROMPIDA"],
        "Realiz.":["10/04/2026"], "Paciente":["PACIENTE TESTE"],
        "Vlr. Repasse":[123.45], "Qtd":[1]}).to_excel(tmp_path / "db geral consulta.xlsx", index=False)
    with banco.get_conn() as conn:
        imp.importar_consultas(conn, str(tmp_path), {imp.normalizar("MEDICO TESTE UM"):"11111"})
        row=conn.execute("SELECT * FROM procedimentos ORDER BY id DESC LIMIT 1").fetchone()
    assert row["cod_proc"] == "10101012"
    assert row["procedimento"] == reference()["10101012"]["nome"]
    assert row["procedimento_original"] == "CONSULTA CORROMPIDA"
    assert row["procedimento_referencia"] == VERSION
    assert row["vlr_repasse"] == 123.45


@pytest.mark.parametrize("texto", [
    "qual meu faturamento total do código 30717027 em abril de 2026?",
    "quanto faturei com 30717027 em abril de 2026",
    "valor total do procedimento 30717027 em 04/2026",
])
def test_classifica_faturamento_codigo(texto):
    intent=classificar_codigo(texto)
    assert intent["intent"] == "faturamento_por_codigo"
    assert intent["mes"] == "2026-04"
    assert intent["cod_proc"] == "30717027"


def test_total_codigo_preciso_e_isolado(banco):
    from decimal import Decimal
    from bot.procedimento_codigo import faturamento_por_codigo
    with banco.get_conn() as conn:
        dados=faturamento_por_codigo(conn,"11111","30717027.0")
        assert dados["total"] == Decimal("740.70")
        assert dados["registros"] == 7
        assert faturamento_por_codigo(conn,"11111","30717027",mes="2026-04")["total"] == Decimal("617.25")
        assert faturamento_por_codigo(conn,"11111","30717027",ano=2025)["total"] == Decimal("123.45")
        conn.execute("UPDATE procedimentos SET qtd=9 WHERE crm='11111'")
        assert faturamento_por_codigo(conn,"11111","30717027")["total"] == Decimal("740.70")
        assert faturamento_por_codigo(conn,"11111","99999999")["registros"] == 0
        with pytest.raises(ValueError):
            faturamento_por_codigo(conn,"","30717027")


def test_total_codigo_zero_negativo_e_centavos(banco):
    from decimal import Decimal
    from bot.procedimento_codigo import faturamento_por_codigo
    with banco.get_conn() as conn:
        conn.execute("UPDATE procedimentos SET vlr_repasse=0 WHERE crm='11111'")
        assert faturamento_por_codigo(conn,"11111","30717027")["total"] == Decimal("0.00")
        for id,valor in [(1,0.1),(2,0.2),(3,-0.1),(4,0.1)]:
            conn.execute("UPDATE procedimentos SET vlr_repasse=? WHERE id=?",(valor,id))
        dados=faturamento_por_codigo(conn,"11111","30717027")
        assert dados["registros"] == 7
        assert dados["total"] == Decimal("0.30")


def test_valor_invalido_nao_inventa_total(banco):
    from bot.procedimento_codigo import faturamento_por_codigo, responder_faturamento_codigo
    with banco.get_conn() as conn:
        conn.execute("UPDATE procedimentos SET vlr_repasse='indisponivel' WHERE id=1")
        assert faturamento_por_codigo(conn,"11111","30717027")["total"] is None
        texto=responder_faturamento_codigo(conn,"11111",classificar_codigo("faturamento 30717027"))
        assert "Não é possível confirmar o total" in texto
        assert "R$" not in texto


def test_resposta_total_identidade_sem_modelo(banco,monkeypatch):
    from bot import responder
    monkeypatch.setattr(responder,"_humanizar",Mock(side_effect=AssertionError("Sem modelo")))
    intent=classificar_codigo("faturamento 30717027 em abril de 2026")
    intent["crm"]="22222"
    texto=responder.processar("5581999990001",intent,"ativo")
    assert "R$ 617,25" in texto
    assert "6 registros" in texto
    assert "Antes de impostos, rateio e glosas" in texto
    assert "PACIENTE" not in texto
    assert "não está cadastrado" in responder.processar("5581999990003",intent,"ativo")


def test_faturamento_continuacao_e_troca_para_lista():
    ctx={"intent":INTENT,"params":{"cod_proc":"30717027","mes":"2026-04","pagina":1}}
    total=classificar_codigo("e o total?",ctx)
    assert total["intent"] == "faturamento_por_codigo"
    assert total["mes"] == "2026-04"
    assert classificar_codigo("quanto recebi em 2025",ctx) is None
    financeiro={"intent":"faturamento_por_codigo","params":total}
    lista=classificar_codigo("listar pacientes",financeiro)
    assert lista["intent"] == INTENT and lista["pagina"] == 0
    assert lista["mes"] == "2026-04"
    assert classificar_codigo("e o total?",None) is None


def test_liquido_por_codigo_nao_confunde_com_bruto():
    intent=classificar_codigo("qual o valor líquido do código 30717027")
    assert intent["intent"] == "faturamento_por_codigo"
    assert "Não há líquido apurado por código" in intent["erro_periodo"]
    assert classificar_codigo("faturamento do código") == {"cod_proc":None,"pagina":0,"intent":"faturamento_por_codigo"}


def test_webhook_faturamento_e_lista_sem_envio_real(banco,monkeypatch):
    from bot import webhook as wh, estado
    monkeypatch.setattr(wh,"_verificar_ou_registrar_jid",lambda *a:False)
    monkeypatch.setattr(wh,"_enviar_digitando",lambda *a:None)
    monkeypatch.setattr(wh,"classificar_completo",Mock(side_effect=AssertionError("Sem modelo")))
    monkeypatch.setattr(wh,"_crm_autenticado",lambda *a:"11111")
    monkeypatch.setattr(wh,"filtrar_cross_tenant",lambda texto,crm:(texto,[]))
    enviados=[]
    def enviar(tel,texto,intencao=None,crm=None):
        enviados.append(texto)
        estado.gravar_mensagem_log(tel,"out",texto,intencao=intencao,crm=crm)
    monkeypatch.setattr(wh,"enviar",enviar)
    for i,texto in enumerate(["faturamento do código 30717027 em abril de 2026","listar pacientes","ver mais"]):
        payload={"event":"messages.upsert","data":{"key":{"remoteJid":"5581999990001@s.whatsapp.net","fromMe":False,"id":f"fat-{i}"},"message":{"conversation":texto}}}
        assert wh._processar_webhook(payload)["status"] == "ok"
    assert "R$ 617,25" in enviados[0]
    assert "Registros 1 a 5 de 6" in enviados[1]
    assert "Registros 6 a 6 de 6" in enviados[2]
    assert all(h["content"]==REGISTRO_PRIVADO for h in estado.get_historico("5581999990001"))
    with banco.get_conn() as conn:
        assert all(r[0]==REGISTRO_PRIVADO for r in conn.execute("SELECT conteudo FROM mensagens_log"))


@pytest.mark.parametrize('texto,intent', [
    ('não quero mais receber mensagens sobre código 30717027','opt_out'),
    ('por favor, não quero mais receber relatórios do código 30717027','opt_out'),
    ('/parar 30717027','opt_out'),
    ('falar com gestão sobre código 30717027','escalacao_humana'),
    ('quero falar com a gestão sobre código 30717027','escalacao_humana'),
    ('/menu 30717027','ajuda'),
])
def test_controles_precedem_codigo(texto,intent):
    assert classificar_regex(texto)['intent'] == intent
    assert classificar_codigo(texto) is None


@pytest.mark.parametrize('texto', [
    'pacientes da sinovectomia total código 30717027',
    'liste pacientes da artroplastia total 30717027',
    'total de pacientes do código 30717027',
])
def test_total_anatomico_ou_de_pacientes_nao_e_faturamento(texto):
    assert classificar_codigo(texto)['intent'] == INTENT


@pytest.mark.parametrize('texto', [
    'código 30717027 no hospital X',
    'faturamento do código 30717027 da paciente Maria',
    'código 30717027 exceto Unimed',
    'código 30717027 pelo convênio Unimed e Bradesco',
])
def test_filtro_nao_suportado_bloqueia_consulta(texto):
    from bot.procedimento_codigo import responder_codigo, responder_faturamento_codigo
    intent=classificar_codigo(texto)
    assert intent.get('erro_filtro')
    conn=Mock()
    conn.execute.side_effect=AssertionError('Filtro ignorado não pode consultar banco')
    for responder in (responder_codigo,responder_faturamento_codigo):
        resposta=responder(conn,'11111',intent)
        assert 'Não vou mostrar' in resposta
        assert 'R$' not in resposta
    conn.execute.assert_not_called()


@pytest.mark.parametrize('intent', [INTENT,'faturamento_por_codigo'])
def test_mes_continuacao_preserva_codigo_tipo_e_ano(intent):
    ctx={'intent':intent,'params':{'cod_proc':'30717027','mes':'2025-04','pagina':2}}
    novo=classificar_codigo('e em maio?',ctx)
    assert novo['intent']==intent
    assert novo['cod_proc']=='30717027'
    assert novo['mes']=='2025-05'
    assert novo['pagina']==0
    assert not novo.get('erro_periodo')
    anual=classificar_codigo('e em 2026?',ctx)
    assert anual['ano']==2026 and anual['mes'] is None
    assert classificar_codigo('e em maio?',None) is None


def test_filtro_pendente_nao_some_na_continuacao():
    pedido=classificar_codigo('faturamento código 30717027 em abril de 2025 no hospital X')
    ctx={'intent':pedido['intent'],'params':pedido}
    for texto in ('e em maio?','e o total?','listar pacientes','ver mais'):
        proximo=classificar_codigo(texto,ctx)
        assert proximo.get('erro_filtro'),texto
    sem_filtro=classificar_codigo('sem filtros adicionais',ctx)
    assert not sem_filtro.get('erro_filtro')
    assert sem_filtro['mes']=='2025-04'
    assert sem_filtro['intent']=='faturamento_por_codigo'
    assert not classificar_codigo('faturamento código 30717027 em 2026',ctx).get('erro_filtro')


def test_webhook_periodo_filtro_e_retomada(banco,monkeypatch):
    from bot import webhook as wh, estado
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'classificar_completo',Mock(side_effect=AssertionError('Sem modelo')))
    monkeypatch.setattr(wh,'_crm_autenticado',lambda *a:'11111')
    monkeypatch.setattr(wh,'filtrar_cross_tenant',lambda texto,crm:(texto,[]))
    enviados=[]
    monkeypatch.setattr(wh,'enviar',lambda tel,texto,**kwargs:enviados.append(texto))
    perguntas=['faturamento código 30717027 em dezembro de 2025', 'e em abril de 2026?',
               'só Unimed', 'e o total?', 'sem filtros adicionais','listar pacientes']
    for i,texto in enumerate(perguntas):
        payload={'event':'messages.upsert','data':{'key':{'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,'id':f'route-{i}'},'message':{'conversation':texto}}}
        assert wh._processar_webhook(payload)['status']=='ok'
    assert 'R$ 123,45' in enviados[0]
    assert 'R$ 617,25' in enviados[1]
    assert 'R$ 370,35' in enviados[2] and 'R$ 370,35' in enviados[3]
    assert 'Convênio: UNIMED' in enviados[2]
    assert 'R$ 617,25' in enviados[4]
    assert 'Registros 1 a 5 de 6' in enviados[5]
    assert all(h['content']==REGISTRO_PRIVADO for h in estado.get_historico('5581999990001'))


@pytest.mark.parametrize('texto,intent', [
    ('não quero mais receber mensagens sobre código 30717027','opt_out'),
    ('falar com gestão sobre código 30717027','escalacao_humana'),
])
def test_webhook_controle_nao_executa_busca(banco,monkeypatch,texto,intent):
    from bot import webhook as wh, estado
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'classificar_completo',Mock(side_effect=AssertionError('Sem modelo')))
    monkeypatch.setattr(wh,'_crm_autenticado',lambda *a:'11111')
    monkeypatch.setattr(wh,'filtrar_cross_tenant',lambda texto,crm:(texto,[]))
    monkeypatch.setattr(wh,'enviar',Mock())
    processar=Mock(return_value='Atendido no teste')
    monkeypatch.setattr(wh,'processar',processar)
    estado.set_contexto('5581999990001','faturamento_por_codigo',{'cod_proc':'30717027','mes':'2026-04'})
    payload={'event':'messages.upsert','data':{'key':{'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,'id':'control'},'message':{'conversation':texto}}}
    assert wh._processar_webhook(payload)['status']=='ok'
    assert processar.call_args.args[1]['intent']==intent
    assert estado.get_contexto('5581999990001') is None


@pytest.mark.parametrize('resultado', ['ok','http_error','timeout','sem_contato'])
def test_encaminhamento_so_confirma_envio_verificado(banco,monkeypatch,resultado):
    import requests
    from bot.responder import processar
    monkeypatch.setenv('NUMERO_GESTAO','' if resultado=='sem_contato' else '5581999999999')
    post=Mock()
    if resultado=='http_error':
        post.return_value.raise_for_status.side_effect=requests.HTTPError('Falha sintética')
    if resultado=='timeout':
        post.side_effect=requests.Timeout('Falha sintética')
    monkeypatch.setattr(requests,'post',post)
    texto=processar('5581999990001',{'intent':'escalacao_humana'},'ativo')
    if resultado=='ok':
        assert 'enviei sua solicitação' in texto
        assert 'Medico Teste Um' in texto
        post.return_value.raise_for_status.assert_called_once()
    else:
        assert 'enviei sua solicitação' not in texto
        assert 'Já avisei' not in texto
    if resultado=='sem_contato':
        post.assert_not_called()
        assert 'não está configurado' in texto


@pytest.mark.parametrize('texto', [
    'faturamento do código 30717027 só da Unimed em abril de 2026',
    'faturamento do código 30717027 em abril de 2026 pelo convênio Unimed',
    'faturamento código 30717027 da Unimed em 04/2026',
])
def test_convênio_extraido_com_periodo(texto):
    intent=classificar_codigo(texto)
    assert intent['convenio']=='unimed'
    assert intent['mes']=='2026-04'
    assert intent['intent']=='faturamento_por_codigo'
    assert not intent.get('erro_filtro')


def test_filtro_convenio_soma_contagem_e_pacientes(banco):
    from decimal import Decimal
    from bot.procedimento_codigo import faturamento_por_codigo
    with banco.get_conn() as conn:
        total=faturamento_por_codigo(conn,'11111','30717027',mes='2026-04',convenio='Unimed')
        lista=buscar_por_codigo(conn,'11111','30717027',mes='2026-04',convenio='Unimed')
    assert total['registros']==lista['registros']==3
    assert total['total']==Decimal('370.35')
    assert {r['convenio'] for r in lista['linhas']}=={'UNIMED'}
    assert total['convenio']=='UNIMED'


def test_convenio_não_encontrado_nao_amplia_busca(banco):
    from bot.procedimento_codigo import responder_faturamento_codigo
    with banco.get_conn() as conn:
        intent=classificar_codigo('faturamento código 30717027 convênio OUTRO CONVENIO')
        texto=responder_faturamento_codigo(conn,'11111',intent)
    assert 'Não encontrei esse convênio' in texto
    assert 'R$' not in texto
    assert not intent['convenio_opcoes']


def test_real_bradesco_separado_e_ambiguidade(banco):
    from decimal import Decimal
    from bot.procedimento_codigo import faturamento_por_codigo, responder_faturamento_codigo
    with banco.get_conn() as conn:
        conn.execute("UPDATE procedimentos SET convenio='BRADESCO SAUDE' WHERE crm='11111' AND convenio='BRADESCO'")
        conn.execute("UPDATE procedimentos SET convenio='REAL BRADESCO' WHERE crm='11111' AND convenio='UNIMED'")
        intent=classificar_codigo('faturamento código 30717027 só Bradesco em abril de 2026')
        resposta=responder_faturamento_codigo(conn,'11111',intent)
        assert 'mais de um convênio' in resposta
        assert 'R$' not in resposta
        assert intent['convenio_opcoes']==['BRADESCO SAUDE','REAL BRADESCO']
        novo=classificar_codigo('REAL BRADESCO',{'intent':intent['intent'],'params':intent})
        resultado=responder_faturamento_codigo(conn,'11111',novo)
        assert 'R$ 370,35' in resultado
        assert 'Convênio: REAL BRADESCO' in resultado
        assert 'convenio_opcoes' not in novo
        assert faturamento_por_codigo(conn,'11111','30717027',mes='2026-04',convenio='Bradesco Saúde')['total']==Decimal('246.90')
        assert 'OUTRO CONVENIO' not in resposta


def test_convenio_preservado_em_paginacao_periodo_e_remocao():
    ctx={'intent':'faturamento_por_codigo','params':{'cod_proc':'30717027','mes':'2025-04','convenio':'UNIMED RECIFE'}}
    for texto in ('listar pacientes','e o total?','e em maio?'):
        novo=classificar_codigo(texto,ctx)
        assert novo['convenio']=='UNIMED RECIFE'
    novo=classificar_codigo('e em maio?',ctx)
    assert novo['mes']=='2025-05'
    for texto in ('todos os convênios','sem filtros adicionais'):
        novo=classificar_codigo(texto,ctx)
        assert not novo.get('convenio')
        assert novo['mes']=='2025-04'
        assert novo['intent']=='faturamento_por_codigo'
    assert classificar_codigo('faturamento código 30717027 em 2026',ctx).get('convenio') is None


def test_paginacao_filtrada_com_duplicidades(banco):
    from decimal import Decimal
    from bot.procedimento_codigo import faturamento_por_codigo
    with banco.get_conn() as conn:
        conn.execute("UPDATE procedimentos SET convenio='UNIMED' WHERE crm='11111'")
        um=buscar_por_codigo(conn,'11111','30717027',convenio='Unimed')
        dois=buscar_por_codigo(conn,'11111','30717027',convenio='Unimed',pagina=1)
        assert um['registros']==7 and len(um['linhas'])==5 and len(dois['linhas'])==2
        assert not {r['id'] for r in um['linhas']} & {r['id'] for r in dois['linhas']}
        assert faturamento_por_codigo(conn,'11111','30717027',convenio='Unimed')['total']==Decimal('740.70')


def test_webhook_escolha_convenio_sem_expor_outro_medico(banco,monkeypatch):
    from bot import webhook as wh, estado
    with banco.get_conn() as conn:
        conn.execute("UPDATE procedimentos SET convenio='UNIMED RECIFE' WHERE crm='11111' AND convenio='UNIMED'")
        conn.execute("UPDATE procedimentos SET convenio='UNIMED INTERCAMBIO' WHERE crm='11111' AND convenio='BRADESCO'")
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'classificar_completo',Mock(side_effect=AssertionError('Sem modelo')))
    monkeypatch.setattr(wh,'_crm_autenticado',lambda *a:'11111')
    monkeypatch.setattr(wh,'filtrar_cross_tenant',lambda texto,crm:(texto,[]))
    enviados=[]
    monkeypatch.setattr(wh,'enviar',lambda tel,texto,**kw:enviados.append(texto))
    perguntas=['faturamento código 30717027 em abril de 2026 só Unimed','UNIMED RECIFE','listar pacientes','todos os convênios']
    for i,texto in enumerate(perguntas):
        payload={'event':'messages.upsert','data':{'key':{'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,'id':f'insurer-{i}'},'message':{'conversation':texto}}}
        assert wh._processar_webhook(payload)['status']=='ok'
    assert 'mais de um convênio' in enviados[0]
    assert 'R$ 370,35' in enviados[1]
    assert 'Registros 1 a 3 de 3' in enviados[2]
    assert 'Registros 1 a 5 de 6' in enviados[3]
    assert not any('OUTRO CONVENIO' in t for t in enviados)
    assert all(h['content']==REGISTRO_PRIVADO for h in estado.get_historico('5581999990001'))


@pytest.mark.parametrize('texto', ['Quais pacientes realizaram esse código?', 'Quem realizou esse procedimento?', 'Liste os pacientes desse código'])
def test_continuacao_lista_apos_faturamento(texto):
    ctx={'intent':'faturamento_por_codigo','params':{'cod_proc':'30717027','mes':'2026-04','convenio':'UNIMED','pagina':2}}
    i=classificar_codigo(texto,ctx)
    assert i['intent']=='pacientes_por_codigo'
    assert i['cod_proc']=='30717027' and i['mes']=='2026-04' and i['convenio']=='UNIMED'
    assert i['pagina']==0


def test_continuacao_lista_nao_remove_filtro_nao_suportado():
    ctx={'intent':'faturamento_por_codigo','params':{'cod_proc':'30717027','erro_filtro':'filtro pendente'}}
    assert classificar_codigo('Quais pacientes realizaram esse código?',ctx).get('erro_filtro')
