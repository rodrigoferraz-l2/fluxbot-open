#!/bin/bash

echo "1. Deletando instancia antiga..."
curl -s -X DELETE "${EVOLUTION_URL:-http://localhost:8080}/instance/delete/${EVOLUTION_INSTANCE:-medicos-repasse}" \
  -H "apikey: ${EVOLUTION_APIKEY}"

echo ""
sleep 2

echo "2. Criando nova instancia..."
curl -s -X POST ${EVOLUTION_URL:-http://localhost:8080}/instance/create \
  -H "Content-Type: application/json" \
  -H "apikey: ${EVOLUTION_APIKEY}" \
  -d '{"instanceName":"${EVOLUTION_INSTANCE:-medicos-repasse}","qrcode":true,"integration":"WHATSAPP-BAILEYS"}'

echo ""
sleep 3

echo "3. Conectando e obtendo QR Code..."
curl -s -X GET "${EVOLUTION_URL:-http://localhost:8080}/instance/connect/${EVOLUTION_INSTANCE:-medicos-repasse}" \
  -H "apikey: ${EVOLUTION_APIKEY}" \
  | python3 -c "
import sys, json
data = json.load(sys.stdin)
print('Campos retornados:', list(data.keys()))
if 'base64' in data:
    b64 = data['base64'].replace('data:image/png;base64,', '')
    import base64
    with open('/tmp/qrcode.png', 'wb') as f:
        f.write(base64.b64decode(b64))
    print('QR Code salvo! Abrindo...')
else:
    print(json.dumps(data, indent=2))
"
