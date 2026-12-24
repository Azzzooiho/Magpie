# Magpie

Tells you when a game you want is at a really good price, and suggests new ones you'll probably enjoy.
It runs on your own server. Prices from Steam and [CheapShark](https://www.cheapshark.com/).

**Status:** in development. See [docs/PROGRESS.md](docs/PROGRESS.md) for what works today.

## Install on Debian 12 or later

You need a [Steam Web API key](https://steamcommunity.com/dev/apikey). From your copy of this project:

```bash
sudo ./scripts/install.sh
```

Add your key after `STEAM_API_KEY=`:

```bash
sudo nano /var/lib/magpie/.env
```

```bash
sudo systemctl restart magpie
```

Then open `http://YOUR-SERVER:8420`, create your account, and add your Steam profile in Settings.

## Look after it

| To | Run |
|---|---|
| Update (backs up first, and undoes itself if it fails) | `sudo magpie-update` |
| Back up | `sudo magpie-backup` |
| Restore | `sudo magpie-restore FILE` |
| See memory and disk use | `sudo magpie-stats` |

Backups are saved in `/var/lib/magpie/backups`. They hold your data but not your keys.
Copy them to another machine now and then.

Magpie only answers on your home network and Tailscale.

## For developers

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

```bash
.venv/bin/python -m pytest
```

Tests use saved replies and never touch the network. Design notes are in [docs/](docs/).
