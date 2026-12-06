import unittest
from prototipo import Fatos,validar,redigir
from unittest.mock import AsyncMock
from types import SimpleNamespace

class Validacao(unittest.TestCase):
    def setUp(self):
        self.f=Fatos('composicao',{'liquido':'R$ 80,00','bruto':'R$ 100,00','descontos':'R$ 20,00'},'', 'Competência: 2026-06.','fallback')
    def test_substitui_valores(self):
        out=validar('Seu líquido foi {{liquido}}: {{bruto}} de bruto menos {{descontos}} de descontos.',self.f)
        self.assertIn('R$ 80,00',out)
    def test_rejeita_invalidos(self):
        prefix='Seu líquido foi {{liquido}}: bruto {{bruto}} menos descontos {{descontos}}. '
        for extra in ['Mais R$ 99,00.', 'Desconto de 20%.', '{{outro_medico}}', 'Provavelmente houve atraso.', 'Seu líquido caiu.', '{{liquido}}', 'Descontos de responsabilidade sua ou dos prazos.', 'É o que você vai receber.', 'É o valor recebido.']:
            with self.subTest(extra=extra),self.assertRaises(ValueError): validar(prefix+extra,self.f)
    def test_rejeita_fato_ausente(self):
        with self.assertRaises(ValueError):validar('Seu líquido foi {{liquido}}.',self.f)

class Fallback(unittest.IsolatedAsyncioTestCase):
    async def test_falha_tecnica_retorna_texto_conferido(self):
        f=Fatos('composicao',{},'', 'referencia','TEXTO CONFERIDO')
        result=await redigir(SimpleNamespace(run=AsyncMock(side_effect=TimeoutError())),f,'explicar')
        self.assertTrue(result['fallback'])
        self.assertEqual(result['texto'],'TEXTO CONFERIDO')
    async def test_saida_invalida_nao_e_exibida(self):
        f=Fatos('composicao',{},'', 'referencia','TEXTO CONFERIDO')
        agent=SimpleNamespace(run=AsyncMock(return_value=SimpleNamespace(output=SimpleNamespace(texto='Receba R$ 999,00'))))
        result=await redigir(agent,f,'explicar')
        self.assertTrue(result['fallback'])
        self.assertEqual(result['texto'],'TEXTO CONFERIDO')

if __name__=='__main__':unittest.main()
