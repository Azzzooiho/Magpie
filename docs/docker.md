# Running Magpie with Docker

This is an alternative to the install script. Use one or the other. It needs Docker with Compose.

Download it and start it:

```bash
git clone https://github.com/Azzzooiho/Magpie.git
```

```bash
cd Magpie && TZ=America/New_York docker compose up -d --build
```

Use your own time zone: quiet hours and the start of the month follow it. To avoid typing it every time, put
`TZ=America/New_York` in a file called `.env` next to `compose.yaml`.

Open `http://YOUR-SERVER:6247` and follow the setup. Your data, backups and keys live in a Docker volume called
`magpie-data`, and survive updates.

## Look after it

Run these in the `Magpie` folder.

| To | Run |
|---|---|
| Back up | `docker compose exec magpie python -m magpie backup` |
| Copy the backups out | `docker compose cp magpie:/data/backups ./backups` |
| Update, with a backup first | `docker compose exec magpie python -m magpie backup && git pull && docker compose up -d --build` |
| See memory and disk use | `docker compose exec magpie python -m magpie stats` |
| See its latest messages | `docker compose logs --tail 50` |
| Stop it and keep the data | `docker compose down` |

To restore, stop it first, then name one of the files in `/data/backups`:

```bash
docker compose stop
```

```bash
docker compose run --rm magpie python -m magpie restore /data/backups/NAME.db
```

```bash
docker compose up -d
```

Unlike `magpie-update`, an update with Docker doesn't undo itself if the new version fails. Restore the backup and
go back to the earlier version with git.

`docker compose down --volumes` deletes all your data, keys included.

## About network access

Docker can hide where a visitor comes from, so Magpie's own "home network only" check may not see outside visitors
for what they are. Don't forward port 6247 on your router. For access from elsewhere, see
[Reaching Magpie from outside](remote-access.md).
