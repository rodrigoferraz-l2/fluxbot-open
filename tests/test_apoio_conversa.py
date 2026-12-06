from unittest.mock import Mock
import pytest
from bot.apoio_conversa import classificar, esclarecer
from tests.test_procedimento_codigo import banco


@pytest.mark.parametrize('texto',['ia testar','vou testar','estou testando','só testando'])
def test_teste_recebe_resposta_social(texto):
    assert classificar(texto)['motivo']=='teste'
    assert 'Pode testar' in esclarecer(motivo='teste')


@pytest.mark.parametrize('texto',['👍','👌','entendi','beleza'])
def test_confirmacao_nao_abre_menu(texto):
    assert classificar(texto)['motivo']=='confirmacao'
    assert esclarecer(motivo='confirmacao')=='Certo.'


@pytest.mark.parametrize('texto',['30717027','2026','1 cirurgia','entendi, mostre o bruto','vou testar o código 30717027'])
def test_nao_engole_consulta_real(texto):
    assert classificar(texto) is None


def test_nao_infere_valor_de_numero_solto():
    assert classificar('2')['motivo']=='numero'
    assert 'se refere' in esclarecer(motivo='numero')


@pytest.mark.parametrize('pendencia,palavra',[('esclarecer_referencia','descontos'),('confirmar_pacientes','pacientes')])
def test_emoji_nao_confirma_acao_ambigua(pendencia,palavra):
    ctx={'intent':'dialogo_semantico','params':{'pendencia':pendencia}}
    i=classificar('👍',ctx)
    assert i['motivo']=='pendencia'
    assert palavra in esclarecer(ctx,i['motivo'])


def test_reparo_nao_usa_modelo_nem_ecoa_historico(banco,monkeypatch):
    from bot import responder,estado
    monkeypatch.setattr(responder._ai.messages,'create',Mock(side_effect=AssertionError('segunda chamada')))
    tel='5581999990001'
    estado.set_contexto(tel,'pacientes_por_codigo',{'cod_proc':'30717027','mes':'2026-04'})
    out=responder.processar(tel,{'intent':'desconhecido','resposta_direta':'O paciente SEGREDO recebeu R$ 99.'},'ativo','repete',historico=[{'role':'user','content':'SEGREDO'}])
    assert 'esse código' in out and 'SEGREDO' not in out and '99' not in out


def test_privacidade_nao_vira_esclarecimento(banco):
    from bot.responder import processar
    texto='Só tenho acesso aos seus próprios dados. Não consigo consultar informações de outros médicos.'
    assert processar('5581999990001',{'intent':'desconhecido','resposta_direta':texto},'ativo')==texto


def preparar(monkeypatch):
    from bot import webhook as wh
    saidas=[]
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'enviar',lambda jid,texto,**kw:saidas.append(texto))
    monkeypatch.setattr(wh,'classificar_dialogo_piloto',lambda *a:None)
    def enviar(texto,id):
        wh._processar_webhook({'event':'messages.upsert','data':{'key':{'remoteJid':'5581999990001@s.whatsapp.net','fromMe':False,'id':id},'message':{'conversation':texto}}})
    return wh,saidas,enviar


def test_multiturno_social_preserva_mes_e_nao_repete_sugestao(banco,monkeypatch):
    from bot import estado
    wh,saidas,enviar=preparar(monkeypatch)
    monkeypatch.setattr(wh,'classificar_completo',lambda *a,**kw:{'intent':'campo_isolado','campo':'bruto','mes':'2026-07'})
    # Resultado simulado: este teste verifica fluxo, não cálculo financeiro.
    original=wh.processar
    monkeypatch.setattr(wh,'processar',lambda tel,i,*a,**kw:'Bruto consultado.' if i['intent']=='campo_isolado' else original(tel,i,*a,**kw))
    enviar('qual meu bruto de julho?','fluidez-1')
    assert 'Você também pode perguntar' in saidas[-1]
    enviar('👍','fluidez-2')
    assert saidas[-1]=='Certo.'
    assert estado.get_contexto('5581999990001')['params']['mes']=='2026-07'
    enviar('e o bruto?','fluidez-3')
    assert saidas[-1]=='Bruto consultado.'


def test_pedido_periodo_preserva_consulta(banco,monkeypatch):
    from bot import estado
    wh,saidas,enviar=preparar(monkeypatch)
    estado.set_contexto('5581999990001','procedimentos_mes',{'mes':'2026-01'})
    enviar('me mostra de outros meses','fluidez-periodo')
    assert saidas[-1]=='Qual mês e ano você quer consultar?'
    assert estado.get_contexto('5581999990001')['intent']=='procedimentos_mes'


def test_numero_nao_troca_assunto_ou_mes(banco,monkeypatch):
    from bot import estado
    wh,saidas,enviar=preparar(monkeypatch)
    estado.set_contexto('5581999990001','mes_especifico',{'mes':'2026-05'})
    enviar('2','fluidez-numero')
    assert 'se refere' in saidas[-1]
    assert estado.get_contexto('5581999990001')['params']['mes']=='2026-05'


@pytest.mark.parametrize('texto',['👍','2','ia testar'])
def test_apoio_nao_descarta_desambiguacao_paciente(banco,monkeypatch,texto):
    from bot import estado
    wh,saidas,enviar=preparar(monkeypatch)
    pendente={'candidatos':['PACIENTE SINTETICO UM','PACIENTE SINTETICO DOIS'],'competencia':'2026-07'}
    estado.set_pendente_disambiguacao('5581999990001',pendente)
    enviar(texto,'fluidez-paciente-'+texto)
    assert estado.get_pendente_disambiguacao('5581999990001')==pendente
    assert not any('PACIENTE SINTETICO' in s for s in saidas)


def test_segunda_tentativa_nao_repete_mesma_pergunta():
    ctx={'intent':'mes_especifico','params':{'mes':'2026-06'}}
    assert esclarecer(ctx)!=esclarecer(ctx,falhas=1)
    assert esclarecer(ctx,falhas=1).count('?')==1
