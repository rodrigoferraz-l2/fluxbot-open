#!/bin/bash
curl -s ${EVOLUTION_URL:-http://localhost:8080}/instance/connect/${EVOLUTION_INSTANCE:-medicos-repasse} \
  -H "apikey: ${EVOLUTION_APIKEY}" \
  | python3 -m json.tool
