# Magpie

Magpie watches PC game prices for you and speaks up when a game you want is at a really good price.
It runs on your own server, and your library, playtime and taste stay there.

**Status:** in development, and not yet proven on a real server. [Progress and known problems](docs/PROGRESS.md)

## What it does

- **Watches your Steam wishlist**, plus any other game you add, across Steam and 12 other official stores.
- **Scores every deal from 0 to 100** and says why in one sentence. A big discount on a game you wouldn't
  enjoy doesn't score high. [How the score works](docs/deal-score.md)
- **Shows the history:** the lowest known price, and a chart that starts the day you install it.
- **Learns your taste** from what you play, and lets you correct it.
- **Recommends games** you're likely to enjoy, each with a reason, a "maybe not" and advice to buy or wait.
  [How the picks work](docs/recommendations.md)
- **Minds your budget:** log a purchase in two taps, see what's left this month, and get the best set of deals
  that fits. [How it works](docs/budget.md)
- **Sends alerts** to Discord or your phone, with quiet hours, a daily limit and one digest for smaller deals.

Still to come: guided setup and a health page.

Magpie never buys anything. It only links to the store. Prices are for the United States, in US dollars.

## Install on Debian 12 or later

```bash
curl -fsSL https://raw.githubusercontent.com/Azzzooiho/Magpie/HEAD/scripts/get.sh | sudo bash
```

If your server says `curl: command not found`, run `sudo apt-get install -y curl` first.

It asks for a free [Steam Web API key](https://steamcommunity.com/dev/apikey), then shows the address to open,
usually `http://YOUR-SERVER:6247`. If that port is taken, it picks the next free one.

Create your account there and add your Steam profile in Settings. On Steam, "My profile" and "Game details"
must be Public in your privacy settings.

To change the key or the port later, edit `/var/lib/magpie/.env` and restart:

```bash
sudo nano /var/lib/magpie/.env
```

```bash
sudo systemctl restart magpie
```

## Get alerts on your phone or in Discord

Add one or both of these to `/var/lib/magpie/.env`, then restart Magpie with `sudo systemctl restart magpie`:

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
| Uninstall | `sudo magpie-uninstall` |

Uninstalling asks before it does anything, and keeps your data unless you type DELETE.
Running the install command again also updates Magpie.

Backups are saved in `/var/lib/magpie/backups`. They hold your data but not your keys.
Copy them to another machine now and then.

Magpie only answers on your home network and Tailscale.

If something looks wrong, this shows its latest messages:

```bash
sudo journalctl -u magpie -n 50
```

## Where the data comes from

Games and playtime come from Steam. Prices come from Steam and [CheapShark](https://www.cheapshark.com/).
Some of the Steam addresses are unofficial and could change. [Details](docs/data-sources.md)

Magpie isn't connected to Valve, Steam or CheapShark.

## For developers

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

```bash
.venv/bin/python -m pytest
```

Tests use saved replies and never touch the network. Design notes are in [docs/](docs/).
