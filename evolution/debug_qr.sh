#!/bin/bash

echo "=== Criando instancia ==="
curl -s -X POST ${EVOLUTION_URL:-http://localhost:8080}/instance/create \
  -H "Content-Type: application/json" \
  -H "apikey: ${EVOLUTION_APIKEY}" \
  -d '{"instanceName":"${EVOLUTION_INSTANCE:-medicos-repasse}","qrcode":true,"integration":"WHATSAPP-BAILEYS"}'

echo ""
echo "=== Aguardando 10s ==="
sleep 10

echo ""
echo "=== Resposta bruta do connect ==="
curl -v "${EVOLUTION_URL:-http://localhost:8080}/instance/connect/${EVOLUTION_INSTANCE:-medicos-repasse}" \
  -H "apikey: ${EVOLUTION_APIKEY}" 2>&1 | grep -v "^[*<>]" | head -30

echo ""
echo "=== Tentando endpoint qrcode ==="
curl -s "${EVOLUTION_URL:-http://localhost:8080}/instance/qrcode/${EVOLUTION_INSTANCE:-medicos-repasse}?image=true" \
  -H "apikey: ${EVOLUTION_APIKEY}" | python3 -c "
import sys, json
try:
    data = json.load(sys.stdin)
    print('Campos:', list(data.keys()))
    if 'base64' in data:
        print('BASE64 ENCONTRADO!')
    else:
        print(json.dumps(data, indent=2)[:300])
except Exception as e:
    print('Erro parse:', e)
    print(sys.stdin.read()[:300])
" 2>/dev/null || echo "endpoint nao existe"
