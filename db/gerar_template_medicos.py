"""
Gera um CSV com os médicos encontrados nos Excel que ainda não têm cadastro.
O usuário preenche CRM, telefone e link_powerbi, depois roda importar_medicos.py.
"""
import os
import sys
import csv
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn, init_db

PASTA_PADRAO = "./data"
CSV_SAIDA    = os.path.join(os.path.dirname(__file__), "medicos_template.csv")


def normalizar(nome) -> str:
    if pd.isna(nome):
        return ""
    return str(nome).strip().upper()


def coletar_nomes(pasta: str) -> set:
    nomes = set()

    for arq, col in [
        ("db geral produtividade.xlsx", "Nome Médico"),
        ("db geral cirurgia.xlsx",      "nome_medico_header"),
        ("db geral consulta.xlsx",      "nome_medico_header"),
    ]:
        path = os.path.join(pasta, arq)
        if not os.path.exists(path):
            print(f"  ⚠️  Não encontrado: {arq}")
            continue
        df = pd.read_excel(path, usecols=[col])
        nomes.update(df[col].dropna().apply(normalizar).unique())

    nomes.discard("")
    return nomes


if __name__ == "__main__":
    pasta = input(f"Pasta com os Excel [{PASTA_PADRAO}]: ").strip() or PASTA_PADRAO

    init_db()
    conn = get_conn()
    cadastrados = {row["nome"] for row in conn.execute("SELECT nome FROM medicos").fetchall()}
    conn.close()

    print("\nColetando nomes dos Excel...")
    todos = coletar_nomes(pasta)
    novos = sorted(todos - {n.upper() for n in cadastrados})

    print(f"{len(novos)} médico(s) sem cadastro → gerando {CSV_SAIDA}\n")

    with open(CSV_SAIDA, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["nome", "crm", "telefone", "link_powerbi", "rateio_fixo", "ativo"])
        writer.writeheader()
        for nome in novos:
            writer.writerow({
                "nome":         nome,
                "crm":          "",
                "telefone":     "",   # formato: 5521999990001
                "link_powerbi": "",
                "rateio_fixo":  0,
                "ativo":        1,
            })

    print(f"✅ Template gerado: {CSV_SAIDA}")
    print("   Preencha CRM e telefone no CSV e rode: python3 importar_medicos.py")
