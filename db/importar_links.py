"""
Importa links do Power BI de links_powerbi.xlsx para a tabela medicos.
Colunas esperadas: crm, médico, link
"""
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn
from utils import normalizar_crm

XLSX_PATH = "./links_powerbi.xlsx"

if __name__ == "__main__":
    if not os.path.exists(XLSX_PATH):
        print(f"Arquivo não encontrado: {XLSX_PATH}")
        sys.exit(1)

    df = pd.read_excel(XLSX_PATH, dtype=str)
    df.columns = [c.strip().lower() for c in df.columns]

    conn = get_conn()
    atualizados = 0
    nao_encontrados = []

    for _, row in df.iterrows():
        crm  = normalizar_crm(row.get("crm"))
        link = str(row.get("link", "") or "").strip()

        if not crm or not link or link == "nan":
            continue

        result = conn.execute(
            "UPDATE medicos SET link_powerbi = ? WHERE crm = ?", (link, crm)
        )
        if result.rowcount:
            atualizados += 1
        else:
            nao_encontrados.append(crm)

    conn.commit()
    conn.close()

    print(f"✅ {atualizados} link(s) atualizado(s).")
    if nao_encontrados:
        print(f"\n⚠️  {len(nao_encontrados)} CRM(s) não encontrados no banco:")
        for crm in nao_encontrados:
            print(f"   • {crm}")
