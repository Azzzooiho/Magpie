#!/usr/bin/env bash
# Go back to a backup: sudo magpie-restore FILE. Your current data is saved first.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
if [ $# -ne 1 ]; then
  say "Which backup? For example: sudo $APP-restore $DATA_DIR/backups/NAME.db"
  ls -1t "$DATA_DIR/backups" 2>/dev/null || say "There are no backups yet."
  exit 1
fi
[ -f "$1" ] || stop_with "there is no file at $1"
COPY="$(mktemp "$DATA_DIR/restore.XXXXXX")"
trap 'rm -f -- "${COPY:?}"' EXIT
cat -- "$1" > "$COPY"
chown "$APP:$APP" "$COPY"
has_systemd && systemctl stop "$SERVICE"
RESULT=0
as_app restore "$COPY" || RESULT=$?
has_systemd && systemctl start "$SERVICE"
[ "$RESULT" = 0 ] || stop_with "nothing was restored. Your data is as it was."
