#!/usr/bin/env bash
# Get the newest version, back up, switch over, and go back by itself if it doesn't start.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
[ -e "$HOME_DIR/current" ] || stop_with "it isn't installed yet."
SOURCE="$(cat "$HOME_DIR/source")"
[ -d "$SOURCE" ] || stop_with "your copy of the project is no longer at $SOURCE."
OLD="$(readlink -f "$HOME_DIR/current")"

if [ -d "$SOURCE/.git" ] && [ "${1:-}" != "--no-download" ]; then
  say "Downloading the newest version…"
  owner="$(stat -c %U "$SOURCE")"
  # HEAD is whatever the project's main branch is today, even if it was renamed since this copy was made.
  runuser -u "$owner" -- git -C "$SOURCE" fetch -q origin HEAD
  runuser -u "$owner" -- git -C "$SOURCE" merge --ff-only FETCH_HEAD
fi
say "Preparing the new version…"
build_release "$SOURCE"

has_systemd && systemctl stop "$SERVICE"
BACKUP="$(as_app backup)" || { has_systemd && systemctl start "$SERVICE"; stop_with "the backup failed, so nothing was updated."; }
say "Backup saved: $BACKUP"

go_back() {
  say "The new version didn't work. Going back to the previous one…"
  has_systemd && systemctl stop "$SERVICE" || true
  ln -sfn "$OLD" "$HOME_DIR/current"
  as_app restore "$BACKUP" >/dev/null
  has_systemd && systemctl start "$SERVICE" || true
  stop_with "the update was undone. Your data is as it was before."
}
ln -sfn "$RELEASE" "$HOME_DIR/current"
as_app migrate || go_back
if has_systemd; then
  install -m 644 "$RELEASE/scripts/magpie.service" "/etc/systemd/system/$SERVICE"
  systemctl daemon-reload
  systemctl start "$SERVICE" || go_back
  wait_until_alive || go_back
fi

link_commands

# Keep this version and the previous one.
for folder in "${HOME_DIR:?}"/releases/*/; do
  folder="${folder%/}"
  [ "$folder" = "$RELEASE" ] || [ "$folder" = "$OLD" ] || rm -rf -- "${folder:?}"
done
say "Updated."
