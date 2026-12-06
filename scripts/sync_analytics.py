"""Prévia por padrão; --apply usa RPC transacional da migração analytics no Board."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db.supabase_sync import run_sync


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clinic', required=True)
    parser.add_argument('--sqlite', required=True)
    parser.add_argument('--competencia', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    result = run_sync(args.clinic, args.sqlite, dry_run=not args.apply,
                      analytics=True, competencia=args.competencia)
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result['erros'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
