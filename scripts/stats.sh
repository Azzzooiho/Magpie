#!/usr/bin/env bash
# Show how much memory and disk the app uses.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
as_app stats
say "Program:  $(du -sm "$(readlink -f "$HOME_DIR/current")" | cut -f1) MB"
