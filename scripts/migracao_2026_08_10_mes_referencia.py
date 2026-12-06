"""Migração 2026-08-10 — correções da análise da conversa do Dr. Wagner (2026-08-09).

1. repasses da competência 2026-05: mes_referencia '2026-05' → '2026-08'.
   Foram importados via importar_tudo com o default antigo --offset 0; a regra
   A clínica é +3 (produção de maio paga até 10/agosto). Todas as outras competências
   do banco seguem +3 — esta era a única fora do padrão, e quebrava o fallback
   de "mês de pagamento" do mes_especifico no bot.

2. procedimentos com convenio 'nan' (NaN do pandas virando string no import
   antigo) → ''. O ranking de convênios já exclui vazio.

Não altera NENHUM valor financeiro (trava de valor preservada por definição:
só mes_referencia e um rótulo de convênio). Idempotente. Requer backup prévio.

Uso (no servidor):  python3 migracao_2026_08_10_mes_referencia.py /opt/fluxbot/db/medicos.db
"""
import sys
import sqlite3

db = sys.argv[1] if len(sys.argv) > 1 else "/opt/fluxbot/db/medicos.db"
conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row

# Trava de valor: soma do líquido por médico antes/depois tem que bater
antes = {r["crm"]: r["total"] for r in conn.execute(
    "SELECT crm, ROUND(SUM(vlr_liquido), 2) AS total FROM repasses GROUP BY crm")}

cur = conn.execute(
    "UPDATE repasses SET mes_referencia = '2026-08' "
    "WHERE competencia = '2026-05' AND mes_referencia = '2026-05'")
n_ref = cur.rowcount

cur = conn.execute(
    "UPDATE procedimentos SET convenio = '' WHERE LOWER(TRIM(convenio)) = 'nan'")
n_nan = cur.rowcount

depois = {r["crm"]: r["total"] for r in conn.execute(
    "SELECT crm, ROUND(SUM(vlr_liquido), 2) AS total FROM repasses GROUP BY crm")}

if antes != depois:
    conn.rollback()
    sys.exit("ABORTADO: total por médico mudou — nada foi gravado.")

conn.commit()

resto = conn.execute(
    "SELECT COUNT(*) FROM repasses WHERE competencia='2026-05' AND mes_referencia!='2026-08'"
).fetchone()[0]
print(f"mes_referencia corrigido: {n_ref} linha(s) | convenio 'nan' limpo: {n_nan} linha(s)")
print(f"linhas 2026-05 ainda fora do padrão: {resto}")
conn.close()
