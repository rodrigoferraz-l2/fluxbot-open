"""
Lê DADOS MÉDICOS.xlsx e insere/atualiza a tabela medicos.
Colunas esperadas: crm, medico_executante, nome_medico_header
Telefone fica em branco — adicione depois via update_telefones.py ou direto no banco.
"""
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn, init_db
from utils import normalizar_crm

ARQUIVO = "./dados_medicos.xlsx"


if __name__ == "__main__":
    if not os.path.exists(ARQUIVO):
        print(f"Arquivo não encontrado: {ARQUIVO}")
        sys.exit(1)

    df = pd.read_excel(ARQUIVO)
    print(f"{len(df)} médico(s) encontrados no arquivo.")

    init_db()
    conn = get_conn()

    inseridos  = 0
    ignorados  = []

    for _, row in df.iterrows():
        crm = normalizar_crm(row.get("crm"))
        nome = str(row.get("nome_medico_header", "") or "").strip().upper()

        if not crm or not nome:
            ignorados.append(nome or "(sem nome)")
            continue

        conn.execute("""
            INSERT INTO medicos (nome, crm, telefone, ativo)
            VALUES (?, ?, '', 1)
            ON CONFLICT(crm) DO UPDATE SET
                nome  = excluded.nome,
                ativo = excluded.ativo
        """, (nome, crm))
        inseridos += 1

    conn.commit()
    conn.close()

    print(f"✅ {inseridos} médico(s) cadastrado(s) (telefone em branco — preencha depois).")
    if ignorados:
        print(f"\n⚠️  {len(ignorados)} linha(s) ignorada(s) por CRM ou nome em branco:")
        for n in ignorados:
            print(f"   • {n}")
