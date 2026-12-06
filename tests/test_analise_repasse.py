from unittest.mock import Mock
import pytest
from tests.test_procedimento_codigo import banco
from bot.analise_repasse import classificar_analise, responder_analise


def rep(conn, crm, mes, pagamento, produtividade=200, cirurgia=100, consulta=100, imposto=60, rateio=20, glosa=10):
    bruto=produtividade/2+cirurgia+consulta
    conn.execute('''INSERT INTO repasses (crm,competencia,mes_referencia,vlr_produtividade,
    vlr_cirurgia,vlr_consulta,vlr_bruto,vlr_imposto,vlr_rateio,vlr_glosa,vlr_liquido)
    VALUES (?,?,?,?,?,?,?,?,?,?,?)''',(crm,mes,pagamento,produtividade,cirurgia,consulta,bruto,imposto,rateio,glosa,bruto-imposto-rateio-glosa))


@pytest.mark.parametrize('texto,modo', [
 ('explique meu repasse','composicao'), ('por que recebi menos?','variacao'),
 ('como tenho repasse sem atendimentos?','cobertura'),
 ('como meu repasse aumentou?','variacao')])
def test_classifica_pergunta_analitica(texto,modo):
    assert classificar_analise(texto)['modo_analise']==modo


def test_periodo_explicito_e_contexto():
    assert classificar_analise('explique meu repasse da competência maio de 2026')['mes']=='2026-05'
    i=classificar_analise('por que recebi menos em maio de 2026?')
    assert i['base_periodo']=='pagamento'
    assert classificar_analise('explique meu repasse',{'intent':'mes_especifico','params':{'mes':'2025-12'}})['mes']=='2025-12'
    assert classificar_analise('explique meu repasse de todo ano de 2026').get('erro_analise')


def test_filtros_e_outro_medico_bloqueados():
    assert classificar_analise('explique o repasse do dr fulano').get('erro_analise')
    assert classificar_analise('explique meu repasse pelo convenio X').get('erro_analise')


def test_componentes_split_e_isolamento(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2026-02','2026-05')
        rep(c,'22222','2026-02','2026-05',cirurgia=9999)
        out=responder_analise(c,'11111',{'modo_analise':'composicao'})
    assert 'líquido de R$ 210,00' in out
    assert 'Produtividade (parcela do médico): R$ 100,00' in out
    assert 'Mês de pagamento de referência: 2026-05' in out
    assert 'não há procedimentos detalhados' in out
    assert '9.999' not in out


@pytest.mark.parametrize('formato', ['direto', 'explicacao', 'detalhado'])
@pytest.mark.parametrize('glosa', [0, 10])
def test_composicao_discrimina_descontos_em_todos_os_formatos(banco, formato, glosa):
    with banco.get_conn() as c:
        rep(c, '11111', '2026-06', '2026-09', glosa=glosa)
        rep(c, '22222', '2026-06', '2026-09', cirurgia=9999)
        out = responder_analise(c, '11111', {
            'modo_analise': 'composicao', 'dialogo_semantico': True,
            'formato': formato, 'mes': '2026-09', 'base_periodo': 'pagamento',
            'discriminar_descontos': True,
        })
    separador = ': ' if formato == 'detalhado' else ' de '
    for nome, valor in [('impostos', '60,00'), ('rateio', '20,00'),
                        ('glosas', '10,00' if glosa else '0,00')]:
        assert f'{nome}{separador}r$ {valor}' in out.lower()
    assert 'Competência: 2026-06' in out
    assert 'pagamento de referência: 2026-09' in out
    assert ('R$ 210,00' if glosa else 'R$ 220,00') in out
    assert '9.999' not in out


def test_diferenca_atribuida_a_componentes(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2026-01','2026-04')
        rep(c,'11111','2026-02','2026-05',cirurgia=50,imposto=50,rateio=30)
        out=responder_analise(c,'11111',{'modo_analise':'variacao'})
    assert 'diminuiu R$ 50,00' in out
    assert 'Cirurgias: −R$ 50,00' in out
    assert 'Impostos: +R$ 10,00' in out and 'Rateio: −R$ 10,00' in out
    assert 'não comprovam causas' in out


def test_cobertura_nao_inventa_ausencia_de_atividade(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2026-02','2026-05')
        out=responder_analise(c,'11111',{'modo_analise':'cobertura'})
    assert 'não significa que você não realizou atendimentos' in out


def test_divergencia_bloqueia_explicacao(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2026-02','2026-05')
        c.execute("UPDATE repasses SET vlr_liquido=999 WHERE crm='11111'")
        out=responder_analise(c,'11111',{'modo_analise':'composicao'})
    assert 'não reconciliam' in out


def test_sem_mes_anterior_nao_substitui_por_outro(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2025-12','2026-03')
        rep(c,'11111','2026-02','2026-05')
        out=responder_analise(c,'11111',{'modo_analise':'variacao'})
    assert 'não o de 2026-01' in out


def test_mes_pagamento_resolve_competencia(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2026-02','2026-05')
        intent=classificar_analise('explique o repasse pago em maio de 2026')
        out=responder_analise(c,'11111',intent)
    assert 'Competência: 2026-02' in out
    assert intent['mes']=='2026-02' and intent['base_periodo']=='competencia'


def test_webhook_pergunta_e_continuacao_sem_modelo(banco,monkeypatch):
    from bot import webhook as wh, estado
    with banco.get_conn() as c:
        rep(c,'11111','2026-01','2026-04')
        rep(c,'11111','2026-02','2026-05',cirurgia=50)
    tel='5581999990001'
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'filtrar_cross_tenant',lambda r,c:(r,[]))
    monkeypatch.setattr(wh,'_crm_autenticado',lambda *a:'11111')
    modelo=Mock(side_effect=AssertionError('não usar modelo para inventar explicação'))
    monkeypatch.setattr(wh,'classificar_completo',modelo)
    enviados=[]
    monkeypatch.setattr(wh,'enviar',lambda jid,texto,**kw:enviados.append(texto))
    for i,texto in enumerate(['explique meu repasse','e a diferença?']):
        wh._processar_webhook({'event':'messages.upsert','data':{'key':{'remoteJid':tel+'@s.whatsapp.net','fromMe':False,'id':f'analise-{i}'},'message':{'conversation':texto}}})
    assert len(enviados)==2 and 'diminuiu R$ 50,00' in enviados[1]
    assert estado.get_contexto(tel)['params']['mes']=='2026-02'
    modelo.assert_not_called()


def test_pergunta_curta_e_descontos_preservam_operacao():
    ctx={'intent':'mes_especifico','params':{'mes':'2026-02'}}
    assert classificar_analise('por que caiu?',ctx)['modo_analise']=='variacao'
    ctx['intent']='analise_repasse'
    assert classificar_analise('e os descontos?',ctx)['modo_analise']=='composicao'


def test_queda_mes_anterior_preserva_contexto_do_repasse():
    texto = 'A queda em relação ao mês anterior.'
    intent = classificar_analise(texto, {'intent': 'ultimo_mes', 'params': {}})
    assert intent['modo_analise'] == 'variacao'
    assert 'mes' not in intent

    intent = classificar_analise(texto, {
        'intent': 'dialogo_semantico',
        'params': {'mes': '2026-06', 'base_periodo': 'competencia'},
    })
    assert intent['modo_analise'] == 'variacao'
    assert intent['mes'] == '2026-06'
    assert intent['base_periodo'] == 'competencia'


def test_relatorio_nao_duplica_saudacao():
    from bot.responder import _humanizar
    corpo='Olá, Dr. Teste Completo!\nRelatório'
    assert _humanizar('TESTE COMPLETO',corpo,'ultimo_mes')==corpo


def test_lista_sem_periodo_esclarece_consolidado_sem_detalhe(banco):
    from bot.responder import processar
    with banco.get_conn() as c:
        rep(c,'11111','2026-02','2026-05')
        c.execute("DELETE FROM procedimentos WHERE crm='11111'")
    out=processar('5581999990001',{'intent':'procedimentos_mes'},'ativo')
    assert 'Existe repasse consolidado' in out
    assert 'não significa ausência' in out


@pytest.mark.parametrize('formato', ['direto','explicacao','detalhado'])
def test_variacao_compensada_reconcilia_e_interpreta_desconto(banco, formato):
    with banco.get_conn() as c:
        rep(c,'11111','2026-01','2026-04')
        rep(c,'11111','2026-02','2026-05',cirurgia=50,imposto=30,rateio=40)
        out=responder_analise(c,'11111',{'modo_analise':'variacao','dialogo_semantico':True,'formato':formato})
    assert 'diminuiu R$ 40,00' in out
    assert 'elevaram o líquido em R$ 30,00' in out
    assert 'reduziram em R$ 70,00' in out
    if formato != 'direto':
        assert 'Impostos: +R$ 30,00 no líquido (redução do valor registrado)' in out
        assert 'Cirurgias: −R$ 50,00' in out
    if formato == 'detalhado': assert 'Rateio: −R$ 20,00' in out
    if formato == 'explicacao': assert 'Demais alterações: −R$ 20,00' in out


@pytest.mark.parametrize('cirurgia,imposto,esperado', [
    (120,80,'não mudou'), (100,60,'não mudou'), (150,60,'aumentou R$ 50,00'),
    (100,100,'diminuiu R$ 40,00')])
def test_variacao_estavel_e_sentido_unico(banco, cirurgia, imposto, esperado):
    with banco.get_conn() as c:
        rep(c,'11111','2026-01','2026-04')
        rep(c,'11111','2026-02','2026-05',cirurgia=cirurgia,imposto=imposto)
        out=responder_analise(c,'11111',{'modo_analise':'variacao','dialogo_semantico':True})
    assert esperado in out
    if cirurgia==120: assert 'elevaram o líquido em R$ 20,00' in out and 'reduziram em R$ 20,00' in out
    if cirurgia==100 and imposto==60: assert 'componentes também permaneceram iguais' in out
    if imposto==100: assert 'Impostos: −R$ 40,00 no líquido (aumento do valor registrado)' in out
