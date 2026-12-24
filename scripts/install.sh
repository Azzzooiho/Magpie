#!/usr/bin/env bash
# First install on Debian. Run from your copy of the project: sudo ./scripts/install.sh
set -euo pipefail
SOURCE="$(cd "$(dirname "$0")/.." && pwd)"
. "$SOURCE/scripts/common.sh"
need_root
[ ! -e "$HOME_DIR/current" ] || stop_with "it is already installed. To update, run: sudo $APP-update"
command -v apt-get >/dev/null || stop_with "this script is for Debian and similar systems."

say "Installing what the system needs…"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv >/dev/null
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || stop_with "Python 3.11 or newer is needed (Debian 12 or later)."

id "$APP" >/dev/null 2>&1 || useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$APP"
install -d -o "$APP" -g "$APP" -m 700 "$DATA_DIR"
install -d -m 755 "$HOME_DIR" "$HOME_DIR/releases"
if [ ! -e "$DATA_DIR/.env" ]; then
  if [ -e "$SOURCE/.env" ]; then from="$SOURCE/.env"; else from="$SOURCE/.env.example"; fi
  install -o "$APP" -g "$APP" -m 600 "$from" "$DATA_DIR/.env"
fi

say "Installing the app…"
build_release "$SOURCE"
ln -sfn "$RELEASE" "$HOME_DIR/current"
printf '%s\n' "$SOURCE" > "$HOME_DIR/source"
for command in update backup restore stats; do
  ln -sfn "$HOME_DIR/current/scripts/$command.sh" "/usr/local/bin/$APP-$command"
done
as_app migrate

if has_systemd; then
  install -m 644 "$RELEASE/scripts/magpie.service" "/etc/systemd/system/$SERVICE"
  systemctl daemon-reload
  systemctl enable --quiet --now "$SERVICE"
  wait_until_alive || stop_with "it did not start. See why with: journalctl -u $SERVICE -n 50"
else
  say "This machine has no systemd, so nothing was started."
fi

say ""
say "Installed. Open http://$(hostname -I 2>/dev/null | awk '{print $1}'):$(port) on your network."
say "Your keys go in $DATA_DIR/.env. After changing it: sudo systemctl restart $SERVICE"
