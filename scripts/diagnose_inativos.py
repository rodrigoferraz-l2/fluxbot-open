"""
Diagnóstico read-only: por que médicos não respondem ao bot.

Saída agregada (contagens), sem PII. Roda direto na VM:
    ./venv/bin/python scripts/diagnose_inativos.py

Buckets por médico ativo:
- nunca_recebeu_out:        bot nunca mandou nada
- recebeu_nunca_respondeu:  recebeu OUT, jamais respondeu IN
- respondeu_mas_parou:      respondeu IN antes, mas não depois do último OUT
- ativo_pos_ultimo_envio:   respondeu IN depois (ou no mesmo instante) do último OUT
"""
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "db"))

from db.schema import DB_PATH  # noqa: E402


def main() -> None:
    if not os.path.exists(DB_PATH):
        print(f"DB não encontrado em {DB_PATH}")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    total_ativos = conn.execute(
        "SELECT COUNT(*) AS n FROM medicos WHERE ativo = 1"
    ).fetchone()["n"]
    sem_telefone = conn.execute(
        "SELECT COUNT(*) AS n FROM medicos WHERE ativo = 1 AND (telefone IS NULL OR telefone = '')"
    ).fetchone()["n"]
    com_telefone = total_ativos - sem_telefone

    # Match por sufixo de 8 dígitos (mensagens_log guarda JID, medicos guarda
    # telefone cru — formatos divergem).
    rows = conn.execute("""
        SELECT
            m.crm,
            MAX(CASE WHEN ml.direcao = 'out' THEN ml.criado_em END) AS last_out,
            MAX(CASE WHEN ml.direcao = 'in'  THEN ml.criado_em END) AS last_in,
            SUM(CASE WHEN ml.direcao = 'out' THEN 1 ELSE 0 END)     AS n_out,
            SUM(CASE WHEN ml.direcao = 'in'  THEN 1 ELSE 0 END)     AS n_in
        FROM medicos m
        LEFT JOIN mensagens_log ml
          ON substr(ml.telefone, -8) = substr(m.telefone, -8)
         AND length(m.telefone) >= 8
        WHERE m.ativo = 1 AND m.telefone IS NOT NULL AND m.telefone <> ''
        GROUP BY m.crm
    """).fetchall()

    buckets = {
        "nunca_recebeu_out": 0,
        "recebeu_nunca_respondeu": 0,
        "respondeu_mas_parou": 0,
        "ativo_pos_ultimo_envio": 0,
    }
    total_out = 0
    total_in = 0

    for r in rows:
        total_out += r["n_out"] or 0
        total_in += r["n_in"] or 0
        last_out = r["last_out"]
        last_in = r["last_in"]
        if not last_out:
            buckets["nunca_recebeu_out"] += 1
        elif not last_in:
            buckets["recebeu_nunca_respondeu"] += 1
        elif last_in < last_out:
            buckets["respondeu_mas_parou"] += 1
        else:
            buckets["ativo_pos_ultimo_envio"] += 1

    # Pico de disparo proativo: dia com mais OUTs (proxy do disparo mensal).
    pico = conn.execute("""
        SELECT substr(criado_em, 1, 10) AS dia, COUNT(*) AS n
        FROM mensagens_log
        WHERE direcao = 'out'
        GROUP BY dia
        ORDER BY n DESC
        LIMIT 3
    """).fetchall()

    # Janela 60d: quantos médicos receberam algo, quantos responderam.
    janela = conn.execute("""
        SELECT
            COUNT(DISTINCT CASE WHEN ml.direcao = 'out' THEN m.crm END) AS receberam,
            COUNT(DISTINCT CASE WHEN ml.direcao = 'in'  THEN m.crm END) AS responderam
        FROM medicos m
        LEFT JOIN mensagens_log ml
          ON substr(ml.telefone, -8) = substr(m.telefone, -8)
         AND ml.criado_em >= datetime('now', '-60 days')
        WHERE m.ativo = 1 AND m.telefone IS NOT NULL AND m.telefone <> ''
    """).fetchone()

    conn.close()

    print("=== Diagnóstico inativos (agregado, sem PII) ===")
    print(f"Médicos ativos:               {total_ativos}")
    print(f"  com telefone cadastrado:    {com_telefone}")
    print(f"  SEM telefone (bot mudo):    {sem_telefone}")
    print(f"Total OUT (histórico):  {total_out}")
    print(f"Total IN  (histórico):  {total_in}")
    print()
    print("Buckets (base = médicos ativos COM telefone):")
    base = com_telefone or 1
    for k, v in buckets.items():
        pct = (v / base * 100)
        print(f"  {k:28s} {v:3d}  ({pct:5.1f}%)")
    print()
    print("Janela últimos 60 dias:")
    print(f"  receberam OUT:  {janela['receberam']}")
    print(f"  responderam IN: {janela['responderam']}")
    print()
    print("Dias com mais OUT (proxy disparo proativo):")
    for r in pico:
        print(f"  {r['dia']}: {r['n']} OUT")


if __name__ == "__main__":
    main()
