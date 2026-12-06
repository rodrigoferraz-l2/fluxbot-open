"""
Importa TODOS os meses disponíveis nos Excel de uma vez, sem interação.

Detecta as competências a partir do arquivo db geral produtividade.xlsx.
mes_referencia é definido como: competencia + OFFSET_MESES (padrão = 3, regra da clínica:
pagamento cai até o dia 10, 3 meses após a competência).

Uso:
    python3 importar_tudo.py             # mes_referencia = competencia + 3
    python3 importar_tudo.py --offset 0  # mes_referencia = mesma competencia (não usar na clínica)
"""
from __future__ import annotations

import os
import sys
import argparse
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn, init_db
from import_repasses import (
    PASTA_EXCEL,
    normalizar, parse_valor,
    ler_produtividade, ler_cirurgia, ler_consulta,
    ler_rateio, ler_glosa,
    calcular, calcular_variacao,
)


def avancar_mes(ano: int, mes: int, offset: int) -> tuple[int, int]:
    """Avança <offset> meses a partir de (ano, mes)."""
    mes_total = mes - 1 + offset
    return ano + mes_total // 12, mes_total % 12 + 1


def detectar_competencias(pasta: str) -> list[tuple[int, int]]:
    """Lê os três arquivos principais e retorna lista ordenada de (ano, mes) do union."""
    fontes = [
        ("db geral produtividade.xlsx", "competencia"),
        ("db geral cirurgia.xlsx",      "competencia"),
        ("db geral consulta.xlsx",      None),   # coluna detectada dinamicamente
    ]
    pares: set[tuple[int, int]] = set()

    for arquivo, col_comp in fontes:
        path = os.path.join(pasta, arquivo)
        if not os.path.exists(path):
            print(f"  ⚠️  {arquivo} não encontrado — ignorado na detecção")
            continue
        df = pd.read_excel(path)

        if col_comp is None:
            col_comp = next((c for c in df.columns if "compet" in c.lower()), None)
        if col_comp not in df.columns:
            print(f"  ⚠️  Coluna de competência não encontrada em {arquivo} — ignorado")
            continue

        df["_comp"] = pd.to_datetime(df[col_comp], errors="coerce")
        df = df.dropna(subset=["_comp"])
        for _, row in df[["_comp"]].drop_duplicates().iterrows():
            pares.add((int(row["_comp"].year), int(row["_comp"].month)))

    return sorted(pares)


def filtrar_competencia(competencias: list, alvo: str | None) -> list:
    """Isola uma única competência da lista detectada.

    `alvo` é 'YYYY-MM' ou None. Se None, devolve a lista inteira. Se informado,
    devolve só a competência correspondente (lista vazia se não foi detectada).
    Levanta ValueError se o formato for inválido — protege o import preliminar de
    contaminar meses já finais quando o XLSX é cumulativo.
    """
    if alvo is None:
        return competencias
    partes = alvo.strip().split("-")
    if len(partes) != 2 or len(partes[0]) != 4 or not partes[0].isdigit() or not partes[1].isdigit():
        raise ValueError(f"competência inválida: {alvo!r} (esperado YYYY-MM)")
    alvo_par = (int(partes[0]), int(partes[1]))
    return [c for c in competencias if c == alvo_par]


def importar_competencia(conn, pasta: str, comp_ano: int, comp_mes: int,
                         ref_ano: int, ref_mes: int,
                         nome_para_crm: dict,
                         tabela: str = "repasses") -> tuple[int, list[str]]:
    """Importa uma competência. Retorna (inseridos, sem_cadastro).

    `tabela` = 'repasses' (final, padrão) ou 'repasses_preliminar' (sem rateio,
    invisível ao bot). Só aceita esses dois valores — interpolado no SQL.
    """
    if tabela not in ("repasses", "repasses_preliminar"):
        raise ValueError(f"tabela inválida: {tabela!r}")
    competencia    = f"{comp_ano}-{comp_mes:02d}"
    mes_referencia = f"{ref_ano}-{ref_mes:02d}"

    prod, prod_count   = ler_produtividade(pasta, comp_ano, comp_mes)
    cir, cir_count     = ler_cirurgia(pasta, comp_ano, comp_mes)
    cons, cons_count   = ler_consulta(pasta, comp_ano, comp_mes)

    try:
        rateio = ler_rateio(pasta, comp_ano, comp_mes)
    except FileNotFoundError:
        print(f"  ⚠️  [{competencia}] Arquivo de rateio não encontrado — assumindo 0")
        rateio = 0.0
    except Exception as e:
        print(f"  ❌ [{competencia}] Falha ao ler rateio: {e}")
        raise  # rateio é crítico — não continuar com valor incorreto

    try:
        glosa_map = ler_glosa(pasta, comp_ano, comp_mes)
    except FileNotFoundError:
        print(f"  ⚠️  [{competencia}] Arquivo de glosa não encontrado — sem glosa")
        glosa_map = {}
    except Exception as e:
        print(f"  ⚠️  [{competencia}] Falha ao ler glosa: {e} — assumindo sem glosa")
        glosa_map = {}

    todos_nomes  = set(prod) | set(cir) | set(cons)
    sem_cadastro = []
    inseridos    = 0

    candidatos = []
    for nome in sorted(todos_nomes):
        crm = nome_para_crm.get(nome)
        if not crm:
            sem_cadastro.append(nome)
            continue

        vlr_prod = prod.get(nome, 0.0)
        vlr_cir  = cir.get(nome, 0.0)
        vlr_cons = cons.get(nome, 0.0)
        glosa    = glosa_map.get(nome, 0.0)
        num_proc = cir_count.get(nome, 0) + cons_count.get(nome, 0) + prod_count.get(nome, 0)
        calc     = calcular(vlr_prod, vlr_cir, vlr_cons, rateio, glosa)
        variacao = calcular_variacao(conn, crm, competencia, calc["vlr_liquido"])

        candidatos.append((crm, competencia, mes_referencia, vlr_prod, vlr_cir, vlr_cons,
                           calc["vlr_bruto"], calc["vlr_imposto"], calc["vlr_rateio"],
                           calc["vlr_glosa"], calc["vlr_liquido"], num_proc, variacao))

    from revisao_repasses import validar_comunicados
    if tabela == "repasses":
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        try:
            validar_comunicados(conn, competencia, candidatos, pasta)
        except Exception:
            conn.rollback()
            raise

    for candidato in candidatos:
        conn.execute(f"""
            INSERT INTO {tabela}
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
    return inseridos, sem_cadastro


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--offset", type=int, default=3,
        help="Meses a somar na competência para gerar mes_referencia "
             "(padrão: 3 — regra da clínica: pagamento cai 3 meses após a competência). "
             "O default 0 antigo gravou mes_referencia errado na competência "
             "2026-05 e quebrou o fallback de mês de pagamento do bot."
    )
    parser.add_argument(
        "--pasta", type=str, default=PASTA_EXCEL,
        help="Caminho da pasta com os Excel (padrão: iCloud configurado)"
    )
    parser.add_argument(
        "--status", choices=("final", "preliminar"), default="final",
        help="'preliminar' grava em repasses_preliminar (invisível ao bot, sem "
             "rateio); 'final' (padrão) grava em repasses e libera pro médico."
    )
    parser.add_argument(
        "--competencia", type=str, default=None,
        help="Importa SÓ esta competência (YYYY-MM). Essencial no modo preliminar "
             "com XLSX cumulativo — sem isso, meses já finais entrariam no staging."
    )
    args = parser.parse_args()

    tabela = "repasses_preliminar" if args.status == "preliminar" else "repasses"

    pasta = args.pasta
    if not os.path.isdir(pasta):
        print(f"Pasta não encontrada: {pasta}")
        sys.exit(1)

    print("Detectando competências disponíveis...")
    competencias = detectar_competencias(pasta)
    if not competencias:
        print("Nenhuma competência encontrada em db geral produtividade.xlsx.")
        sys.exit(1)

    if args.competencia:
        competencias = filtrar_competencia(competencias, args.competencia)
        if not competencias:
            print(f"Competência {args.competencia} não encontrada nos XLSX. Abortando.")
            sys.exit(1)
        print(f"  Filtrado para {args.competencia} apenas.")

    print(f"  {len(competencias)} competência(s) encontrada(s):")
    for ano, mes in competencias:
        ref_ano, ref_mes = avancar_mes(ano, mes, args.offset)
        print(f"    {ano}-{mes:02d}  →  mes_referencia: {ref_ano}-{ref_mes:02d}")

    print()
    if tabela == "repasses_preliminar":
        print("⚠️  MODO PRELIMINAR — grava em repasses_preliminar (invisível ao "
              "bot; visível ao gestor no FluxBoard). Reimporte sem --status pra finalizar.\n")
    confirma = input(f"Importar todas as {len(competencias)} competências? (s/n): ").strip().lower()
    if confirma != "s":
        print("Cancelado.")
        sys.exit(0)

    init_db()
    conn = get_conn()

    medicos_db   = conn.execute("SELECT crm, nome FROM medicos").fetchall()
    nome_para_crm = {normalizar(m["nome"]): m["crm"] for m in medicos_db}

    total_inseridos  = 0
    todos_sem_cadastro: set[str] = set()

    for comp_ano, comp_mes in competencias:
        ref_ano, ref_mes = avancar_mes(comp_ano, comp_mes, args.offset)
        competencia = f"{comp_ano}-{comp_mes:02d}"
        print(f"\n── {competencia} ──────────────────────────")

        inseridos, sem_cad = importar_competencia(
            conn, pasta, comp_ano, comp_mes, ref_ano, ref_mes, nome_para_crm, tabela
        )
        print(f"   ✅ {inseridos} repasse(s) salvos")
        total_inseridos += inseridos
        todos_sem_cadastro.update(sem_cad)

    todos = []
    if tabela == "repasses":
        # Recalcula variação para garantir sequência correta (só faz sentido na
        # tabela final; preliminar já grava a variação vs o último mês final).
        print("\nRecalculando variação para todos os registros...")
        todos = conn.execute(
            "SELECT crm, competencia, vlr_liquido FROM repasses ORDER BY crm, competencia"
        ).fetchall()
        for row in todos:
            ano, mes = map(int, row["competencia"].split("-"))
            comp_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
            ant = conn.execute(
                "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
                (row["crm"], comp_ant)
            ).fetchone()
            if ant and ant["vlr_liquido"] != 0:
                var = round((row["vlr_liquido"] - ant["vlr_liquido"]) / abs(ant["vlr_liquido"]) * 100, 1)
            else:
                var = None
            conn.execute(
                "UPDATE repasses SET variacao_pct = ? WHERE crm = ? AND competencia = ?",
                (var, row["crm"], row["competencia"])
            )

        # Finalização: a competência agora está em `repasses` com rateio — remove
        # a versão preliminar do staging pra o sync não re-empurrá-la como preliminar.
        for comp_ano, comp_mes in competencias:
            conn.execute(
                "DELETE FROM repasses_preliminar WHERE competencia = ?",
                (f"{comp_ano}-{comp_mes:02d}",),
            )
    conn.commit()
    conn.close()

    print(f"\n{'═'*50}")
    print(f"Total importado: {total_inseridos} repasse(s)")
    print(f"Variação recalculada para {len(todos)} registro(s)")

    if todos_sem_cadastro:
        print(f"\n⚠️  {len(todos_sem_cadastro)} médico(s) nos Excel sem cadastro:")
        for nome in sorted(todos_sem_cadastro):
            print(f"   • {nome}")
        print("   → Adicione via importar_medicos.py e rode novamente.")
