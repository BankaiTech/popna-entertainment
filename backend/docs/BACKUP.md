# Database backups (nightly, to S3)

Supabase keeps its own backups, but those depend on the Supabase plan and the Supabase account.
This is **our own copy**: one file per night in our S3 bucket, kept 35 days, with an alert if a night is missed.

| Piece | Where |
|---|---|
| Backup script | `backend/scripts/backup_db.sh` (cron on the EC2 server, 02:30 IST) |
| Restore test | `backend/scripts/restore_test.sh` (throwaway database, never the live one) |
| Files | `s3://<bucket>/db/YYYY/MM/lcodesk-YYYYMMDD-HHMM.dump` + last 3 days in `~/lco-backups/` |
| Login to S3 | the EC2 instance role. **No access keys** in `.env`, git or chat |
| Missed-night alert | healthchecks.io (free), optional but recommended |

What the file holds: every app table (schema `public`), as a `pg_dump` custom-format file.
It does not hold `.env` (secrets): keep a copy of `.env` in your password manager.

---

## One-time setup (AWS console)

### 1. S3 bucket
S3 → **Create bucket**
- Name: `lcodesk-db-backups-<something-unique>` (bucket names are global)
- Region: **ap-south-1**
- **Block all public access: ON** (default)
- **Bucket Versioning: Enable** (an overwrite keeps the old file)
- Default encryption: **SSE-S3** (default)

### 2. Auto-delete old backups
Bucket → **Management** → **Create lifecycle rule**
- Name `expire-old-backups`, scope: prefix `db/`
- Tick **Expire current versions of objects** → `35` days
- Tick **Permanently delete noncurrent versions of objects** → `7` days
- Tick **Delete expired object delete markers or incomplete multipart uploads** → incomplete uploads `1` day

### 3. Permission for the server
EC2 → Instances → the API server → **Security** tab → **IAM role**.
- **If a role is shown:** IAM → Roles → that role → **Add permissions → Create inline policy**.
- **If it is empty:** IAM → Roles → **Create role** → trusted entity **AWS service → EC2** → skip the
  managed policies → name `lcodesk-api-ec2` → create. Add the inline policy below. Then
  EC2 → the instance → **Actions → Security → Modify IAM role** → pick `lcodesk-api-ec2`.

Inline policy (JSON tab, replace `BUCKET` twice), name `lcodesk-db-backup`:
```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Sid": "WriteAndReadBackups", "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject"],
      "Resource": "arn:aws:s3:::BUCKET/db/*" },
    { "Sid": "ListBackups", "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::BUCKET" }
  ]
}
```
There is **no delete permission** on purpose: if the server is ever broken into, the attacker cannot wipe
the backup history (and versioning keeps the old copy of anything overwritten).

### 4. Missed-night alert (optional, free)
healthchecks.io → sign up → **Add Check**
- Name `lcodesk-db-backup`, **Period 1 day**, **Grace 2 hours**
- Integrations: your email (add more if you like)
- Copy the **ping URL** (`https://hc-ping.com/...`). It goes in `.env` in the next step; it is not for git or chat.

The script pings it after every good backup and pings `/fail` on any error.
No ping for 26 hours, or a `/fail` → you get an email.

---

## One-time setup (server)

```bash
cd ~/lco-desk

# 1. AWS CLI (skip if `aws --version` already works)
aws --version || sudo snap install aws-cli --classic

# 2. The role works (shows the role name, no keys needed)
aws sts get-caller-identity

# 3. docker works without sudo for this user (cron runs as you)
docker ps >/dev/null && echo "docker ok"
#   if "permission denied": sudo usermod -aG docker $USER  then log out and back in

# 4. Add the settings to backend/.env (type them in nano; never paste them in chat)
nano backend/.env
#   BACKUP_S3_BUCKET=lcodesk-db-backups-<your-suffix>
#   BACKUP_HEALTHCHECK_URL=https://hc-ping.com/<your-uuid>      (optional)

# 5. First backup by hand: must end with "backup ok: s3://..."
mkdir -p ~/lco-backups
bash backend/scripts/backup_db.sh

# 6. Restore test: must end with "Restore OK" and counts that match the app
bash backend/scripts/restore_test.sh

# 7. Nightly at 02:30 IST. Cron uses the server clock: `timedatectl` shows Asia/Kolkata here.
#    (On a UTC clock the same time is 0 21 * * *.) First look for an OLD backup line and delete it:
crontab -l
crontab -e
#   delete any line with backup_db.sh, then add:
#   30 2 * * * bash $HOME/lco-desk/backend/scripts/backup_db.sh >> $HOME/lco-backups/backup.log 2>&1
```

Supabase newer than Postgres 17? The dump stops with "server version mismatch".
Fix: add `PG_IMAGE=postgres:18-alpine` before `bash` in the cron line (use the Supabase major version).

---

## Every month (5 minutes)
```bash
tail -n 5 ~/lco-backups/backup.log          # last nights all "backup ok"
bash ~/lco-desk/backend/scripts/restore_test.sh
```
Check the customer and payment counts look right for that night.
To test a file from S3 instead: `aws s3 ls s3://<bucket>/db/ --recursive | tail -3`, then
`bash ~/lco-desk/backend/scripts/restore_test.sh s3://<bucket>/db/2026/12/lcodesk-....dump`.

---

## Real restore (only after data loss)

**Restore into a NEW, empty database first, never straight over the live one.** `--clean` drops tables.

1. Supabase → create a new project (or a new database), note its session pooler connection details.
2. Stop the app so nothing writes meanwhile:
   `cd ~/lco-desk/backend && docker compose -f docker-compose.aws.yml stop web scheduler`
3. Pick the file (`ls -lt ~/lco-backups/` or download from S3 with `aws s3 cp`).
4. Restore (type the new password when asked, never on the command line):
   ```bash
   docker run --rm -it --network host -v ~/lco-backups:/backups:ro postgres:17-alpine \
     pg_restore --clean --if-exists --no-owner --no-privileges --exit-on-error \
     -h <new-host> -p 5432 -U <new-user> -d postgres /backups/lcodesk-YYYYMMDD-HHMM.dump
   ```
5. Point `POSTGRES_HOST` / `POSTGRES_USER` / `POSTGRES_PASSWORD` in `backend/.env` to the new database.
6. `docker compose -f docker-compose.aws.yml up -d` and check the app.
7. Anything after the backup time (payments that night) must be re-entered from receipts:
   the Receipts tab of the old app shows what was collected, if it still opens.
