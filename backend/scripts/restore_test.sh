#!/usr/bin/env bash
# Restore test: proves a backup really restores. Run once a month (and after any backup change).
# It restores into a throwaway Postgres container on this server and prints row counts.
# It NEVER connects to the live database.
#
#   bash ~/lco-desk/backend/scripts/restore_test.sh                       # newest file in ~/lco-backups
#   bash ~/lco-desk/backend/scripts/restore_test.sh s3://<bucket>/db/2026/12/lcodesk-20261213-2130.dump
#   bash ~/lco-desk/backend/scripts/restore_test.sh /path/to/lcodesk-....dump
#
# Compare the counts with the app (Customers page total, Receipts tab). They should match the backup time.
set -Eeuo pipefail
umask 077
export PATH="$PATH:/usr/local/bin:/snap/bin"

BACKUP_DIR="${BACKUP_DIR:-$HOME/lco-backups}"
PG_IMAGE="${PG_IMAGE:-postgres:17-alpine}"
PG_CLIENT="${PG_CLIENT:-docker}"   # "host" = use the Postgres server on this machine (local testing only)
SRC="${1:-}"
WORK=$(mktemp -d)
NAME="lcodesk-restore-test-$$"
TESTDB="restore_test_$$"

cleanup() {
  if [[ "$PG_CLIENT" == "host" ]]; then
    dropdb --if-exists "$TESTDB" 2>/dev/null || true
  else
    docker rm -f "$NAME" >/dev/null 2>&1 || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

if [[ -z "$SRC" ]]; then
  SRC=$(ls -1t "$BACKUP_DIR"/lcodesk-*.dump 2>/dev/null | head -n 1 || true)
  [[ -n "$SRC" ]] || { echo "No backup in $BACKUP_DIR. Give a file or s3:// path."; exit 1; }
fi
if [[ "$SRC" == s3://* ]]; then
  echo "Downloading $SRC ..."
  aws s3 cp "$SRC" "$WORK/backup.dump" --only-show-errors
  FILE="$WORK/backup.dump"
else
  FILE="$SRC"
fi
[[ -s "$FILE" ]] || { echo "Backup file is missing or empty: $FILE"; exit 1; }
# --schema=public: only the app's tables. Older dumps also hold Supabase's own schemas and extensions
#   (vault, auth, storage...), which exist only on Supabase and are not our data.
# --clean --if-exists: the dump creates schema "public", which every new database already has.
echo "Restoring $(basename "$SRC") ($(du -h "$FILE" | cut -f1)) into a throwaway database..."

if [[ "$PG_CLIENT" == "host" ]]; then
  createdb "$TESTDB"
  pg_restore --schema=public --clean --if-exists --no-owner --no-privileges --exit-on-error -d "$TESTDB" "$FILE"
  sql() { psql -X -q -A -t -d "$TESTDB" -c "$1"; }
else
  # No published port, data in memory (tmpfs): nothing is left behind and nothing is reachable from outside.
  docker run -d --name "$NAME" --tmpfs /var/lib/postgresql/data \
    -e POSTGRES_PASSWORD="restore-test-$$" -e POSTGRES_DB="$TESTDB" "$PG_IMAGE" >/dev/null
  # Ready over TCP = first-time setup finished (the setup-only server listens on the socket only).
  ready=""
  for _ in $(seq 1 90); do
    if docker exec "$NAME" pg_isready -q -h 127.0.0.1 -U postgres -d "$TESTDB"; then ready=1; break; fi
    sleep 1
  done
  [[ -n "$ready" ]] || { echo "Throwaway Postgres did not start:"; docker logs --tail 20 "$NAME"; exit 1; }
  docker exec -i "$NAME" pg_restore -h 127.0.0.1 -U postgres --schema=public --clean --if-exists --no-owner --no-privileges --exit-on-error -d "$TESTDB" < "$FILE"
  sql() { docker exec "$NAME" psql -X -q -A -t -h 127.0.0.1 -U postgres -d "$TESTDB" -c "$1"; }
fi

echo
echo "Restore OK. What the backup holds:"
printf '  %-22s %s\n' "Operators"           "$(sql 'select count(*) from orgs_organization')"
printf '  %-22s %s\n' "Customers"           "$(sql 'select count(*) from customers_customer')"
printf '  %-22s %s\n' "Bills"               "$(sql 'select count(*) from billing_bill')"
printf '  %-22s %s\n' "Payments"            "$(sql 'select count(*) from billing_payment')"
printf '  %-22s %s\n' "Latest payment (IST)" "$(sql "select coalesce(to_char(max(created_at) at time zone 'Asia/Kolkata', 'YYYY-MM-DD HH24:MI'), '-') from billing_payment")"
printf '  %-22s %s\n' "Tables"              "$(sql "select count(*) from information_schema.tables where table_schema='public'")"
echo
echo "The throwaway database is removed now. The live database was not touched."
