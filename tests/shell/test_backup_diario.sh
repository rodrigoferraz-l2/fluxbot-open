#!/usr/bin/env bash
# Falhas injetadas sem rede ou dados reais.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir "$T/bin"
cat > "$T/bin/mock" <<'MOCK'
#!/usr/bin/env bash
set -eu
cmd=${0##*/}
echo "$cmd $*" >> "$TRACE"
case "$cmd" in
 backup-python)
   [[ "$CASE" == offsite_fail ]] && exit 1
   exit 0;;
 sqlite3)
   if [[ "$2" == 'PRAGMA quick_check;' ]]; then
     [[ "$CASE" == sqlite_invalid ]] && echo corrupt || echo ok
   else
     [[ "$CASE" == sqlite_fail ]] && exit 1
     target=${2#*\'}; target=${target%\'}; printf db > "$target"
   fi;;
 gzip)
   [[ "$CASE" == gzip_fail ]] && exit 1
   [[ "$CASE" == gzip_invalid && "$1" == -t ]] && exit 1
   [[ "$1" == -f ]] && mv "$2" "$2.gz"
   exit 0;;
 pg_dump)
   [[ "$CASE" == dump_fail ]] && exit 1
   [[ "$1" == '--dbname=service=fluxboard_backup' ]] || exit 2
   [[ "$CASE" == empty_dump ]] && : > "$4" || printf dump > "$4";;
 pg_restore)
   [[ "$CASE" == invalid_dump ]] && exit 1
   echo 'TABLE DATA public synthetic';;
 curl)
   [[ "$CASE" == alert_fail ]] && { echo '{"ok":false}'; exit 0; }
   [[ "$CASE" == heartbeat_fail && "$*" == *healthcheck.invalid* ]] && exit 1
   echo '{"ok":true}';;
esac
MOCK
chmod +x "$T/bin/mock"
for cmd in sqlite3 gzip pg_dump pg_restore curl backup-python; do ln -s mock "$T/bin/$cmd"; done
for case_name in missing empty whitespace sqlite_fail sqlite_invalid gzip_fail gzip_invalid dump_fail empty_dump invalid_dump alert_fail heartbeat_fail offsite_fail offsite_success success; do
  D="$T/$case_name"; mkdir -p "$D/backups"
  printf source > "$D/source.db"
  printf old > "$D/backups/fluxboard-old.dump"
  touch -t 202001010000 "$D/backups/fluxboard-old.dump"
  printf 'TELEGRAM_BOT_TOKEN=synthetic\nTELEGRAM_CHAT_ID=synthetic\n' > "$D/env"
  printf 'FLUXBOARD_PG_URL="service=fluxboard_backup"\nHC_BACKUP_URL=https://healthcheck.invalid\n' > "$D/backup-env"
  case "$case_name" in
    missing) rm "$D/backup-env";;
    empty|alert_fail) printf 'FLUXBOARD_PG_URL=""\n' > "$D/backup-env";;
    whitespace) printf 'FLUXBOARD_PG_URL="   "\n' > "$D/backup-env";;
  esac
  if [[ "$case_name" == offsite_* ]]; then printf 'OFFSITE_REQUIRED=1\n' >> "$D/backup-env"; fi
  : > "$D/trace"
  rc=0
  PATH="$T/bin:$PATH" CASE="$case_name" TRACE="$D/trace" DEST="$D/backups" ENV_FILE="$D/env" \
    BACKUP_PYTHON="$T/bin/backup-python" BACKUP_ENV="$D/backup-env" SQLITE_DB="$D/source.db" bash "$ROOT/scripts/backup_diario.sh" > "$D/output" 2>&1 || rc=$?
  if [[ "$case_name" == success || "$case_name" == offsite_success ]]; then
    [[ "$rc" == 0 ]] && [[ ! -f "$D/backups/fluxboard-old.dump" ]]
    grep -q healthcheck.invalid "$D/trace"
    [[ $(find "$D/backups" -name 'fluxboard-*.dump' | wc -l | tr -d ' ') == 1 ]]
  elif [[ "$case_name" == heartbeat_fail ]]; then
    [[ "$rc" != 0 ]]; grep -q 'heartbeat falhou' "$D/output"
  else
    [[ "$rc" != 0 ]] && [[ -f "$D/backups/fluxboard-old.dump" ]]
    ! grep -q healthcheck.invalid "$D/trace"
    grep -q 'FALHAS' "$D/output"
    [[ "$case_name" != alert_fail ]] || grep -q 'nao confirmada' "$D/output"
  fi
  ! grep -q postgresql "$D/output"
  [[ -z $(find "$D/backups" -type d -name '.backup.*') ]]
  echo "PASS $case_name"
done
