"""
Popula o banco com médicos e repasses fictícios para testes.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from schema import init_db, get_conn
from constants import FATOR_SPLIT_MR, ALIQUOTA_IMPOSTO

MEDICOS = [
    {
        "crm": "12345",
        "nome": "BRUNO TESTE",
        "telefone": "5521999990001",
        "link_powerbi": "https://app.powerbi.com/reports/xxxxxxxx-1",
        "rateio_fixo": 1200.00,
        "ativo": 1,
    },
    {
        "crm": "67890",
        "nome": "DIEGO EXEMPLO",
        "telefone": "5521999990002",
        "link_powerbi": "https://app.powerbi.com/reports/xxxxxxxx-2",
        "rateio_fixo": 1500.00,
        "ativo": 1,
    },
    {
        "crm": "11111",
        "nome": "ELISA TESTE",
        "telefone": "5521999990003",
        "link_powerbi": "https://app.powerbi.com/reports/xxxxxxxx-3",
        "rateio_fixo": 900.00,
        "ativo": 1,
    },
]

# Repasses fictícios: dois meses para testar variação
REPASSES = [
    # competencia = faturamento hospitalar | mes_referencia = mês do repasse ao médico
    {"crm": "12345", "competencia": "2025-11", "mes_referencia": "2025-02", "vlr_produtividade": 4800.00, "vlr_cirurgia": 7200.00, "vlr_consulta": 1100.00},
    {"crm": "67890", "competencia": "2025-11", "mes_referencia": "2025-02", "vlr_produtividade": 3200.00, "vlr_cirurgia": 5400.00, "vlr_consulta": 800.00},
    {"crm": "11111", "competencia": "2025-11", "mes_referencia": "2025-02", "vlr_produtividade": 6000.00, "vlr_cirurgia": 9100.00, "vlr_consulta": 600.00},
    {"crm": "12345", "competencia": "2026-01", "mes_referencia": "2025-03", "vlr_produtividade": 5200.00, "vlr_cirurgia": 8100.00, "vlr_consulta": 1300.00, "vlr_glosa": 0.00},
    {"crm": "67890", "competencia": "2026-01", "mes_referencia": "2025-03", "vlr_produtividade": 2800.00, "vlr_cirurgia": 4100.00, "vlr_consulta": 950.00,  "vlr_glosa": 450.00},
    {"crm": "11111", "competencia": "2026-01", "mes_referencia": "2025-03", "vlr_produtividade": 7800.00, "vlr_cirurgia": 12000.00, "vlr_consulta": 700.00, "vlr_glosa": 0.00},
]


def calcular_repasse(vlr_produtividade: float, vlr_cirurgia: float,
                     vlr_consulta: float, rateio: float, glosa: float = 0.0) -> dict:
    bruto   = (vlr_produtividade / FATOR_SPLIT_MR) + vlr_cirurgia + vlr_consulta
    imposto = round(bruto * ALIQUOTA_IMPOSTO, 2)
    liquido = round(bruto - imposto - rateio - glosa, 2)
    return {
        "vlr_bruto":   round(bruto, 2),
        "vlr_imposto": imposto,
        "vlr_rateio":  rateio,
        "vlr_glosa":   round(glosa, 2),
        "vlr_liquido": liquido,
    }


def seed():
    init_db()
    conn = get_conn()

    # Médicos
    for m in MEDICOS:
        conn.execute("""
            INSERT INTO medicos (crm, nome, telefone, link_powerbi, rateio_fixo, ativo)
            VALUES (:crm, :nome, :telefone, :link_powerbi, :rateio_fixo, :ativo)
            ON CONFLICT(crm) DO UPDATE SET
                nome         = excluded.nome,
                telefone     = excluded.telefone,
                link_powerbi = excluded.link_powerbi,
                rateio_fixo  = excluded.rateio_fixo,
                ativo        = excluded.ativo
        """, m)

    # Repasses (primeiro passo: insere sem variação)
    for r in REPASSES:
        med  = conn.execute("SELECT rateio_fixo FROM medicos WHERE crm = ?", (r["crm"],)).fetchone()
        calc = calcular_repasse(r["vlr_produtividade"], r["vlr_cirurgia"],
                                r["vlr_consulta"], med["rateio_fixo"], r.get("vlr_glosa", 0.0))
        conn.execute("""
            INSERT INTO repasses
                (crm, competencia, mes_referencia, vlr_produtividade, vlr_cirurgia, vlr_consulta,
                 vlr_bruto, vlr_imposto, vlr_rateio, vlr_glosa, vlr_liquido)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(crm, competencia) DO UPDATE SET
                mes_referencia    = excluded.mes_referencia,
                vlr_produtividade = excluded.vlr_produtividade,
                vlr_cirurgia      = excluded.vlr_cirurgia,
                vlr_consulta      = excluded.vlr_consulta,
                vlr_bruto         = excluded.vlr_bruto,
                vlr_imposto       = excluded.vlr_imposto,
                vlr_rateio        = excluded.vlr_rateio,
                vlr_glosa         = excluded.vlr_glosa,
                vlr_liquido       = excluded.vlr_liquido
        """, (r["crm"], r["competencia"], r["mes_referencia"], r["vlr_produtividade"],
              r["vlr_cirurgia"], r["vlr_consulta"], calc["vlr_bruto"], calc["vlr_imposto"],
              calc["vlr_rateio"], calc["vlr_glosa"], calc["vlr_liquido"]))

    # Segundo passo: calcula variação para cada repasse
    todos = conn.execute("SELECT crm, competencia, vlr_liquido FROM repasses ORDER BY crm, competencia").fetchall()
    for row in todos:
        ano, mes = map(int, row["competencia"].split("-"))
        mes_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
        anterior = conn.execute(
            "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
            (row["crm"], mes_ant)
        ).fetchone()
        if anterior and anterior["vlr_liquido"] != 0:
            variacao = round((row["vlr_liquido"] - anterior["vlr_liquido"]) / abs(anterior["vlr_liquido"]) * 100, 1)
            conn.execute(
                "UPDATE repasses SET variacao_pct = ? WHERE crm = ? AND competencia = ?",
                (variacao, row["crm"], row["competencia"])
            )

    conn.commit()
    conn.close()
    print("Seed concluído! Médicos e repasses inseridos.")


if __name__ == "__main__":
    seed()
