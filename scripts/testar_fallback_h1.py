"""
Script de validação manual do fallback H1 (quando Haiku falha).

Monkey-patcha a função classificar() em bot/intent.py pra SEMPRE levantar
exceção, simulando um outage da API da Anthropic. Depois chama
classificar_completo() com uma mensagem que o regex NÃO pega (pra forçar
a cadeia a cair no Haiku → falha → fallback).

O teste passa se classificar_completo retornar {"intent": "fallback_menu", ...}
mesmo com Haiku quebrado.

Uso:
    python3 scripts/testar_fallback_h1.py
"""
import sys
import os
import logging

# Ajusta path pra importar o pacote
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Configura logging pra ver o caminho que a mensagem toma
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

from bot import intent as intent_mod

# Guarda função original (boa prática)
classificar_original = intent_mod.classificar

# Monkey-patch: substitui classificar por versão que SEMPRE falha
def classificar_quebrado(msg):
    raise RuntimeError("Haiku simulado fora do ar (monkey-patch de teste)")

intent_mod.classificar = classificar_quebrado

# Mensagens de teste — TODAS devem NÃO casar em regex,
# forçando ida pro Haiku → falha → fallback
mensagens_teste = [
    "o paciente João Silva foi atendido em março?",
    "quais procedimentos de consulta em março?",
    "me manda os dados detalhados",
]

print("=" * 70)
print("TESTE DE FALLBACK H1")
print("=" * 70)
print(f"\nHaiku foi monkey-patched para SEMPRE falhar.")
print(f"Testando {len(mensagens_teste)} mensagens que regex não captura.\n")

falhas = 0
for i, msg in enumerate(mensagens_teste, 1):
    print(f"\n--- Teste {i}/{len(mensagens_teste)} ---")
    print(f"Mensagem: {msg!r}")
    try:
        resultado = intent_mod.classificar_completo(msg)
        print(f"Resultado: {resultado}")

        if resultado.get("intent") == "fallback_menu":
            print("✅ PASSOU — fallback ativado corretamente")
        else:
            print(f"❌ FALHOU — esperava intent='fallback_menu', recebi {resultado.get('intent')!r}")
            falhas += 1
    except Exception as e:
        print(f"❌ FALHOU — exceção não capturada: {type(e).__name__}: {e}")
        falhas += 1

# Restaura função original (boa prática, mesmo que script vá terminar)
intent_mod.classificar = classificar_original

print("\n" + "=" * 70)
if falhas == 0:
    print(f"✅ TODOS OS {len(mensagens_teste)} TESTES PASSARAM — fallback H1 funcionando")
    sys.exit(0)
else:
    print(f"❌ {falhas}/{len(mensagens_teste)} FALHARAM — fallback H1 tem problema")
    sys.exit(1)
