"""
Gera e exibe mensagens de uma competência sem enviar nada.

Uso:
    python3 preview_mensagens.py 2026-01              # todos os médicos
    python3 preview_mensagens.py 2026-01 --crm 999001   # só um médico
    python3 preview_mensagens.py 2026-01 --tel 5581999990001  # por telefone
"""
import os
import sys
import argparse

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn
from mensagem import formatar_mensagem, _brl


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("competencia", nargs="?", help="YYYY-MM")
    parser.add_argument("--crm", help="Filtrar por CRM")
    parser.add_argument("--tel", help="Filtrar por telefone")
    args = parser.parse_args()

    competencia = args.competencia or input("Competência (YYYY-MM): ").strip()

    conn = get_conn()

    where_extra = ""
    params = [competencia]
    if args.crm:
        where_extra = "AND m.crm = ?"
        params.append(args.crm)
    elif args.tel:
        where_extra = "AND m.telefone = ?"
        params.append(args.tel)

    pendentes = conn.execute(f"""
        SELECT m.crm, m.nome, m.telefone, m.link_powerbi, m.rateio_fixo, m.ativo, m.sexo,
               r.competencia, r.mes_referencia, r.vlr_produtividade, r.vlr_cirurgia,
               r.vlr_consulta, r.vlr_bruto, r.vlr_imposto, r.vlr_rateio,
               r.vlr_glosa, r.vlr_liquido, r.variacao_pct, r.num_procedimentos,
               r.mensagem_enviada, r.id as repasse_id
        FROM repasses r
        JOIN medicos m ON m.crm = r.crm
        WHERE r.competencia = ? AND m.ativo = 1 {where_extra}
        ORDER BY m.nome
    """, params).fetchall()

    if not pendentes:
        print(f"Nenhum repasse encontrado para competência {competencia}.")
        conn.close()
        sys.exit(0)

    ja_enviados  = sum(1 for r in pendentes if r["mensagem_enviada"])
    sem_telefone = sum(1 for r in pendentes if not r["telefone"])
    bruto_zero   = sum(1 for r in pendentes if r["vlr_bruto"] == 0)
    liq_negativo = sum(1 for r in pendentes if r["vlr_bruto"] > 0 and r["vlr_liquido"] < 0)

    print(f"Competência: {competencia}")
    print(f"Total: {len(pendentes)} médico(s)  |  Já enviados: {ja_enviados}  |  Sem telefone: {sem_telefone}")
    print(f"Serão pulados (bruto=0): {bruto_zero}  |  Líquido negativo (com alerta): {liq_negativo}")
    print("=" * 60)

    for row in pendentes:
        med    = dict(row)
        rep    = dict(row)
        crm    = med["crm"]
        ano_comp = int(rep["competencia"].split("-")[0])

        melhor_row = conn.execute(
            "SELECT competencia, vlr_liquido FROM repasses WHERE crm = ? ORDER BY vlr_liquido DESC LIMIT 1",
            (crm,)
        ).fetchone()
        melhor_mes = dict(melhor_row) if melhor_row else None

        ano_ref = int(rep["mes_referencia"].split("-")[0])
        acum_row = conn.execute(
            "SELECT SUM(vlr_liquido) as total FROM repasses WHERE crm = ? AND mes_referencia LIKE ?",
            (crm, f"{ano_ref}-%")
        ).fetchone()
        acumulado = acum_row["total"] if acum_row else None

        ano, mes = map(int, rep["competencia"].split("-"))
        comp_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
        ant_row = conn.execute(
            "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
            (crm, comp_ant)
        ).fetchone()
        liquido_anterior = ant_row["vlr_liquido"] if ant_row else None

        if rep["vlr_bruto"] == 0:
            print(f"\n{'─'*44}")
            print(f"Telefone: {med['telefone'] or '(não cadastrado)'}  [SERÁ PULADO — bruto=0]")
            print(f"{'─'*44}")
            print(f"Nome: {med['nome']}")
            print(f"Competência: {rep['competencia']}")
            print(f"Bruto: {_brl(rep['vlr_bruto'])}  |  Rateio: {_brl(rep['vlr_rateio'])}  |  Líquido: {_brl(rep['vlr_liquido'])}")
            continue

        status = ""
        if rep["mensagem_enviada"]:
            status = "  [JÁ ENVIADO]"
        elif not med["telefone"]:
            status = "  [SEM TELEFONE]"

        print(f"\n{'─'*60}")
        print(f"Telefone: {med['telefone'] or '(não cadastrado)'}{status}")
        print(f"{'─'*60}")
        print(formatar_mensagem(med, rep, melhor_mes, acumulado, liquido_anterior))

    conn.close()
    print(f"\n{'='*60}")
    print(f"Total: {len(pendentes)} mensagem(ns) gerada(s)")
