#!/usr/bin/env bash
# Install or update with one command, as root:
#   curl -fsSL https://raw.githubusercontent.com/Azzzooiho/Magpie/HEAD/scripts/get.sh | sudo bash
set -euo pipefail

# Everything is inside main, so a download that breaks off halfway runs nothing.
main() {
  local repo="${MAGPIE_REPO:-https://github.com/Azzzooiho/Magpie.git}" home=/opt/magpie
  local code="$home/code"
  [ "$(id -u)" = 0 ] || { echo "Stopped: this needs root. Put sudo before bash at the end of the command." >&2; exit 1; }
  command -v apt-get >/dev/null || { echo "Stopped: this is for Debian and similar systems." >&2; exit 1; }
  if ! command -v git >/dev/null; then
    echo "Installing git…"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git ca-certificates >/dev/null
  fi
  echo "Downloading…"
  mkdir -p "$home"
  if [ -d "$code/.git" ]; then
    # This folder belongs to the installer. Match the published version exactly.
    git -C "$code" fetch -q origin HEAD
    git -C "$code" reset -q --hard FETCH_HEAD
  else
    git clone -q "$repo" "$code"
  fi
  if [ -e "$home/current" ]; then
    printf '%s\n' "$code" > "$home/source"
    exec "$code/scripts/update.sh" --no-download
  fi
  exec "$code/scripts/install.sh"
}
main "$@"
