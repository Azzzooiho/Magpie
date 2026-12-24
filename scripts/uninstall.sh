#!/usr/bin/env bash
# Remove the app: sudo magpie-uninstall. Your data stays unless you choose to delete it.
#   --yes          don't ask
#   --delete-data  also delete your games, settings, keys and backups
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"

# Inside a function, because this file deletes itself along the way.
main() {
  need_root
  local yes="" wipe="" answer="" option source
  for option in "$@"; do
    case "$option" in
      --yes) yes=1 ;;
      --delete-data) wipe=1 ;;
      *) stop_with "unknown option $option. Use --yes or --delete-data." ;;
    esac
  done
  if [ -z "$yes" ]; then
    can_ask || stop_with "there is nobody to ask. Add --yes to go ahead."
    ask answer "Remove the app from this server? [y/N] "
    case "$answer" in [yY]*) ;; *) say "Nothing was removed."; return ;; esac
    if [ -z "$wipe" ] && [ -d "$DATA_DIR" ]; then
      say ""
      say "Your games, settings, keys and backups are in $DATA_DIR."
      ask answer "Press Enter to keep them, or type DELETE to erase them for good: "
      [ "$answer" != DELETE ] || wipe=1
    fi
  fi

  cd /
  source="$(cat "$HOME_DIR/source" 2>/dev/null || true)"
  if has_systemd; then
    systemctl disable --quiet --now "$SERVICE" 2>/dev/null || true
    rm -f -- "/etc/systemd/system/$SERVICE"
    systemctl daemon-reload
  fi
  for option in $COMMANDS; do rm -f -- "/usr/local/bin/$APP-$option"; done
  rm -rf -- "${HOME_DIR:?}"
  if [ -n "$wipe" ]; then
    rm -rf -- "${DATA_DIR:?}"
    userdel "$APP" 2>/dev/null || true
    say "Removed, along with all its data."
  else
    # The account stays too: it owns the data.
    say "Removed. Your data is still in $DATA_DIR, and installing again picks it up."
  fi
  if [ -n "$source" ] && [ -d "$source" ]; then
    say "Your own download in $source was left alone. You can delete it."
  fi
}
main "$@"
exit
