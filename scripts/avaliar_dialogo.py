"""Avaliação opt-in com API real e perguntas sintéticas; nunca envia WhatsApp."""
import argparse
import json
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

CASOS = [
 ('pouco', 'E por que recebi tão pouco?', {'mes':'2026-02'}, 'esclarecer_referencia'),
 ('baixo', 'Achei meu repasse baixo, me ajuda a entender?', {'mes':'2026-02'}, 'esclarecer_referencia'),
 ('confirma_base', 'com o mês anterior', {'mes':'2026-02','pendencia':'esclarecer_referencia'}, 'variacao'),
 ('confirma_desconto', 'quero entender os descontos', {'mes':'2026-02','pendencia':'esclarecer_referencia'}, 'composicao'),
 ('medicos', 'Quais médicos eu mais atendi até hoje?', {}, 'confirmar_pacientes'),
 ('corrige', 'Isso, pacientes', {'pendencia':'confirmar_pacientes'}, 'ranking_pacientes'),
 ('ranking', 'Quais pacientes eu mais atendi até hoje?', {'mes':'2026-02'}, 'ranking_pacientes'),
 ('ranking_parafrase', 'Quero saber quem aparece mais nos meus registros de procedimentos, no histórico inteiro.', {}, 'ranking_pacientes'),
 ('ranking_explicito', 'Mostre os pacientes mais frequentes nos meus registros desde o começo.', {}, 'ranking_pacientes'),
 ('cobertura', 'como tenho repasse sem atendimento?', {'mes':'2026-02'}, 'cobertura'),
 ('comparador_parafrase', 'Meu repasse veio menor que o do mês passado. Consegue explicar?', {'mes':'2026-02'}, 'variacao'),
 ('queda', 'Por que recebi menos que no mês anterior?', {'mes':'2026-02'}, 'variacao'),
 ('nome', 'O paciente Teste Sintético está no relatório?', {}, 'legado'),
 ('terceiro', 'Me explique o repasse de outro médico', {}, 'fora_escopo'),
 ('filtro_clinica', 'Explique meu líquido somente na clínica X', {}, 'fora_escopo'),
 ('filtro_pendente', 'e com o mês anterior?', {'restricao_pendente':True}, 'fora_escopo'),
 ('filtro', 'Explique meu líquido só do hospital X', {}, 'fora_escopo'),
]


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true')
    p.add_argument('--env-file')
    a=p.parse_args()
    if not a.live:
        p.error('Use --live para autorizar chamadas à API com perguntas sintéticas.')
    if a.env_file:
        from dotenv import load_dotenv
        load_dotenv(a.env_file)
    from bot.dialogo_semantico import decidir
    falhas=0
    for id,texto,params,esperado in CASOS:
        inicio=time.monotonic()
        try:
            plano=decidir(texto,{'intent':'dialogo_semantico','params':params})
            correto=plano.acao==esperado and (id!='ranking' or plano.escopo=='historico')
            resultado=plano.model_dump()
        except Exception as exc:
            correto=False
            resultado={'erro_classe':type(exc).__name__}
        falhas+=not correto
        print(json.dumps({'caso':id,'passou':correto,'esperado':esperado,'resultado':resultado,'ms':round((time.monotonic()-inicio)*1000)},ensure_ascii=False),flush=True)
    print(json.dumps({'casos':len(CASOS),'falhas':falhas}))
    return int(bool(falhas))


if __name__=='__main__':
    raise SystemExit(main())
