#!/bin/bash
# Writes one compressed copy of everything the server keeps about accounts, and deletes the copies older than the newest KEEP.
# Run by cerulean-eternity-backup.timer once a day, as the user that owns the install folder; it can also be run by hand.
# Settings (environment): APP = the install folder, DEST = where the copies go, KEEP = how many copies to keep.
# It first asks the running server to write every changed account (the account store flushes once a second, this closes the last second) and waits for the answer, so the copy holds the state of now.
set -euo pipefail
APP="${APP:-/opt/cerulean-eternity}"
DEST="${DEST:-/var/lib/cerulean-eternity/backups}"
KEEP="${KEEP:-14}"
GATE="$APP/gate"
mkdir -p "$DEST"

# The flush request: the server answers by writing the acknowledgement file again; a server that is not running is simply skipped (its files are already complete on disk).
ACK="$GATE/accounts/.ctl_ack"
before=$(stat -c %Y "$ACK" 2>/dev/null || echo 0)
touch "$GATE/accounts/.ctl_flush"
for _ in $(seq 1 20); do
    sleep 0.5
    [ "$(stat -c %Y "$ACK" 2>/dev/null || echo 0)" != "$before" ] && break
done

# What is copied: the account files, the index, the sign-in records, the friend chat and the per-account run logs. The game data tables and the code are in git / the deployment, not here.
name="accounts-$(date -u +%Y%m%d-%H%M%S).tar.gz"
tar -C "$GATE" -czf "$DEST/$name.part" accounts profiles warehouses run_audit account_auth_store.json friend_chat_store.json coop_trace.json 2>/dev/null || true
mv "$DEST/$name.part" "$DEST/$name"
echo "backup written: $DEST/$name ($(stat -c %s "$DEST/$name") bytes)"

# Older copies go.
ls -1t "$DEST"/accounts-*.tar.gz | tail -n +$((KEEP + 1)) | xargs -r rm -f
