import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from composicao_controlada import Composicao, Escolha, explicar, renderizar


def fatos(b='100.00', d='20.00', l='80.00'):
    return Composicao(bruto=b, descontos=d, liquido=l,
        referencia='Competência: junho/2026. Referência de pagamento: setembro/2026.', anterior='RESPOSTA ATUAL')


class ComposicaoTest(unittest.IsolatedAsyncioTestCase):
    def test_todos_formatos_com_saldos_limite(self):
        for b,d,l in [('100','20','80'),('100','150','-50'),('0','0','0'),('100','100','0'),('0.03','0.02','0.01'),('1000000','1','999999')]:
            for formato in ('direto','explicacao','detalhado'):
                with self.subTest(b=b,d=d,formato=formato):
                    f=fatos(b,d,l)
                    out=renderizar(f,Escolha(formato=formato))
                    self.assertIn(f.referencia,out)
                    self.assertNotIn('receber',out)
                    self.assertNotIn('dívida',out)
    async def test_inconsistencia_faz_fallback_sem_chamar_modelo(self):
        for b,d,l in [('100','20','81'),('-100','20','-120'),('1.001','0','1.001')]:
            agent=SimpleNamespace(run=AsyncMock())
            result=await explicar(agent,fatos(b,d,l),'Explique')
            self.assertTrue(result['fallback'])
            self.assertEqual(result['texto'],'RESPOSTA ATUAL')
            agent.run.assert_not_called()
    async def test_modelo_nao_recebe_valores_ou_referencia(self):
        agent=SimpleNamespace(run=AsyncMock(return_value=SimpleNamespace(output=Escolha(formato='direto'))))
        result=await explicar(agent,fatos(),'Seja breve')
        self.assertFalse(result['fallback'])
        self.assertEqual(agent.run.call_args.args,('Seja breve',))
        self.assertNotIn('deps',agent.run.call_args.kwargs)
    async def test_falha_tecnica(self):
        agent=SimpleNamespace(run=AsyncMock(side_effect=TimeoutError()))
        result=await explicar(agent,fatos(),'Explique')
        self.assertEqual(result['texto'],'RESPOSTA ATUAL')
    def test_saida_nao_aceita_texto_livre(self):
        for obj in [{'formato':'inventado'},{'formato':'direto','texto':'Você recebeu dinheiro'}]:
            with self.assertRaises(ValueError): Escolha.model_validate(obj)

if __name__ == '__main__': unittest.main()
