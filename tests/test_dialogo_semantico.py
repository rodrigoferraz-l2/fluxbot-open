from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from tests.test_procedimento_codigo import banco
from tests.test_analise_repasse import rep
from bot import dialogo_semantico as d


@pytest.fixture(autouse=True)
def ligado(monkeypatch):
    monkeypatch.setenv('DIALOGO_SEMANTICO','1')
    monkeypatch.setenv('DIALOGO_SEMANTICO_CRMS','11111')


def test_esclarece_comparador_e_nao_escolhe_por_palavra(monkeypatch):
    monkeypatch.setattr(d,'decidir',lambda *a:d.Plano(acao='esclarecer_referencia'))
    ctx={'intent':'analise_repasse','params':{'mes':'2026-02'}}
    i=d.classificar_dialogo('E por que recebi tão pouco?',ctx)
    assert i['pendencia']=='esclarecer_referencia' and i['mes']=='2026-02'
    assert 'descontos' in d.responder_dialogo(None,'11111',i)


def test_tool_schema_e_contexto_sem_pacientes(monkeypatch):
    api=Mock(return_value=SimpleNamespace(content=[SimpleNamespace(type='tool_use',name='decidir',input={'acao':'composicao'})]))
    monkeypatch.setattr(d,'_get_client',lambda:SimpleNamespace(messages=SimpleNamespace(create=api)))
    d.decidir('explique meu repasse',{'params':{'mes':'2026-02','paciente':'NOME PRIVADO','sql':'DROP'}})
    call=api.call_args.kwargs
    assert 'NOME PRIVADO' not in str(call) and 'DROP' not in str(call)
    assert call['tool_choice']['name']=='decidir'
    assert 'crm' not in call['tools'][0]['input_schema']['properties']


@pytest.mark.parametrize('payload',[{'acao':'composicao','crm':'22222'},{'acao':'sql'},{'acao':'composicao','mes':'maio'},{'acao':'composicao','valor':999}])
def test_plano_invalido_falha_fechado(monkeypatch,payload):
    api=Mock(return_value=SimpleNamespace(content=[SimpleNamespace(type='tool_use',name='decidir',input=payload)]))
    monkeypatch.setattr(d,'_get_client',lambda:SimpleNamespace(messages=SimpleNamespace(create=api)))
    assert d.classificar_dialogo('explique meu repasse')['intent']=='falha_tecnica'


def test_ranking_historico_nao_herda_mes(monkeypatch,banco):
    monkeypatch.setattr(d,'decidir',lambda *a:d.Plano(acao='ranking_pacientes',escopo='historico'))
    i=d.classificar_dialogo('Quais pacientes eu mais atendi até hoje?',{'params':{'mes':'2026-02'}})
    assert 'mes' not in i
    with banco.get_conn() as c:
        out=d.responder_dialogo(c,'11111',i)
    assert 'PACIENTE SINTETICO' in out and 'EXCLUSIVO B' not in out
    assert 'atendimentos únicos' in out


def test_ranking_vazio_nao_pede_nome(banco):
    with banco.get_conn() as c:
        out=d.responder_dialogo(c,'33333',{'objetivo':'ranking_pacientes'})
    assert 'não consigo montar esse ranking' in out
    assert 'João' not in out


def test_webhook_reparo_pendente_continua_e_privacidade(banco,monkeypatch):
    from bot import webhook as wh, estado
    tel='5581999990001'
    planos=iter([d.Plano(acao='confirmar_pacientes',escopo='historico'),d.Plano(acao='ranking_pacientes',escopo='historico')])
    estados=[]
    def decidir(texto,ctx):
        estados.append(ctx)
        return next(planos)
    monkeypatch.setattr(d,'decidir',decidir)
    monkeypatch.setattr(wh,'_verificar_ou_registrar_jid',lambda *a:False)
    monkeypatch.setattr(wh,'_enviar_digitando',lambda *a:None)
    monkeypatch.setattr(wh,'filtrar_cross_tenant',lambda r,c:(r,[]))
    monkeypatch.setattr(wh,'_crm_autenticado',lambda *a:'11111')
    monkeypatch.setattr(wh,'classificar_completo',Mock(side_effect=AssertionError('não usar busca por nome')))
    enviados=[]
    monkeypatch.setattr(wh,'enviar',lambda jid,texto,**kw:enviados.append(texto))
    for i,texto in enumerate(['Quais médicos eu mais atendi até hoje?','Isso, pacientes']):
        wh._processar_webhook({'event':'messages.upsert','data':{'key':{'remoteJid':tel+'@s.whatsapp.net','fromMe':False,'id':f'dialogo-{i}'},'message':{'conversation':texto}}})
    assert 'Você quis dizer' in enviados[0]
    assert 'registros de procedimentos' in enviados[1]
    assert estados[1]['params']['pendencia']=='confirmar_pacientes'
    assert all('PACIENTE SINTETICO' not in t['content'] for t in estado.get_historico(tel))
    assert 'Você também pode perguntar' not in enviados[1]


def test_cobertura_nao_repete_no_mesmo_contexto(banco):
    with banco.get_conn() as c:
        rep(c,'11111','2026-02','2026-05')
        i={'objetivo':'cobertura','mes':'2026-02'}
        assert 'não há procedimentos' in d.responder_dialogo(c,'11111',i)
        assert i['cobertura_avisada']
        i['objetivo']='composicao'
        out=d.responder_dialogo(c,'11111',i)
    assert 'não há procedimentos' not in out
    assert 'descontados' in out


@pytest.mark.parametrize('texto', ['Explique meu líquido só do hospital X',
    'por que recebi pouco somente na clínica X?', 'explique meu repasse pelo convênio X'])
def test_filtro_bloqueado_antes_do_modelo(monkeypatch,texto):
    api=Mock(side_effect=AssertionError('não chamar modelo'))
    monkeypatch.setattr(d,'_get_client',api)
    i=d.classificar_dialogo(texto)
    assert i['restricao_pendente']
    assert i['objetivo']=='fora_escopo'
    api.assert_not_called()


def test_filtro_nao_desaparece_na_continuacao(monkeypatch):
    monkeypatch.setattr(d,'_get_client',Mock(side_effect=AssertionError('não chamar modelo')))
    ctx={'intent':d.INTENT,'params':{'mes':'2026-02','restricao_pendente':True}}
    bloqueado=d.classificar_dialogo('e comparado com o mês anterior?',ctx)
    assert bloqueado['restricao_pendente']
    livre=d.classificar_dialogo('sem filtros adicionais',ctx)
    assert livre['objetivo']=='composicao' and not livre.get('restricao_pendente')


@pytest.mark.parametrize('referencia,acao',[('mes_anterior','variacao'),('bruto','composicao')])
def test_referencia_resolvida_nao_gera_pergunta_redundante(monkeypatch,referencia,acao):
    api=Mock(return_value=SimpleNamespace(content=[SimpleNamespace(type='tool_use',name='decidir',input={'acao':'esclarecer_referencia','referencia':referencia})]))
    monkeypatch.setattr(d,'_get_client',lambda:SimpleNamespace(messages=SimpleNamespace(create=api)))
    assert d.decidir('explique meu repasse').acao==acao


def test_parafrase_elegivel_para_planejamento():
    assert d.elegivel('Meu repasse veio menor que o do mês passado. Consegue explicar?',None)


@pytest.mark.parametrize('texto',['explique meu repasse','explica meu repasse','consegue explicar meu repasse?'])
def test_formas_de_explicar_entram_no_planejamento(texto):
    assert d.elegivel(texto,None)


@pytest.mark.parametrize('texto', [
    'Quais pacientes eu mais atendi até hoje?',
    'Quais os pacientes que eu mais atendi?',
])
def test_pedido_explicito_nao_reconfirma_pacientes(monkeypatch, texto):
    api = Mock(return_value=SimpleNamespace(content=[SimpleNamespace(
        type='tool_use', name='decidir', input={
            'acao': 'confirmar_pacientes', 'mes': '2026-02', 'escopo': 'contexto',
        })]))
    monkeypatch.setattr(d, '_get_client', lambda: SimpleNamespace(messages=SimpleNamespace(create=api)))
    intent = d.classificar_dialogo(texto, {'params': {'mes': '2026-02'}})
    assert intent['objetivo'] == 'ranking_pacientes'
    assert 'pendencia' not in intent and 'mes' not in intent


@pytest.mark.parametrize('texto', [
    'Quais médicos eu mais atendi até hoje?',
    'Não quero saber quais pacientes eu mais atendi',
    'Quais pacientes eu mais atendi em junho?',
])
def test_correcao_explicita_nao_amplia_pedido(monkeypatch, texto):
    api = Mock(return_value=SimpleNamespace(content=[SimpleNamespace(
        type='tool_use', name='decidir', input={'acao': 'confirmar_pacientes'},
    )]))
    monkeypatch.setattr(d, '_get_client', lambda: SimpleNamespace(messages=SimpleNamespace(create=api)))
    assert d.decidir(texto).acao == 'confirmar_pacientes'


@pytest.mark.parametrize('lista,crm', [('', '11111'), ('22222', '11111'), ('11111', None), ('11111', '1111'), ('*', '11111')])
def test_piloto_falha_fechado_sem_chamar_modelo(monkeypatch, lista, crm):
    monkeypatch.setenv('DIALOGO_SEMANTICO_CRMS', lista)
    api = Mock(side_effect=AssertionError('não chamar modelo fora do piloto'))
    monkeypatch.setattr(d, '_get_client', api)
    assert d.classificar_dialogo_piloto('explique meu repasse', None, crm) is None
    api.assert_not_called()


def test_piloto_respeita_chave_geral(monkeypatch):
    monkeypatch.setenv('DIALOGO_SEMANTICO', '0')
    assert d.classificar_dialogo_piloto('explique meu repasse', None, '11111') is None


def test_piloto_aceita_apenas_crm_exato(monkeypatch):
    monkeypatch.setenv('DIALOGO_SEMANTICO_CRMS', ' 22222, 11111 ')
    monkeypatch.setattr(d, 'decidir', lambda *a: d.Plano(acao='composicao'))
    assert d.classificar_dialogo_piloto('explique meu repasse', None, '11111')['objetivo'] == 'composicao'
