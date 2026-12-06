#!/bin/bash

echo "1. Deletando instancia antiga..."
curl -s -X DELETE "${EVOLUTION_URL:-http://localhost:8080}/instance/delete/${EVOLUTION_INSTANCE:-medicos-repasse}" \
  -H "apikey: ${EVOLUTION_APIKEY}"

echo ""
sleep 2

echo "2. Criando instancia com phoneNumber para pairing code..."
curl -s -X POST ${EVOLUTION_URL:-http://localhost:8080}/instance/create \
  -H "Content-Type: application/json" \
  -H "apikey: ${EVOLUTION_APIKEY}" \
  -d '{"instanceName":"${EVOLUTION_INSTANCE:-medicos-repasse}","integration":"WHATSAPP-BAILEYS","phoneNumber":"5581999990001","qrcode":false}' \
  | python3 -m json.tool

echo ""
sleep 5

echo "3. Buscando pairing code..."
for i in $(seq 1 15); do
  echo -n "Tentativa $i/15... "
  RESULT=$(curl -s "${EVOLUTION_URL:-http://localhost:8080}/instance/connect/${EVOLUTION_INSTANCE:-medicos-repasse}" \
    -H "apikey: ${EVOLUTION_APIKEY}")

  PAIRING=$(echo "$RESULT" | python3 -c "
import sys, json
d = json.load(sys.stdin)
print(d.get('pairingCode') or '')
" 2>/dev/null)

  if [ -n "$PAIRING" ] && [ "$PAIRING" != "None" ] && [ "$PAIRING" != "null" ]; then
    echo ""
    echo "==============================="
    echo "PAIRING CODE: $PAIRING"
    echo "==============================="
    echo ""
    echo "No WhatsApp: ... > Dispositivos conectados > Conectar dispositivo > Conectar com numero de telefone"
    exit 0
  else
    echo "aguardando... ($RESULT)"
    sleep 3
  fi
done

echo "Pairing code nao obtido."
