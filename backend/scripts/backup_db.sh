#!/usr/bin/env bash
# Nightly backup of the LCO Desk database to S3. Runs on the EC2 server from cron, outside the app containers,
# so a broken app deploy never stops backups.
#
#   bash ~/lco-desk/backend/scripts/backup_db.sh            # run by hand
#   crontab:  30 2 * * * bash $HOME/lco-desk/backend/scripts/backup_db.sh >> $HOME/lco-backups/backup.log 2>&1
#             (02:30 on a server whose clock is IST: check with `timedatectl`; on a UTC clock use 0 21 * * *)
#
# What it does:
#   1. pg_dump of the app tables (schema "public") from the database in backend/.env
#      (uses the postgres:17 image, so nothing extra is installed on the server)
#   2. checks the file opens and holds customers + payments, so a broken file is never uploaded
#   3. uploads to s3://$BACKUP_S3_BUCKET/db/YYYY/MM/ (encrypted at rest by S3), using the EC2 instance role:
#      no access keys anywhere
#   4. keeps the last $KEEP_LOCAL_DAYS days on the server for a quick restore; S3 lifecycle deletes old ones
#   5. pings $BACKUP_HEALTHCHECK_URL (optional) so you get an alert when a night is missed
#
# Settings read from backend/.env (only these keys; the rest of .env is never loaded):
#   POSTGRES_HOST POSTGRES_PORT POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD POSTGRES_SSLMODE
#   BACKUP_S3_BUCKET (required)  BACKUP_HEALTHCHECK_URL (optional)  AWS_REGION (optional, default ap-south-1)
#
# Restore test (never touches the live database): bash backend/scripts/restore_test.sh
set -Eeuo pipefail
umask 077
# cron starts with a bare PATH; the AWS CLI from snap or the official installer lives in these.
export PATH="$PATH:/usr/local/bin:/snap/bin"

BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$BACKEND_DIR/.env}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/lco-backups}"
KEEP_LOCAL_DAYS="${KEEP_LOCAL_DAYS:-3}"
PG_IMAGE="${PG_IMAGE:-postgres:17-alpine}"
PG_CLIENT="${PG_CLIENT:-docker}"   # "host" = use pg_dump installed on this machine (for local testing)

# File names, S3 folders and log lines are in IST whatever the server clock is set to.
now() { TZ=Asia/Kolkata date "$@"; }
log() { echo "$(now '+%Y-%m-%d %H:%M:%S') IST $*"; }

# Read one KEY=value from .env without running the file as a script (values can hold $, quotes, spaces).
env_get() {
  local line
  line=$(grep -E "^[[:space:]]*$1=" "$ENV_FILE" | tail -n 1 || true)
  line="${line#*=}"
  line="${line%$'\r'}"
  if [[ ${#line} -ge 2 && ( ( "${line:0:1}" == '"' && "${line: -1}" == '"' ) || ( "${line:0:1}" == "'" && "${line: -1}" == "'" ) ) ]]; then
    line="${line:1:${#line}-2}"
  fi
  printf '%s' "$line"
}

[[ -r "$ENV_FILE" ]] || { log "FAILED: cannot read $ENV_FILE"; exit 1; }

PGHOST=$(env_get POSTGRES_HOST)
PGPORT=$(env_get POSTGRES_PORT); PGPORT="${PGPORT:-5432}"
PGDATABASE=$(env_get POSTGRES_DB)
PGUSER=$(env_get POSTGRES_USER)
PGPASSWORD=$(env_get POSTGRES_PASSWORD)
PGSSLMODE=$(env_get POSTGRES_SSLMODE); PGSSLMODE="${PGSSLMODE:-require}"
BUCKET="${BACKUP_S3_BUCKET:-$(env_get BACKUP_S3_BUCKET)}"
PING_URL="${BACKUP_HEALTHCHECK_URL:-$(env_get BACKUP_HEALTHCHECK_URL)}"
REGION="${AWS_REGION:-$(env_get AWS_REGION)}"; REGION="${REGION:-ap-south-1}"
export PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGSSLMODE

# verify-ca / verify-full need the CA file. .env gives its path as the web container sees it (/app/...),
# which is backend/... on this server.
ROOTCERT=$(env_get POSTGRES_SSLROOTCERT)
CERT_MOUNT=()
if [[ -n "$ROOTCERT" ]]; then
  [[ "$ROOTCERT" == /app/* ]] && ROOTCERT="$BACKEND_DIR/${ROOTCERT#/app/}"
  [[ "$ROOTCERT" != /* ]] && ROOTCERT="$BACKEND_DIR/$ROOTCERT"
  [[ -r "$ROOTCERT" ]] || CERT_ERR="POSTGRES_SSLROOTCERT file not found: $ROOTCERT"
  if [[ "$PG_CLIENT" == "host" ]]; then
    export PGSSLROOTCERT="$ROOTCERT"
  else
    export PGSSLROOTCERT=/certs/root.crt
    CERT_MOUNT=(-e PGSSLROOTCERT -v "$ROOTCERT:/certs/root.crt:ro")
  fi
fi

ping_health() {  # $1 = "" for success, "/fail" for failure. Never fails the script.
  [[ -n "$PING_URL" ]] && curl -fsS -m 10 --retry 3 -o /dev/null "${PING_URL}$1" || true
}
on_error() {
  log "FAILED at line $1 (see messages above)"
  ping_health /fail
  rm -f "${PARTIAL:-}"
}
trap 'on_error $LINENO' ERR

[[ -n "$PGHOST" && -n "$PGDATABASE" && -n "$PGUSER" ]] || { log "FAILED: POSTGRES_HOST/DB/USER missing in $ENV_FILE"; ping_health /fail; exit 1; }
[[ -z "${CERT_ERR:-}" ]] || { log "FAILED: $CERT_ERR"; ping_health /fail; exit 1; }
[[ -n "$BUCKET" ]] || { log "FAILED: add BACKUP_S3_BUCKET=<bucket name> to $ENV_FILE"; ping_health /fail; exit 1; }
command -v aws >/dev/null || { log "FAILED: AWS CLI not installed (sudo snap install aws-cli --classic)"; ping_health /fail; exit 1; }

mkdir -p "$BACKUP_DIR"
# Only one backup at a time (a slow night must not overlap the next run).
exec 9>"$BACKUP_DIR/.lock"
flock -n 9 || { log "another backup is still running, skipped"; exit 0; }

# Runs pg_dump / pg_restore either from the postgres image (server) or from this machine (testing).
pg() {
  if [[ "$PG_CLIENT" == "host" ]]; then
    "$@"
  else
    # Password and settings go in as environment (-e NAME), so they never show in `ps` or the cron log.
    docker run --rm --network host --user "$(id -u):$(id -g)" \
      -e PGHOST -e PGPORT -e PGDATABASE -e PGUSER -e PGPASSWORD -e PGSSLMODE "${CERT_MOUNT[@]}" \
      -v "$BACKUP_DIR:/backups" "$PG_IMAGE" "$@"
  fi
}
in_pg() {  # path of a backup file as seen by pg()
  if [[ "$PG_CLIENT" == "host" ]]; then printf '%s' "$BACKUP_DIR/$1"; else printf '/backups/%s' "$1"; fi
}

STAMP=$(now +%Y%m%d-%H%M)
NAME="lcodesk-$STAMP.dump"
FILE="$BACKUP_DIR/$NAME"
PARTIAL="$FILE.partial"
START=$SECONDS

log "backup start: $PGDATABASE on $PGHOST"
# --schema=public: only the app's tables (Supabase's own auth/storage schemas are not ours and fail to dump).
# --no-owner --no-privileges: the file restores into any Postgres, not only this one.
pg pg_dump --format=custom --compress=6 --schema=public --no-owner --no-privileges \
  --file="$(in_pg "$NAME.partial")"

# Check before upload: the file must open and contain the core tables with data.
LIST=$(pg pg_restore --list "$(in_pg "$NAME.partial")")
for table in customers_customer billing_payment orgs_organization; do
  grep -qE "TABLE DATA public $table " <<<"$LIST" || { log "FAILED: $table missing from the dump"; false; }
done
mv "$PARTIAL" "$FILE"
SIZE=$(du -h "$FILE" | cut -f1)
SHA=$(sha256sum "$FILE" | cut -d' ' -f1)

KEY="db/${STAMP:0:4}/${STAMP:4:2}/$NAME"
aws s3 cp "$FILE" "s3://$BUCKET/$KEY" --region "$REGION" --only-show-errors \
  --sse AES256 --metadata "sha256=$SHA"

find "$BACKUP_DIR" -maxdepth 1 -name 'lcodesk-*.dump' -mtime +"$KEEP_LOCAL_DAYS" -delete
find "$BACKUP_DIR" -maxdepth 1 -name 'lcodesk-*.partial' -mmin +360 -delete

log "backup ok: s3://$BUCKET/$KEY ($SIZE, $((SECONDS - START))s, sha256 ${SHA:0:12})"
ping_health ""
