"""
Importa todos os procedimentos (cirurgias + consultas) linha a linha para a tabela procedimentos.

Uso:
    python3 importar_procedimentos.py          # importa tudo
    python3 importar_procedimentos.py 2026-01  # só uma competência
"""
import os
import sys
import pandas as pd
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn, init_db
from import_repasses import normalizar, parse_valor, PASTA_EXCEL


def _parse_data(val) -> str:
    """Converte para YYYY-MM-DD ou retorna string vazia."""
    try:
        ts = pd.to_datetime(val, errors="coerce")
        if pd.isna(ts):
            return ""
        return ts.strftime("%Y-%m-%d")
    except Exception:
        return ""


def importar_cirurgias(conn, pasta: str, crm_map: dict, competencia_filtro: str = None):
    path = os.path.join(pasta, "db geral cirurgia.xlsx")
    df = pd.read_excel(path)
    df["competencia"] = pd.to_datetime(df["competencia"], errors="coerce")
    df = df.dropna(subset=["competencia"])
    df["_comp"] = df["competencia"].dt.strftime("%Y-%m")

    if competencia_filtro:
        df = df[df["_comp"] == competencia_filtro]

    df["_nome"] = df["nome_medico_header"].apply(normalizar)
    df["Vlr. Repasse"] = parse_valor(df["Vlr. Repasse"])

    inseridos = 0
    for _, row in df.iterrows():
        crm = crm_map.get(row["_nome"])
        if not crm:
            continue
        conn.execute("""
            INSERT INTO procedimentos
                (crm, competencia, tipo, data_realizacao, cod_paciente, paciente,
                 atendimento, convenio, cod_proc, procedimento, qtd, vlr_repasse)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            crm, row["_comp"], "cirurgia",
            _parse_data(row.get("Realiz.")),
            str(row.get("Cód. Paciente", "") or ""),
            str(row.get("Paciente", "") or "").strip().upper(),
            str(row.get("Atend.", "") or ""),
            str(row.get("Convênio", "") or row.get("Convênio", "") or "").strip(),
            str(row.get("cód. Proc.", "") or ""),
            str(row.get("Procedimento", "") or "").strip(),
            int(float(row["Qtd"]) if pd.notna(row.get("Qtd")) else 1),
            float(row["Vlr. Repasse"]),
        ))
        inseridos += 1
    return inseridos


def importar_consultas(conn, pasta: str, crm_map: dict, competencia_filtro: str = None):
    path = os.path.join(pasta, "db geral consulta.xlsx")
    df = pd.read_excel(path)

    col_comp = next(c for c in df.columns if "compet" in c.lower())
    df["_comp_dt"] = pd.to_datetime(df[col_comp], errors="coerce")
    df = df.dropna(subset=["_comp_dt"])
    df["_comp"] = df["_comp_dt"].dt.strftime("%Y-%m")

    if competencia_filtro:
        df = df[df["_comp"] == competencia_filtro]

    df["_nome"] = df["nome_medico_header"].apply(normalizar)
    col_vlr = next(c for c in df.columns if "vlr" in c.lower() and "repasse" in c.lower())
    df[col_vlr] = parse_valor(df[col_vlr])

    inseridos = 0
    for _, row in df.iterrows():
        crm = crm_map.get(row["_nome"])
        if not crm:
            continue
        conn.execute("""
            INSERT INTO procedimentos
                (crm, competencia, tipo, data_realizacao, cod_paciente, paciente,
                 atendimento, convenio, cod_proc, procedimento, qtd, vlr_repasse)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            crm, row["_comp"], "consulta",
            _parse_data(row.get("Realiz.")),
            str(row.get("Cód. Paciente", "") or ""),
            str(row.get("Paciente", "") or "").strip().upper(),
            str(row.get("Atend.", "") or ""),
            str(row.get("Convênio", "") or "").strip(),
            str(row.get("cód. Proc.", "") or ""),
            str(row.get("Procedimento", "") or "").strip(),
            int(float(row["Qtd"]) if pd.notna(row.get("Qtd")) else 1),
            float(row[col_vlr]),
        ))
        inseridos += 1
    return inseridos


def importar_produtividade(conn, pasta: str, crm_map: dict, competencia_filtro: str = None):
    path = os.path.join(pasta, "db geral produtividade.xlsx")
    if not os.path.exists(path):
        return 0
    df = pd.read_excel(path)

    df["competencia"] = pd.to_datetime(df["competencia"], errors="coerce")
    df = df.dropna(subset=["competencia"])
    df["_comp"] = df["competencia"].dt.strftime("%Y-%m")

    if competencia_filtro:
        df = df[df["_comp"] == competencia_filtro]

    df["_nome"] = df["Nome Médico"].apply(normalizar)
    df["repasse/2"] = parse_valor(df["repasse/2"])

    inseridos = 0
    for _, row in df.iterrows():
        crm = crm_map.get(row["_nome"])
        if not crm:
            continue
        conn.execute("""
            INSERT INTO procedimentos
                (crm, competencia, tipo, data_realizacao, cod_paciente, paciente,
                 atendimento, convenio, cod_proc, procedimento, qtd, vlr_repasse)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            crm, row["_comp"], "produtividade",
            _parse_data(row.get("Data Atendimento")),
            "",
            str(row.get("Nome Paciente", "") or "").strip().upper(),
            str(row.get("Atendimento", "") or ""),
            str(row.get("Convênio", "") or "").strip(),
            "",
            "PRODUTIVIDADE MR",
            1,
            float(row["repasse/2"]),
        ))
        inseridos += 1
    return inseridos


def importar_glosas(conn, pasta: str, crm_map: dict, competencia_filtro: str = None):
    """Importa aba GlosaMédico de db_glosa.xlsx na tabela glosas."""
    path = os.path.join(pasta, "db_glosa.xlsx")
    if not os.path.exists(path):
        return 0
    df = pd.read_excel(path, sheet_name="GlosaMédico")

    df["_comp"] = pd.to_datetime(df["Comp. Visual"], errors="coerce").dt.strftime("%Y-%m")
    df = df.dropna(subset=["_comp"])

    if competencia_filtro:
        df = df[df["_comp"] == competencia_filtro]

    df["_nome"] = df["Médico"].apply(normalizar)
    df["Desconto"]    = parse_valor(df["Desconto"])
    df["Base Aceite"] = parse_valor(df["Base Aceite"])

    if competencia_filtro:
        conn.execute("DELETE FROM glosas WHERE competencia = ?", (competencia_filtro,))
    else:
        conn.execute("DELETE FROM glosas")

    inseridos = 0
    for _, row in df.iterrows():
        crm = crm_map.get(row["_nome"])
        if not crm:
            continue
        conn.execute("""
            INSERT INTO glosas
                (crm, competencia, atendimento, paciente, convenio,
                 grupo, procedimento, motivo, vlr_base, vlr_desconto)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            crm,
            row["_comp"],
            str(row.get("Atendimento", "") or ""),
            str(row.get("Nome do Paciente", "") or "").strip().upper(),
            str(row.get("Convênio", "") or "").strip(),
            str(row.get("Grupo Fat.", "") or "").strip(),
            str(row.get("Procedimento", "") or "").strip(),
            str(row.get("Motivo da Glosa", "") or "").strip(),
            float(row["Base Aceite"]),
            float(row["Desconto"]),
        ))
        inseridos += 1
    return inseridos


if __name__ == "__main__":
    competencia_filtro = sys.argv[1] if len(sys.argv) > 1 else None

    init_db()
    conn = get_conn()

    medicos = conn.execute("SELECT crm, nome FROM medicos").fetchall()
    crm_map = {normalizar(m["nome"]): m["crm"] for m in medicos}

    if competencia_filtro:
        print(f"Importando atendimentos para competência {competencia_filtro}...")
        conn.execute("DELETE FROM procedimentos WHERE competencia = ?", (competencia_filtro,))
    else:
        print("Importando TODOS os atendimentos...")
        conn.execute("DELETE FROM procedimentos")

    conn.commit()

    print("  → cirurgias")
    cir = importar_cirurgias(conn, PASTA_EXCEL, crm_map, competencia_filtro)
    print(f"     {cir} atendimentos")

    print("  → consultas")
    cons = importar_consultas(conn, PASTA_EXCEL, crm_map, competencia_filtro)
    print(f"     {cons} atendimentos")

    print("  → produtividade")
    prod = importar_produtividade(conn, PASTA_EXCEL, crm_map, competencia_filtro)
    print(f"     {prod} atendimentos")

    print("  → glosas")
    gls = importar_glosas(conn, PASTA_EXCEL, crm_map, competencia_filtro)
    print(f"     {gls} glosas")

    conn.commit()
    conn.close()
    print(f"\n✅ Total: {cir + cons + prod} atendimentos + {gls} glosas importados.")
