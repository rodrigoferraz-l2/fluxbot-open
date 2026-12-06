#!/usr/bin/env bash
# Backup validado localmente. Restauração e cópia externa têm verificação própria.
set -uo pipefail
umask 077

DEST=${DEST:-/opt/backups}
KEEP_DAYS=${KEEP_DAYS:-14}
STAMP=$(date +%Y%m%d-%H%M%S)-$$
ENV_FILE=${ENV_FILE:-/opt/fluxbot/.env}
BACKUP_ENV=${BACKUP_ENV:-/opt/fluxbot/.env.backup}
SQLITE_DB=${SQLITE_DB:-/opt/fluxbot/db/medicos.db}
export PGSERVICEFILE=${PGSERVICEFILE:-/opt/fluxbot/.pg_service.conf}
FALHAS=()

# Não executar o arquivo de configuração como código nem registrar seus valores.
read_value() {
  local line value
  [[ -f "$1" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" == "$2="* ]] || continue
    value=${line#*=}; value=${value%$'\r'}
    if [[ "$value" == \"*\" || "$value" == \'*\' ]]; then
      value=${value:1:${#value}-2}
    fi
    printf '%s' "$value"
    return 0
  done < "$1"
}

mkdir -p "$DEST" || exit 1
if command -v flock >/dev/null 2>&1; then
  exec 9>"$DEST/.backup.lock"
  flock -n 9 || { echo "[backup] outra execucao em andamento"; exit 1; }
fi
# Arquivos parciais nunca entram na retenção nem aparecem como backups válidos.
TMP=$(mktemp -d "$DEST/.backup.XXXXXXXX") || exit 1
trap 'rm -rf -- "$TMP"' EXIT

if [[ -f "$SQLITE_DB" ]] &&
   sqlite3 "$SQLITE_DB" ".backup '$TMP/medicos.db'" 2>/dev/null &&
   [[ $(sqlite3 "$TMP/medicos.db" 'PRAGMA quick_check;' 2>/dev/null) == ok ]] &&
   gzip -f "$TMP/medicos.db" 2>/dev/null &&
   gzip -t "$TMP/medicos.db.gz" 2>/dev/null &&
   mv "$TMP/medicos.db.gz" "$DEST/medicos-$STAMP.db.gz"; then
  :
else
  FALHAS+=("backup/validacao/compressao SQLite")
fi

PG_URL=$(read_value "$BACKUP_ENV" FLUXBOARD_PG_URL)
if [[ -z "${PG_URL//[[:space:]]/}" ]]; then
  FALHAS+=("FLUXBOARD_PG_URL ausente ou vazia")
# Mantém ACLs no arquivo; roles/Auth/Storage exigem ensaio de recuperação separado.
# Em produção usar service=fluxboard_backup, com senha no PGSERVICEFILE modo 600.
# libpq não expande uma URI recebida somente pela variável PGDATABASE.
elif PGCONNECT_TIMEOUT=15 pg_dump --dbname="$PG_URL" -Fc -f "$TMP/fluxboard.dump" 2>/dev/null &&
     [[ -s "$TMP/fluxboard.dump" ]] &&
     pg_restore --list "$TMP/fluxboard.dump" > "$TMP/toc" 2>/dev/null &&
     [[ -s "$TMP/toc" ]] &&
     mv "$TMP/fluxboard.dump" "$DEST/fluxboard-$STAMP.dump"; then
  :
else
  FALHAS+=("pg_dump/validacao FluxBoard")
fi
unset PG_URL

# Cópia externa obrigatória quando habilitada na configuração da VM.
OFFSITE_REQUIRED=$(read_value "$BACKUP_ENV" OFFSITE_REQUIRED)
if [[ "$OFFSITE_REQUIRED" == 1 && ${#FALHAS[@]} -eq 0 ]]; then
  if ! "${BACKUP_PYTHON:-/opt/fluxbot/venv/bin/python}" "$(dirname "$0")/backup_offsite.py" \
      --sqlite "$DEST/medicos-$STAMP.db.gz" --postgres "$DEST/fluxboard-$STAMP.dump" \
      --stamp "$STAMP" --env-file "${OFFSITE_ENV_FILE:-/opt/fluxbot/.env}" --backup-env "$BACKUP_ENV"; then
    FALHAS+=("copia externa criptografada")
  fi
fi

# Uma execução parcial não pode expurgar nenhuma cópia anterior.
if [[ ${#FALHAS[@]} -eq 0 ]]; then
  if [[ "$KEEP_DAYS" =~ ^[0-9]+$ ]] && (( KEEP_DAYS >= 1 )); then
    find "$DEST" -maxdepth 1 -type f \( -name 'medicos-*.db.gz' -o -name 'fluxboard-*.dump' \) \
      -mtime +"$KEEP_DAYS" -delete || FALHAS+=("retencao")
  else
    FALHAS+=("KEEP_DAYS invalido")
  fi
fi

if [[ ${#FALHAS[@]} -gt 0 ]]; then
  TOKEN=$(read_value "$ENV_FILE" TELEGRAM_BOT_TOKEN)
  CHAT=$(read_value "$ENV_FILE" TELEGRAM_CHAT_ID)
  MSG="Backup diario FALHOU: ${FALHAS[*]}"
  # Erros de transporte nunca devem ser confundidos com entrega confirmada.
  if [[ -n "$TOKEN" && -n "$CHAT" ]]; then
    if ! curl -fsS -m 10 "https://api.telegram.org/bot${TOKEN}/sendMessage" \
      -d chat_id="$CHAT" --data-urlencode text="$MSG" > "$TMP/alert.json" 2>/dev/null ||
      ! grep -Eq '"ok"[[:space:]]*:[[:space:]]*true' "$TMP/alert.json"; then
      echo '[backup] entrega do alerta nao confirmada'
    fi
  else
    echo '[backup] alerta sem configuracao'
  fi
  echo "[backup] FALHAS: ${FALHAS[*]}"
  exit 1
fi

HC_URL=$(read_value "$BACKUP_ENV" HC_BACKUP_URL)
if [[ -n "$HC_URL" ]]; then
  curl -fsS -m 10 "$HC_URL" >/dev/null 2>&1 || { echo '[backup] heartbeat falhou'; exit 1; }
fi
if [[ "$OFFSITE_REQUIRED" == 1 ]]; then
  echo '[backup] ok: SQLite, Postgres e copia externa verificados'
else
  echo '[backup] ok: SQLite e Postgres locais; copia externa nao habilitada'
fi
