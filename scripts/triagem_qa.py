"""Fila de sinais agregados e QA sintético, sem importar o runtime do bot."""
import argparse
import json
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
SUITE = (
    'tests/test_replay_correcoes.py',
    'tests/test_dialogo_fluxo.py',
    'tests/test_consistencia_conversa.py',
    'tests/test_procedimento_codigo.py',
    'tests/test_qualidade_conversa.py',
    'tests/test_triagem_qa.py',
)
TIPOS = ('correcao_explicita', 'desistencia', 'possivel_reformulacao', 'resposta_repetida')


def coletar(db, desde):
    """Lê apenas metadados. Não exporta texto, telefone, CRM ou identificador."""
    path = Path(db).resolve(strict=True)
    conn = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    try:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        fila, cobertura, lacunas = [], [], []
        sinais_acumulados = None
        ultima_entrada = None
        if 'qualidade_conversa' in tabelas:
            colunas = {r[1] for r in conn.execute('PRAGMA table_info(qualidade_conversa)')}
            if 'sinais' in colunas:
                sinais_acumulados = conn.execute('SELECT COALESCE(SUM(sinais),0) FROM qualidade_conversa').fetchone()[0]
            lacunas.append('historico_de_sinais_indisponivel')
            for tipo in TIPOS:
                quantidade = conn.execute(
                    'SELECT COUNT(*) FROM qualidade_conversa WHERE atualizado_em >= ? AND ultimo_tipo = ?',
                    (int(desde.timestamp()), tipo),
                ).fetchone()[0]
                if quantidade:
                    fila.append({'id': 'sinal-' + tipo, 'sinal': tipo,
                                 'contatos_com_ultimo_sinal': quantidade,
                                 'estado': 'aguarda_reproducao',
                                 'proximo_passo': 'Revisar localmente o contexto e criar regressão sintética da resposta final.'})
            cobertura.append('qualidade_conversa: último estado por contato, não histórico de eventos; um turno posterior pode apagar ultimo_tipo.')
        else:
            lacunas.append('tabela_de_sinais_ausente')
            cobertura.append('qualidade_conversa ausente: sinais de insatisfação indisponíveis.')
        if 'mensagens_log' in tabelas:
            ultima_entrada = conn.execute("SELECT MAX(criado_em) FROM mensagens_log WHERE direcao='in'").fetchone()[0]
            # Formato sem offset usado pelo bot. A data de corte usa o mesmo relógio local.
            corte = desde.replace(tzinfo=None).isoformat()
            total, sem_intent = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(intencao IS NULL OR intencao = ''), 0) FROM mensagens_log WHERE direcao = 'in' AND criado_em >= ?",
                (corte,),
            ).fetchone()
            cobertura.append('mensagens_log: entradas sem intenção são lacuna de observabilidade, não prova de bug.')
        else:
            total = sem_intent = None
            lacunas.append('tabela_de_mensagens_ausente')
            cobertura.append('mensagens_log ausente: volume indisponível.')
        if total is None:
            estado = 'atividade_indisponivel'
        elif total == 0:
            estado = 'sem_atividade_na_janela'
            cobertura.append('Sem entradas na janela: não comprova operação saudável nem causa da inatividade.')
        elif fila:
            estado = 'sinais_a_investigar'
        else:
            estado = 'sem_sinais_no_ultimo_estado' if 'qualidade_conversa' in tabelas else 'sinais_indisponiveis'
        return {'fila': fila, 'entradas': total, 'entradas_sem_intencao': sem_intent,
                'limites': cobertura, 'bugs_confirmados': 0, 'estado': estado,
                'ultima_entrada': ultima_entrada, 'lacunas': lacunas,
                'sinais_acumulados_no_estado': sinais_acumulados}
    finally:
        conn.close()


def executar_qa(destino):
    """Executa somente casos sintéticos; relatório externo não inclui transcrições."""
    import os
    env = os.environ.copy()
    env.update(ANTHROPIC_API_KEY='teste-sem-acesso', EVOLUTION_URL='http://127.0.0.1:9',
               EVOLUTION_INSTANCE='teste', EVOLUTION_APIKEY='teste-sem-acesso',
               DIALOGO_SEMANTICO='0')
    junit = destino / 'qa.xml'
    log = destino / 'qa-local.log'
    with log.open('w') as out:
        result = subprocess.run([sys.executable, '-m', 'pytest', '-p', 'scripts.qa_sem_rede', *SUITE, '-q',
                                 '--junitxml=' + str(junit)], cwd=ROOT, env=env,
                                stdout=out, stderr=subprocess.STDOUT)
    resumo = {'exit_code': result.returncode, 'estado': 'aprovado' if result.returncode == 0 else 'falhou'}
    if junit.exists():
        suites = ET.parse(junit).getroot()
        for campo in ('tests', 'failures', 'errors', 'skipped'):
            resumo[campo] = sum(int(s.get(campo, 0)) for s in suites.iter('testsuite'))
    resumo['limite'] = 'Modelos e transporte simulados; não comprova qualidade do LLM real nem configuração de produção.'
    return resumo


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, help='SQLite local autorizado; acesso somente leitura')
    parser.add_argument('--desde', help='Data/hora ISO no relógio local do bot, sem offset')
    parser.add_argument('--fuso', help='Fuso IANA que gerou os logs, por exemplo America/Recife')
    parser.add_argument('--qa', action='store_true', help='Executar regressões sintéticas')
    parser.add_argument('--saida', type=Path, required=True, help='Diretório novo para evidências')
    args = parser.parse_args(argv)
    if not args.db and not args.qa:
        parser.error('Informe --db e/ou --qa.')
    if args.db and (not args.desde or not args.fuso):
        parser.error('--db exige --desde e --fuso explícitos.')
    desde = None
    if args.db:
        try:
            desde = datetime.fromisoformat(args.desde)
            if desde.tzinfo is not None:
                raise ValueError('offset')
            desde = desde.replace(tzinfo=ZoneInfo(args.fuso))
        except (ValueError, ZoneInfoNotFoundError):
            parser.error('--desde deve ser ISO sem offset e --fuso deve ser IANA válido.')
    args.saida = args.saida.resolve()
    args.saida.mkdir(parents=True, exist_ok=False)
    args.saida.chmod(0o700)
    relatorio = {'gerado_em_utc': datetime.now(timezone.utc).isoformat(),
                 'versao': 1, 'desde_local_bot': args.desde, 'fuso_bot': args.fuso,
                 'decisao': 'Revisão humana antes de correção, publicação ou contato com usuário.'}
    if args.db:
        relatorio['triagem'] = coletar(args.db, desde)
    if args.qa:
        relatorio['qa'] = executar_qa(args.saida)
    (args.saida / 'triagem-qa.json').write_text(json.dumps(relatorio, ensure_ascii=False, indent=2) + '\n')
    print('Relatório salvo. Nenhuma mensagem enviada ou alteração no banco.')
    return int(args.qa and relatorio['qa']['exit_code'] != 0)


if __name__ == '__main__':
    raise SystemExit(main())
