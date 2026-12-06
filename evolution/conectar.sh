#!/bin/bash
curl -s -X GET "${EVOLUTION_URL:-http://localhost:8080}/instance/connect/${EVOLUTION_INSTANCE:-medicos-repasse}" \
  -H "apikey: ${EVOLUTION_APIKEY}" \
  | python3 -c "
import sys, json
data = json.load(sys.stdin)
print(json.dumps({k: v for k, v in data.items() if k != 'base64'}, indent=2))
if 'base64' in data:
    b64 = data['base64'].replace('data:image/png;base64,', '')
    import base64
    with open('/tmp/qrcode.png', 'wb') as f:
        f.write(base64.b64decode(b64))
    print()
    print('QR Code salvo em /tmp/qrcode.png')
"
