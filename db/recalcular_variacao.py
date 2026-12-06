"""
Recalcula variacao_pct para todos os repasses do banco,
comparando cada competência com a anterior disponível.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn

if __name__ == "__main__":
    conn = get_conn()

    todos = conn.execute("""
        SELECT crm, competencia, vlr_liquido
        FROM repasses
        ORDER BY crm, competencia
    """).fetchall()

    atualizados = 0

    for row in todos:
        crm        = row["crm"]
        competencia = row["competencia"]
        liquido    = row["vlr_liquido"]

        ano, mes = map(int, competencia.split("-"))
        comp_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"

        anterior = conn.execute(
            "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
            (crm, comp_ant)
        ).fetchone()

        if anterior and anterior["vlr_liquido"] != 0:
            variacao = round((liquido - anterior["vlr_liquido"]) / abs(anterior["vlr_liquido"]) * 100, 1)
        else:
            variacao = None

        conn.execute(
            "UPDATE repasses SET variacao_pct = ? WHERE crm = ? AND competencia = ?",
            (variacao, crm, competencia)
        )
        atualizados += 1

    conn.commit()
    conn.close()

    print(f"✅ Variação recalculada para {atualizados} repasse(s).")
