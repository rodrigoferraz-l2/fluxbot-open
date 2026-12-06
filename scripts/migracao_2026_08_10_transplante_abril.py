"""Migração 2026-08-10 (parte 2) — transplante da competência 2026-04.

Abril/2026 foi finalizado no Mac em 09/07 (rateio real R$901,24/médico), sincado
pro FluxBoard, mas nunca chegou no medicos.db do Hetzner — o bot respondia "não
encontrei" pra um mês que o app mostra. Este script copia repasses (35),
procedimentos (1155) e glosas (32) de 2026-04 a partir do DB de transferência
(extraído do medicos.db do iCloud, fonte do sync original do FluxBoard).

Trava de valor: totais por médico das DEMAIS competências não podem mudar, e o
total inserido de abril tem que bater com o DB de origem ao centavo. Idempotente
(aborta se 2026-04 já existir no destino). Depois, recalcula variacao_pct.

Uso: python3 migracao_2026_08_10_transplante_abril.py <origem_abril.db> <destino_medicos.db>
"""
import sys
import sqlite3

src_path, dst_path = sys.argv[1], sys.argv[2]
src = sqlite3.connect(src_path); src.row_factory = sqlite3.Row
dst = sqlite3.connect(dst_path); dst.row_factory = sqlite3.Row

if dst.execute("SELECT COUNT(*) FROM repasses WHERE competencia='2026-04'").fetchone()[0]:
    sys.exit("ABORTADO: 2026-04 já existe no destino.")

antes_outros = {r["crm"]: r["t"] for r in dst.execute(
    "SELECT crm, ROUND(SUM(vlr_liquido),2) t FROM repasses WHERE competencia!='2026-04' GROUP BY crm")}
total_origem = src.execute(
    "SELECT ROUND(SUM(vlr_liquido),2) FROM repasses WHERE competencia='2026-04'").fetchone()[0]

ins = {"repasses": 0, "procedimentos": 0, "glosas": 0}
for tab in ins:
    rows = src.execute(f"SELECT * FROM {tab} WHERE competencia='2026-04'").fetchall()
    for r in rows:
        cols = [c for c in r.keys() if c != "id"]  # id AUTOINCREMENT do destino
        dst.execute(
            f"INSERT INTO {tab} ({','.join(cols)}) VALUES ({','.join('?'*len(cols))})",
            [r[c] for c in cols])
    ins[tab] = len(rows)

depois_outros = {r["crm"]: r["t"] for r in dst.execute(
    "SELECT crm, ROUND(SUM(vlr_liquido),2) t FROM repasses WHERE competencia!='2026-04' GROUP BY crm")}
total_destino = dst.execute(
    "SELECT ROUND(SUM(vlr_liquido),2) FROM repasses WHERE competencia='2026-04'").fetchone()[0]

if antes_outros != depois_outros or total_origem != total_destino:
    dst.rollback()
    sys.exit(f"ABORTADO: trava de valor ({total_origem} vs {total_destino}).")

# variacao_pct: recalcula pros meses cujo mês anterior mudou (2026-04 e 2026-05)
for comp, ant in (("2026-04", "2026-03"), ("2026-05", "2026-04")):
    for r in dst.execute("SELECT crm, vlr_liquido FROM repasses WHERE competencia=?", (comp,)).fetchall():
        row_ant = dst.execute(
            "SELECT vlr_liquido FROM repasses WHERE crm=? AND competencia=?",
            (r["crm"], ant)).fetchone()
        var = None
        if row_ant and row_ant["vlr_liquido"]:
            var = round((r["vlr_liquido"] - row_ant["vlr_liquido"]) / abs(row_ant["vlr_liquido"]) * 100, 1)
        dst.execute("UPDATE repasses SET variacao_pct=? WHERE crm=? AND competencia=?",
                    (var, r["crm"], comp))

dst.commit()
print(f"transplantado: {ins['repasses']} repasses + {ins['procedimentos']} procedimentos "
      f"+ {ins['glosas']} glosas | líquido abril: R$ {total_destino:,.2f} (bate com a origem)")
src.close(); dst.close()
