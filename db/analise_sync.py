"""Sync opt-in de uma competência final, transação por repasse e readback."""
from decimal import Decimal
import hashlib
import json
import os
import re
import time

from db.analise_repasse import analisar_repasse, _anterior, _valor

FINANCEIROS = ('vlr_produtividade', 'vlr_cirurgia', 'vlr_consulta', 'vlr_bruto',
              'vlr_imposto', 'vlr_rateio', 'vlr_glosa', 'vlr_liquido')


def _mes(valor):
    if not isinstance(valor, str) or not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', valor):
        raise ValueError('Competência explícita AAAA-MM obrigatória')
    return valor


def digest_registro(row, clinic_id, quantidade):
    valores = {}
    for campo in FINANCEIROS:
        d = Decimal(str(row[campo]))
        if not d.is_finite():
            raise ValueError('Valor financeiro não finito')
        valores[campo] = str(d.normalize())
    dados = dict(versao=1, clinic_id=clinic_id, crm=row['crm'],
                 competencia=_mes(row['competencia']),
                 pagamento=row.get('mes_referencia') or None,
                 quantidade=quantidade, valores=valores)
    return hashlib.sha256(json.dumps(dados, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def gerar_projecao(row, clinic_id, quantidade, anterior=None, quantidade_base=None):
    composicao = analisar_repasse(row, quantidade_registros=quantidade)
    if composicao.disponibilidade != 'disponivel':
        raise ValueError('Repasse atual inválido ou não reconciliado')
    if row.get('mes_referencia'):
        _mes(row['mes_referencia'])
    variacao = analisar_repasse(row, operacao='variacao', anterior=anterior,
                               quantidade_registros=quantidade)
    if variacao.disponibilidade == 'base_incompativel':
        raise ValueError('Base comparativa incompatível')
    return dict(versao=1, digest=digest_registro(row, clinic_id, quantidade),
                base_digest=digest_registro(anterior, clinic_id, quantidade_base) if anterior else None,
                composicao=composicao.to_dict(), variacao=variacao.to_dict())


def _conferir_readback(obtido, payload, quantidade_items):
    for chave in ('clinic_id', 'doctor_crm', 'competencia', 'status', 'mes_referencia',
                  'analytics', 'analytics_digest'):
        if obtido.get(chave) != payload.get(chave):
            raise ValueError('Readback divergente do payload analítico')
    for chave in ('faturamento_total', 'impostos', 'rateio', 'total_glosa', 'total_liquido',
                  'vlr_consulta', 'vlr_cirurgia', 'vlr_produtividade'):
        if Decimal(str(obtido[chave])) != Decimal(str(payload[chave])):
            raise ValueError('Readback financeiro divergente')
    if not obtido.get('analytics_synced_at') or obtido.get('items_count') != quantidade_items:
        raise ValueError('Readback incompleto')


def sincronizar_competencia(clinic_id, sqlite_path, competencia, *, dry_run=True):
    # Imports do adaptador não pertencem ao domínio puro do contrato.
    from db import supabase_sync as sync
    _mes(competencia)
    sync.assert_safe_target(clinic_id)
    clinic_id = clinic_id.lower()
    inicio = time.monotonic()
    conn = sync._abrir_sqlite_ro(sqlite_path)
    try:
        conn.execute('BEGIN')  # valores, comparação e detalhes no mesmo snapshot SQLite
        placeholders = ','.join('?' for _ in sync.CRMS_TESTE)
        rows = conn.execute(f'SELECT * FROM repasses WHERE competencia=? AND crm NOT IN ({placeholders}) ORDER BY crm',
                            (competencia, *sync.CRMS_TESTE)).fetchall()
        client = None if dry_run else sync.create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_ROLE_KEY'])
        doctor_map = {} if dry_run else sync.carregar_doctor_map(client, clinic_id)
        sucessos, itens, erros = 0, 0, []
        for raw in rows:
            row = dict(raw)
            try:
                procs = conn.execute('SELECT * FROM procedimentos WHERE crm=? AND competencia=?',
                                     (row['crm'], competencia)).fetchall()
                glosas = conn.execute('SELECT * FROM glosas WHERE crm=? AND competencia=?',
                                      (row['crm'], competencia)).fetchall()
                anterior = conn.execute('SELECT * FROM repasses WHERE crm=? AND competencia=?',
                                        (row['crm'], _anterior(competencia))).fetchone()
                n_base = conn.execute('SELECT count(*) FROM procedimentos WHERE crm=? AND competencia=?',
                                     (row['crm'], _anterior(competencia))).fetchone()[0] if anterior else None
                projecao = gerar_projecao(row, clinic_id, len(procs), dict(anterior) if anterior else None, n_base)
                payload = sync.map_repasse(row, clinic_id, doctor_id=doctor_map.get(row['crm']))
                # Mesmo centavo do contrato e das colunas numeric(12,2), antes do
                # envio: resíduos de REAL não podem causar falso erro no readback.
                for campo in ('faturamento_total', 'impostos', 'rateio', 'total_glosa',
                              'total_liquido', 'vlr_consulta', 'vlr_cirurgia', 'vlr_produtividade'):
                    payload[campo] = str(_valor(payload[campo]))
                payload.update(mes_referencia=row.get('mes_referencia') + '-01' if row.get('mes_referencia') else None,
                               analytics=projecao, analytics_digest=projecao['digest'])
                items = [sync.map_procedimento(dict(p), '') for p in procs] + [sync.map_glosa(dict(g), '') for g in glosas]
                for item in items:
                    item.pop('repasse_id')  # o servidor resolve o vínculo, nunca o JSON do cliente
                if not dry_run:
                    result = client.rpc('sync_analytics_repasse', {'p_repasse': payload, 'p_items': items}).execute().data
                    _conferir_readback(result, payload, len(items))
                sucessos += 1
                itens += len(items)
            except Exception as exc:
                erros.append((row['crm'], competencia, sync._safe_error_msg(exc)))
        return dict(sucessos=sucessos, erros=erros, duracao_s=time.monotonic()-inicio,
                    items_planejados=itens, dry_run=dry_run, competencia=competencia)
    finally:
        conn.close()
