# Magpie

Tells you when a game you want is at a really good price, and suggests new ones you'll probably enjoy.
It runs on your own server. Prices from Steam and [CheapShark](https://www.cheapshark.com/).

**Status:** in development. See [docs/PROGRESS.md](docs/PROGRESS.md) for what works today.

## Install on Debian 12 or later

You need a [Steam Web API key](https://steamcommunity.com/dev/apikey). Run these as root (`sudo -i`).

**1. Let the server read this private repository.** Make a key for it:

```bash
apt-get install -y git openssh-client
```

```bash
mkdir -p -m 700 /root/.ssh && ssh-keygen -t ed25519 -N "" -C magpie-server -f /root/.ssh/magpie && cat /root/.ssh/magpie.pub
```

Copy the line starting with `ssh-ed25519` into the repository's Settings > Deploy keys > Add deploy key.
Leave "Allow write access" off.

**2. Download it:**

```bash
git clone -c core.sshCommand="ssh -i /root/.ssh/magpie -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new" git@github.com:Azzzooiho/Magpie.git /root/Magpie
```

**3. Install it:**

```bash
/root/Magpie/scripts/install.sh
```

Add your key after `STEAM_API_KEY=`:

```bash
sudo nano /var/lib/magpie/.env
```

```bash
sudo systemctl restart magpie
```

Then open `http://YOUR-SERVER:8420`, create your account, and add your Steam profile in Settings.

## Get alerts on your phone or in Discord

Add one or both of these to `/var/lib/magpie/.env`, then restart Magpie:

| For | Line to add | Where it comes from |
|---|---|---|
| Discord | `DISCORD_WEBHOOK_URL=` | Channel settings > Integrations > Webhooks > New webhook > Copy webhook URL |
| Phone | `NTFY_URL=https://ntfy.sh/your-topic` | Install the ntfy app and subscribe to a topic name nobody could guess |

Anyone who knows an ntfy topic name can read it, so make it long and random. Then open Settings > Alerts and
press "Send a test". The first alerts can cover sales that are already running.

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
