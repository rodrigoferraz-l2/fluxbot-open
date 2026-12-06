"""Regressões sintéticas derivadas de conversas, sem identidade ou dados reais."""
from decimal import Decimal
import pytest
from tests.test_procedimento_codigo import banco
from tests.test_analise_repasse import rep
from bot.esclarecimentos import classificar, responder, SEM_BAIXAS
from bot.procedimento_codigo import classificar_codigo
from bot.analise_repasse import _componentes, _confere, _explicar_variacao
from db.calculo_repasse import calcular


@pytest.mark.parametrize('texto',['O que tenho de cirurgia faturada a receber?', 'O que ainda não recebi e devo receber nos próximos meses?'])
def test_baixas_sem_confirmacao_nao_geram_previsao(texto,banco):
    assert classificar(texto)['assunto']=='baixas'
    with banco.get_conn() as c:assert responder(c,'11111',classificar(texto))==SEM_BAIXAS


def test_glosas_repetidas_preservam_ano():
    r=classificar('Um relatório de glosas',{'intent':'campo_isolado','params':{'ano':2025,'campo':'glosa'}})
    assert r['ano']==2025 and r['campo']=='glosa'


@pytest.mark.parametrize('texto',['nome do paciente com cod 30717027','nome do paciente com o código 30717027'])
def test_nome_e_campo_pedido_nao_filtro(texto):
    assert not classificar_codigo(texto).get('erro_filtro')


def test_filtro_de_paciente_real_continua_bloqueado():
    assert classificar_codigo('procedimento código 30717027 da paciente Ana').get('erro_filtro')


def test_termo_do_extrato_e_explicado(banco):
    i=classificar('Quando você fala participação, o que quer dizer? Explique melhor, por favor')
    with banco.get_conn() as c:assert 'porcentagem do seu bruto' in responder(c,'11111',i)


def test_referencia_e_ciclo_nao_afirmam_credito(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2026-06','2026-09')
        out=responder(c,'11111',classificar('Será pago que mês?'))
        assert 'referência 2026-09' in out and 'Não tenho confirmação' in out
        out=responder(c,'11111',classificar('O repasse referente a produção de maio é feito em agosto, correto?'))
        assert '2026-05' in out and '2026-08' in out and 'não confirma' in out


def test_arredondamento_so_quando_reproduz_calculo_inteiro():
    encontrou=False
    for cent in range(1,100):
        r={'vlr_produtividade':cent/100,'vlr_cirurgia':0.0,'vlr_consulta':0.0}
        r.update(calcular(r['vlr_produtividade'],0,0,0,0))
        partes=_componentes(r)
        assert _confere(r,partes)
        if any(k.startswith('Arredondamento') for k in partes):encontrou=True
        alterado={**r,'vlr_liquido':float(Decimal(str(r['vlr_liquido']))+Decimal('0.02'))}
        assert not _confere(alterado,_componentes(alterado))
    assert encontrou


def test_variacao_aceita_arredondamento_em_so_um_mes():
    base={'vlr_produtividade':0.03,'vlr_cirurgia':0.0,'vlr_consulta':0.0,**calcular(.03,0,0,0,0)}
    atual={'vlr_produtividade':2.0,'vlr_cirurgia':0.0,'vlr_consulta':0.0,**calcular(2.,0,0,0,0)}
    texto=' '.join(_explicar_variacao(_componentes(atual),_componentes(base),'detalhado'))
    assert 'Arredondamento' in texto


def test_texto_livre_nao_afirma_pagamento(banco):
    from bot.responder import processar
    out=processar('5581999990001',{'intent':'previsao_pagamento','resposta_direta':'Você já recebeu até julho de 2026.'},'ativo')
    assert out==SEM_BAIXAS


def test_comparacao_institucional_com_possessivo_bloqueada():
    i=classificar('Qual o percentual de produção total da clínica em relação a minha produção')
    assert i['objetivo']=='escopo_clinica'


def test_lista_codigos_mostra_codigos_e_respeita_crm(banco):
    with banco.get_conn() as c:
        out=responder(c,'11111',{'assunto':'codigos','mes':'2026-07'})
    assert '30717027' in out and 'registros' in out and 'EXCLUSIVO B' not in out


def test_encerramento_limpa_pendencia_sem_descadastrar(banco,monkeypatch):
    from bot import webhook as wh,estado
    tel='5581999990001';out=[]
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'enviar',lambda jid,texto,**kw:out.append(texto))
    estado.set_contexto(tel,'pacientes_por_codigo',{'cod_proc':'30717027','erro_filtro':'erro'})
    estado.set_pendente_disambiguacao(tel,{'candidatos':['SINTETICO']})
    wh._processar_webhook({'event':'messages.upsert','data':{'key':{'remoteJid':tel+'@s.whatsapp.net','fromMe':False,'id':'encerrar-regressao'},'message':{'conversation':'Obrigado'}}})
    assert out==['Por nada. Até mais!']
    assert not estado.get_contexto(tel) and not estado.get_pendente_disambiguacao(tel)
    with banco.get_conn() as c:assert c.execute("select ativo from medicos where crm='11111'").fetchone()[0]==1


def test_confirmacao_nao_substitui_pendencia():
    assert classificar('ok')['intent']=='confirmacao_breve'
    assert classificar('ok',{'intent':'dialogo_semantico','params':{'pendencia':'confirmar_pacientes'}}) is None


def test_comparativo_historico_nao_exige_dois_meses(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2026-01','2026-04')
        rep(c,'11111','2026-03','2026-06',cirurgia=150)
        rep(c,'22222','2026-03','2026-06',cirurgia=9999)
        out=responder(c,'11111',classificar('faça um comparativo de todos os meses'))
    assert '2026-01: R$ 210,00' in out and '+R$ 50,00' in out
    assert 'registro anterior' in out and '9.999' not in out


def test_esclarecimento_nao_grava_consulta_sensivel(banco,monkeypatch):
    from bot import webhook as wh,estado
    tel='5581999990001'
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'enviar',lambda *a,**kw:None)
    pergunta='O que tenho da paciente SINTETICA CONFIDENCIAL a receber?'
    wh._processar_webhook({'event':'messages.upsert','data':{'key':{'remoteJid':tel+'@s.whatsapp.net','fromMe':False,'id':'privacidade-esclarecimento'},'message':{'conversation':pergunta}}})
    with banco.get_conn() as c:
        assert not any('SINTETICA CONFIDENCIAL' in (r[0] or '') for r in c.execute('select conteudo from mensagens_log'))
    assert all('SINTETICA CONFIDENCIAL' not in r['content'] for r in estado.get_historico(tel))


@pytest.mark.parametrize('texto',['Eu recebi da paciente Ana?', 'Foi pago o procedimento do paciente Sintetico?'])
def test_recebimento_paciente_nao_vira_ranking_e_verifica_cobertura(texto,banco):
    i=classificar(texto,{'params':{'mes':'2026-02'}})
    assert i['assunto']=='baixa_paciente' and i['mes']=='2026-02'
    with banco.get_conn() as c:
        out=responder(c,'11111',i)
    assert 'Não tenho procedimentos detalhados' in out and SEM_BAIXAS in out

def test_recebimento_com_detalhes_nao_confirma_baixa(banco):
    with banco.get_conn() as c:
        out=responder(c,'11111',{'assunto':'baixa_paciente','mes':'2026-07'})
    assert out==SEM_BAIXAS
