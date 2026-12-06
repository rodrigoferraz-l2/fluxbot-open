"""Apply the approved private fingerprint manifest through the guarded SQL RPC.

Requires FluxBoard migration 0018. Defaults to validation only. Never invokes
the full sync, which replaces item IDs. Audit and rollback live in PostgreSQL.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from db.procedimento_reference import reference

BATCH='tope_tuss22_202605_20260909'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest',type=Path)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    rows=json.loads(args.manifest.read_text())
    assert sum(r['n'] for r in rows)==9484, 'Unapproved cardinality'
    assert len({r['key'] for r in rows})==len(rows), 'Duplicate fingerprint'
    for row in rows:
        assert reference()[row['code']]['nome']==row['label'], 'Reference mismatch'
    load_dotenv('/opt/fluxbot/.env',override=False)
    clinic=os.environ['CLINIC_ID']
    assert clinic=='11111111-1111-1111-1111-111111111111', 'Unexpected clinic'
    key=os.environ['SUPABASE_SERVICE_ROLE_KEY']
    response=requests.post(os.environ['SUPABASE_URL'].rstrip('/')+'/rest/v1/rpc/apply_procedure_normalization',
        headers={'apikey':key,'Authorization':'Bearer '+key},
        json={'p_clinic':clinic,'p_batch':BATCH,'p_rows':rows,'p_expected':9484,'p_apply':args.apply},timeout=90)
    if not response.ok:
        # RPC messages contain only fixed migration diagnostics, no row contents.
        error=response.json()
        raise RuntimeError(f"Migration HTTP {response.status_code}: {error.get('message','request failed')}")
    print(json.dumps(response.json()))

if __name__=='__main__':
    main()
