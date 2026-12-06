"""
Importa dados dos Excel para o banco medicos.db.

Uso:
    python3 import_repasses.py

O script pede a pasta com os arquivos e as datas de competência e referência.

Arquivos esperados na pasta:
    db geral produtividade.xlsx
    db geral cirurgia.xlsx
    db geral consulta.xlsx
    Rateio0125xlsx.xlsx
    db_glosa.xlsx            (opcional)
"""
import os
import sys
import pandas as pd
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn, init_db
from constants import FATOR_SPLIT_MR, ALIQUOTA_IMPOSTO

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def normalizar(nome) -> str:
    if pd.isna(nome):
        return ""
    return str(nome).strip().upper()


def parse_valor(series: pd.Series) -> pd.Series:
    """Converte coluna de valores suportando numérico e formato BR (1.234,56)."""
    result = pd.to_numeric(series, errors="coerce")
    mask = result.isna() & series.notna()
    if mask.any():
        result[mask] = (
            series[mask]
            .astype(str)
            .str.replace(".", "", regex=False)
            .str.replace(",", ".", regex=False)
            .pipe(pd.to_numeric, errors="coerce")
        )
    return result.fillna(0)


# ---------------------------------------------------------------------------
# Leitura dos Excel
# ---------------------------------------------------------------------------

def ler_produtividade(pasta: str, comp_ano: int, comp_mes: int):
    """Retorna ({nome: valor}, {nome: contagem})"""
    path = os.path.join(pasta, "db geral produtividade.xlsx")
    df = pd.read_excel(path)

    df["competencia"] = pd.to_datetime(df["competencia"], errors="coerce")
    df = df[(df["competencia"].dt.year == comp_ano) & (df["competencia"].dt.month == comp_mes)]

    df["_nome"] = df["Nome Médico"].apply(normalizar)
    df["Valor Repasse"] = parse_valor(df["Valor Repasse"])

    return (
        df.groupby("_nome")["Valor Repasse"].sum().to_dict(),
        df.groupby("_nome")["Valor Repasse"].count().to_dict(),
    )


def ler_cirurgia(pasta: str, comp_ano: int, comp_mes: int):
    """Retorna ({nome: valor}, {nome: contagem})"""
    path = os.path.join(pasta, "db geral cirurgia.xlsx")
    df = pd.read_excel(path)

    df["competencia"] = pd.to_datetime(df["competencia"], errors="coerce")
    df = df[(df["competencia"].dt.year == comp_ano) & (df["competencia"].dt.month == comp_mes)]

    df["_nome"] = df["nome_medico_header"].apply(normalizar)
    df["Vlr. Repasse"] = parse_valor(df["Vlr. Repasse"])

    return (
        df.groupby("_nome")["Vlr. Repasse"].sum().to_dict(),
        df.groupby("_nome")["Vlr. Repasse"].count().to_dict(),
    )


def ler_consulta(pasta: str, comp_ano: int, comp_mes: int):
    """Retorna ({nome: valor}, {nome: contagem})"""
    path = os.path.join(pasta, "db geral consulta.xlsx")
    df = pd.read_excel(path)

    col_comp = next(c for c in df.columns if "compet" in c.lower())
    df["_comp"] = pd.to_datetime(df[col_comp], errors="coerce")
    df = df[(df["_comp"].dt.year == comp_ano) & (df["_comp"].dt.month == comp_mes)]

    df["_nome"] = df["nome_medico_header"].apply(normalizar)

    col_vlr = next(c for c in df.columns if "vlr" in c.lower() and "repasse" in c.lower())
    df[col_vlr] = parse_valor(df[col_vlr])

    return (
        df.groupby("_nome")[col_vlr].sum().to_dict(),
        df.groupby("_nome")[col_vlr].count().to_dict(),
    )


def ler_rateio(pasta: str, comp_ano: int, comp_mes: int) -> float:
    """
    Lê o valor de rateio da competência a partir da planilha Rateio{MMAA}.xlsx.

    A planilha contém 1 linha por competência com o valor per capita — todos os
    médicos da mesma competência são descontados pelo mesmo valor. O .sum() é
    usado por segurança caso algum mês contenha mais de uma linha por engano.
    """
    path = os.path.join(pasta, "Rateio0125xlsx.xlsx")
    df = pd.read_excel(path)

    col_comp = next(c for c in df.columns if "compet" in c.lower())
    df["_comp"] = pd.to_datetime(df[col_comp], errors="coerce")
    df = df[(df["_comp"].dt.year == comp_ano) & (df["_comp"].dt.month == comp_mes)]

    col_val = next(c for c in df.columns if "rateio" in c.lower())
    df[col_val] = parse_valor(df[col_val])

    return float(df[col_val].sum())


def ler_glosa(pasta: str, comp_ano: int, comp_mes: int) -> dict[str, float]:
    """
    Lê a glosa individual por médico da aba 'GlosaMédico' do arquivo db_glosa.xlsx.

    Retorna: {NOME_MEDICO_NORMALIZADO: desconto_acumulado_na_competencia}

    Nota de negócio (confirmado com a clínica):
      - A aba 'GlosaMédico' contém glosa individual: cada linha é um item glosado
        de um paciente atendido pelo médico. A soma de 'Desconto' por médico é
        o total aplicado no líquido.
      - A aba 'GlosaClinica' é AGREGADO GERENCIAL da clínica. NÃO é aplicada no
        cálculo individual do médico. Ignorada intencionalmente.

    A coluna 'Comp. Visual' identifica a competência de APLICAÇÃO do desconto ao
    médico — é a competência correta para filtrar. Não confundir com 'Comp. fatura',
    que é a competência do faturamento hospitalar (pode ser mês diferente).

    Se a aba 'GlosaMédico' não existir, retorna {} com aviso — a importação
    continua normalmente sem glosa (não levanta erro).
    """
    path = os.path.join(pasta, "db_glosa.xlsx")
    if not os.path.exists(path):
        return {}

    xl = pd.ExcelFile(path)
    if ABA_GLOSA not in xl.sheet_names:
        print(f"     ⚠️  Aba '{ABA_GLOSA}' não encontrada em db_glosa.xlsx")
        print(f"     Abas disponíveis: {xl.sheet_names}")
        print(f"     Glosa será IGNORADA nesta importação.")
        return {}

    df = xl.parse(ABA_GLOSA)

    # Detecta coluna de competência visual (ex: "Comp. Visual")
    col_comp = next((c for c in df.columns if "visual" in str(c).lower()), None)
    if col_comp is None:
        print("     ⚠️  Coluna de competência não encontrada na glosa — glosa ignorada.")
        return {}


    # Suporta string "01/01/2026" e datetime do pandas
    def parse_comp_visual(val):
        try:
            if pd.isna(val):
                return None, None
            if hasattr(val, "year"):  # datetime
                return val.year, val.month
            partes = str(val).strip().split("/")
            mes = int(partes[1])
            ano = int(partes[2])
            return ano, mes
        except Exception:
            return None, None

    df["_ano"], df["_mes"] = zip(*df[col_comp].map(parse_comp_visual))
    df = df[(df["_ano"] == comp_ano) & (df["_mes"] == comp_mes)]

    # Coluna do médico é "Médico"
    col_nome = next(c for c in df.columns if str(c).strip().lower() == "médico")
    df["_nome"] = df[col_nome].apply(normalizar)
    df["Desconto"] = pd.to_numeric(df["Desconto"], errors="coerce").fillna(0)

    resultado = df.groupby("_nome")["Desconto"].sum().to_dict()
    print(f"     {len(resultado)} médico(s) com glosa em {comp_mes:02d}/{comp_ano}")
    return resultado


# ---------------------------------------------------------------------------
# Cálculo
# ---------------------------------------------------------------------------



sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from db.calculo_repasse import calcular



# ---------------------------------------------------------------------------
# Variação vs mês anterior
# ---------------------------------------------------------------------------

def calcular_variacao(conn, crm: str, competencia: str, liquido_atual: float):
    ano, mes = map(int, competencia.split("-"))
    comp_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
    row = conn.execute(
        "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
        (crm, comp_ant)
    ).fetchone()
    if row and row["vlr_liquido"] != 0:
        return round((liquido_atual - row["vlr_liquido"]) / abs(row["vlr_liquido"]) * 100, 1)
    return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

ABA_GLOSA = "GlosaMédico"  # aba com glosa individual por médico; ver docstring de ler_glosa()

PASTA_EXCEL = os.environ.get(
    "PASTA_EXCEL",
    "./data"
)

if __name__ == "__main__":
    pasta = PASTA_EXCEL
    if not os.path.isdir(pasta):
        print(f"Pasta não encontrada: {pasta}")
        sys.exit(1)

    comp_input = input("Competência (YYYY-MM, ex: 2026-01): ").strip()
    ref_input  = input("Mês de referência (YYYY-MM, ex: 2025-03): ").strip()

    comp_ano, comp_mes = map(int, comp_input.split("-"))
    competencia   = comp_input
    mes_referencia = ref_input

    print("\nLendo arquivos...")

    print("  → produtividade")
    prod, prod_count = ler_produtividade(pasta, comp_ano, comp_mes)
    print(f"     {len(prod)} médicos")

    print("  → cirurgias")
    cir, cir_count = ler_cirurgia(pasta, comp_ano, comp_mes)
    print(f"     {len(cir)} médicos")

    print("  → consultas")
    cons, cons_count = ler_consulta(pasta, comp_ano, comp_mes)
    print(f"     {len(cons)} médicos")

    print("  → rateio")
    rateio = ler_rateio(pasta, comp_ano, comp_mes)
    print(f"     R$ {rateio:,.2f}")

    print("  → glosa")
    glosa_map = ler_glosa(pasta, comp_ano, comp_mes)
    print(f"     {len(glosa_map)} médico(s) com glosa")

    init_db()
    conn = get_conn()

    # Índice de médicos por nome normalizado
    medicos_db = conn.execute("SELECT crm, nome FROM medicos").fetchall()
    nome_para_crm = {normalizar(m["nome"]): m["crm"] for m in medicos_db}

    todos_nomes = set(prod) | set(cir) | set(cons)
    sem_cadastro = []
    inseridos = 0

    print(f"\nProcessando {len(todos_nomes)} médicos...")

    candidatos = []
    for nome in sorted(todos_nomes):
        crm = nome_para_crm.get(nome)
        if not crm:
            sem_cadastro.append(nome)
            continue

        vlr_prod     = prod.get(nome, 0.0)
        vlr_cir      = cir.get(nome, 0.0)
        vlr_cons     = cons.get(nome, 0.0)
        glosa        = glosa_map.get(nome, 0.0)
        num_proc     = cir_count.get(nome, 0) + cons_count.get(nome, 0) + prod_count.get(nome, 0)
        calc         = calcular(vlr_prod, vlr_cir, vlr_cons, rateio, glosa)
        variacao     = calcular_variacao(conn, crm, competencia, calc["vlr_liquido"])

        candidatos.append((crm, competencia, mes_referencia, vlr_prod, vlr_cir, vlr_cons,
                           calc["vlr_bruto"], calc["vlr_imposto"], calc["vlr_rateio"],
                           calc["vlr_glosa"], calc["vlr_liquido"], num_proc, variacao))

    from revisao_repasses import validar_comunicados
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        validar_comunicados(conn, competencia, candidatos, pasta)
    except Exception:
        conn.rollback()
        raise

    for candidato in candidatos:
        conn.execute("""
            INSERT INTO repasses
                (crm, competencia, mes_referencia, vlr_produtividade, vlr_cirurgia,
                 vlr_consulta, vlr_bruto, vlr_imposto, vlr_rateio, vlr_glosa,
                 vlr_liquido, num_procedimentos, variacao_pct)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(crm, competencia) DO UPDATE SET
                mes_referencia    = excluded.mes_referencia,
                vlr_produtividade = excluded.vlr_produtividade,
                vlr_cirurgia      = excluded.vlr_cirurgia,
                vlr_consulta      = excluded.vlr_consulta,
                vlr_bruto         = excluded.vlr_bruto,
                vlr_imposto       = excluded.vlr_imposto,
                vlr_rateio        = excluded.vlr_rateio,
                vlr_glosa         = excluded.vlr_glosa,
                vlr_liquido       = excluded.vlr_liquido,
                num_procedimentos = excluded.num_procedimentos,
                variacao_pct      = excluded.variacao_pct
        """, candidato)
        inseridos += 1

    conn.commit()
    conn.close()

    print(f"\n✅ {inseridos} repasse(s) salvos em medicos.db")

    if sem_cadastro:
        print(f"\n⚠️  {len(sem_cadastro)} médico(s) nos Excel sem cadastro na tabela medicos:")
        for nome in sem_cadastro:
            print(f"   • {nome}")
        print("   → Adicione-os via seed ou cadastro manual e re-importe.")
