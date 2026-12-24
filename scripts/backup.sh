#!/usr/bin/env bash
# Save a copy of your data. Safe while the app is running. Keys in .env are not included.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
say "Backup saved: $(as_app backup)"
