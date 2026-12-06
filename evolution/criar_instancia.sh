#!/bin/bash
curl -s -X POST ${EVOLUTION_URL:-http://localhost:8080}/instance/create \
  -H "Content-Type: application/json" \
  -H "apikey: ${EVOLUTION_APIKEY}" \
  -d '{"instanceName":"${EVOLUTION_INSTANCE:-medicos-repasse}","qrcode":true,"integration":"WHATSAPP-BAILEYS"}' \
  | python3 -m json.tool
