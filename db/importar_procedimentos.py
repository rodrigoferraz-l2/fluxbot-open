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
from procedimento_reference import ensure_columns, normalize_insert
from import_repasses import normalizar, parse_valor, PASTA_EXCEL
from codigos import normalizar_cod_proc


def _txt(val) -> str:
    """String segura pra célula do Excel: NaN/None → "" (str(NaN) virava a
    string literal "nan" e aparecia como convênio no ranking — conversa 2026-08-09)."""
    if val is None or pd.isna(val):
        return ""
    return str(val).strip()


def _parse_data(val) -> str:
    """Converte para YYYY-MM-DD ou retorna string vazia.

    As datas do RHP são DD/MM/YYYY (com "/"). Sem dayfirst, o pandas assume
    MM/DD e inverte dia<->mês em toda data com dia<=12 (ex.: 08/04 vira 04/08).
    Só aplica dayfirst em string com "/" (formato BR); ISO (YYYY-MM-DD) e
    Timestamps reais seguem o parse padrão pra não inverter ao contrário.
    """
    try:
        _df = isinstance(val, str) and "/" in val
        ts = pd.to_datetime(val, errors="coerce", dayfirst=_df)
        if pd.isna(ts):
            return ""
        return ts.strftime("%Y-%m-%d")
    except Exception:
        return ""


def importar_cirurgias(conn, pasta: str, crm_map: dict, competencia_filtro: str = None):
    ensure_columns(conn)
    path = os.path.join(pasta, "db geral cirurgia.xlsx")
    df = pd.read_excel(path, dtype={"cód. Proc.": object})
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
        inserted = conn.execute("""
            INSERT INTO procedimentos
                (crm, competencia, tipo, data_realizacao, cod_paciente, paciente,
                 atendimento, convenio, cod_proc, procedimento, qtd, vlr_repasse)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            crm, row["_comp"], "cirurgia",
            _parse_data(row.get("Realiz.")),
            _txt(row.get("Cód. Paciente")),
            _txt(row.get("Paciente")).upper(),
            _txt(row.get("Atend.")),
            _txt(row.get("Convênio")),
            normalizar_cod_proc(row.get("cód. Proc.")) or _txt(row.get("cód. Proc.")),
            _txt(row.get("Procedimento")),
            int(float(row["Qtd"]) if pd.notna(row.get("Qtd")) else 1),
            float(row["Vlr. Repasse"]),
        ))
        normalize_insert(conn, inserted.lastrowid)
        inseridos += 1
    return inseridos


def importar_consultas(conn, pasta: str, crm_map: dict, competencia_filtro: str = None):
    ensure_columns(conn)
    path = os.path.join(pasta, "db geral consulta.xlsx")
    df = pd.read_excel(path, dtype={"cód. Proc.": object})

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
        inserted = conn.execute("""
            INSERT INTO procedimentos
                (crm, competencia, tipo, data_realizacao, cod_paciente, paciente,
                 atendimento, convenio, cod_proc, procedimento, qtd, vlr_repasse)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            crm, row["_comp"], "consulta",
            _parse_data(row.get("Realiz.")),
            _txt(row.get("Cód. Paciente")),
            _txt(row.get("Paciente")).upper(),
            _txt(row.get("Atend.")),
            _txt(row.get("Convênio")),
            normalizar_cod_proc(row.get("cód. Proc.")) or _txt(row.get("cód. Proc.")),
            _txt(row.get("Procedimento")),
            int(float(row["Qtd"]) if pd.notna(row.get("Qtd")) else 1),
            float(row[col_vlr]),
        ))
        normalize_insert(conn, inserted.lastrowid)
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
            _txt(row.get("Nome Paciente")).upper(),
            _txt(row.get("Atendimento")),
            _txt(row.get("Convênio")),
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
            _txt(row.get("Atendimento")),
            _txt(row.get("Nome do Paciente")).upper(),
            _txt(row.get("Convênio")),
            _txt(row.get("Grupo Fat.")),
            _txt(row.get("Procedimento")),
            _txt(row.get("Motivo da Glosa")),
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
