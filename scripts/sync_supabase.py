#!/usr/bin/env python3
"""
CLI pra rodar sync FluxBot SQLite → FluxBoard Supabase manualmente.

Uso:
    python scripts/sync_supabase.py                # full snapshot
    python scripts/sync_supabase.py --dry-run      # só mapeia, não escreve
    python scripts/sync_supabase.py --limit 1      # 1 repasse só (smoke)
"""
import argparse
import logging
import os
import sys

from dotenv import load_dotenv

# Garante import "from db.xxx"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from db.supabase_sync import run_sync   # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Sync FluxBot → FluxBoard")
    parser.add_argument("--dry-run", action="store_true",
                        help="Não escreve no Supabase, só mapeia e conta")
    parser.add_argument("--limit", type=int, default=None,
                        help="Limita a N repasses (smoke)")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    clinic_id = os.environ.get("CLINIC_ID")
    sqlite_path = os.environ.get(
        "DB_PATH",
        os.path.join(os.path.dirname(__file__), "..", "data",
                     "clientes", "tope", "medicos.db"),
    )

    if not clinic_id:
        print("ERRO: CLINIC_ID não setado no .env", file=sys.stderr)
        sys.exit(2)

    resumo = run_sync(
        target_clinic_id=clinic_id,
        sqlite_path=sqlite_path,
        dry_run=args.dry_run,
        limit=args.limit,
    )

    print()
    print(f"Sucessos: {resumo['sucessos']}")
    print(f"Erros:    {len(resumo['erros'])}")
    print(f"Duração:  {resumo['duracao_s']:.1f}s")
    if resumo.get("dry_run"):
        print(f"Items planejados (dry): {resumo['items_planejados']}")
    if resumo["erros"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
