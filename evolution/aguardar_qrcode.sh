#!/bin/bash

echo "Aguardando QR Code (ate 60 segundos)..."

for i in $(seq 1 20); do
  echo -n "Tentativa $i/20... "

  RESPONSE=$(curl -s "${EVOLUTION_URL:-http://localhost:8080}/instance/connect/${EVOLUTION_INSTANCE:-medicos-repasse}" \
    -H "apikey: ${EVOLUTION_APIKEY}")

  HAS_BASE64=$(echo "$RESPONSE" | python3 -c "import sys,json; d=json.load(sys.stdin); print('yes' if 'base64' in d and d['base64'] else 'no')" 2>/dev/null)

  if [ "$HAS_BASE64" = "yes" ]; then
    echo "QR Code encontrado!"
    echo "$RESPONSE" | python3 -c "
import sys, json, base64
data = json.load(sys.stdin)
b64 = data['base64'].replace('data:image/png;base64,', '')
with open('/tmp/qrcode.png', 'wb') as f:
    f.write(base64.b64decode(b64))
print('Imagem salva em /tmp/qrcode.png')
"
    open /tmp/qrcode.png
    exit 0
  else
    echo "ainda não pronto, aguardando 3s..."
    sleep 3
  fi
done

echo ""
echo "QR Code nao gerado. Verificando status da instancia..."
curl -s "${EVOLUTION_URL:-http://localhost:8080}/instance/fetchInstances" \
  -H "apikey: ${EVOLUTION_APIKEY}" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); [print('Status:', i.get('connectionStatus'), '| ownerJid:', i.get('ownerJid')) for i in d if i['name']=='medicos-repasse']"
