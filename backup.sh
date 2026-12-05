#!/bin/sh
# Back up the server's data to another machine over SSH, once a day. Run
# from cron on the home server, e.g. every 15 minutes in a window when the
# backup machine is on:
#
#   */15 20-21 * * * ~/Containers/esp32-board/backup.sh >> ~/Containers/esp32-board/backup.log 2>&1
#
# Each backup is one archive, display-YYYY-MM-DD.tar.gz, holding:
#   board.db     a consistent copy of the database (SQLite backup API)
#   secret.key   decrypts the Immich keys in the database
#   firmware/    the current firmware release only
#   .env         the server's settings (TfL keys, Resend key, ...)
# The archive holds secrets: the backup folder must stay private.
# Run with --force to back up again on a day that already has one.
set -eu
cd "$(dirname "$0")"
# Where to: BACKUP_TARGET (user@host, key login) and BACKUP_FOLDER (an
# existing folder there), from .env (or the environment); optional
# BACKUP_KEEP (default 30).
setting() { eval "v=\${$1:-}"; [ -n "$v" ] && { echo "$v"; return; }
    sed -n "s/^$1=//p" .env 2>/dev/null | tail -n 1; }
TARGET=$(setting BACKUP_TARGET)
FOLDER=$(setting BACKUP_FOLDER)
KEEP=$(setting BACKUP_KEEP); KEEP=${KEEP:-30}
if [ -z "$TARGET" ] || [ -z "$FOLDER" ]; then
    echo "$(date '+%F %T') set BACKUP_TARGET and BACKUP_FOLDER in .env" >&2
    exit 1
fi
TODAY=$(TZ=Europe/London date +%F)
NAME="display-$TODAY.tar.gz"
STAMP=.last-backup

if [ "${1:-}" != "--force" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$TODAY" ]; then
    exit 0  # already done today
fi
if ! ssh -o BatchMode=yes -o ConnectTimeout=10 "$TARGET" true 2>/dev/null; then
    exit 0  # the backup machine is off: try again later
fi

umask 077
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir "$WORK/display"

# Inside the container (the files belong to root): copy the database
# safely, the key and the current firmware, and stream them out as a tar.
docker compose exec -T esp32-board python - <<'EOF' | tar -xf - -C "$WORK/display"
import io, os, shutil, sqlite3, sys, tarfile, tempfile
out = tempfile.mkdtemp()
src = sqlite3.connect("/data/board.db")
dst = sqlite3.connect(os.path.join(out, "board.db"))
src.backup(dst)
dst.close()
row = src.execute("SELECT version FROM firmware_current WHERE id = 1").fetchone()
src.close()
shutil.copy("/data/secret.key", out)
if row and os.path.exists(f"/data/firmware/{row[0]}.bin"):
    os.makedirs(os.path.join(out, "firmware"))
    shutil.copy(f"/data/firmware/{row[0]}.bin", os.path.join(out, "firmware"))
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
    for name in sorted(os.listdir(out)):
        tar.add(os.path.join(out, name), arcname=name)
shutil.rmtree(out)
EOF
cp .env "$WORK/display/.env"
tar -czf "$WORK/$NAME" -C "$WORK" display

ssh -o BatchMode=yes "$TARGET" "umask 077 && cat > '$FOLDER/$NAME.part' && chmod 600 '$FOLDER/$NAME.part' && mv '$FOLDER/$NAME.part' '$FOLDER/$NAME' \
    && cd '$FOLDER' && ls -1 display-*.tar.gz | sort -r | tail -n +$((KEEP + 1)) | xargs -r rm -f" < "$WORK/$NAME"
echo "$TODAY" > "$STAMP"
echo "$(date '+%F %T') backed up $NAME ($(wc -c < "$WORK/$NAME") bytes)"
