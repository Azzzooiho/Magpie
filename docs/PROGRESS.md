# Progress

**Status:** all planned milestones are built and approved.

## Done
- **1. Foundations** (approved): data sources checked, database, login, Steam sync, "Needs a look", games
  added by hand, background worker, install, update with automatic undo, backup, restore, stats.
- **2. Prices** (approved): price checks from Steam and CheapShark, history saved only on change, watchlist,
  game pages with prices by store and a chart, per-game choices, Night nest style.
- **3. Sniping** (approved): taste profile with corrections and favourites, deal score with its reasons, alerts through
  Discord and ntfy, quiet hours, daily limit, grouping, daily digest, "Recent alerts" page.
- **Early from milestone 7, at the owner's request:** one-command install, `magpie-uninstall`, default port 6247.

- **4. Look and feel** (approved): the nest on the home screen with full, calm, unsure, busy and empty states, home
  screen and wording around one question, feather scores, small animations, light or dark per device.

- **5. Recommendations** (approved): catalogue of about 11,000 games, ten picks with a reason, a "maybe not" and advice,
  feedback with undo, moods, filters, blocked tags, adult games hidden, picks on Home, hidden-game test.

- **6. Budget** (approved): monthly amount, purchases in two taps with undo, "Best use of my budget", what's left on Home and
  game pages, a remark when several similar games are still unplayed.

- **7. Finish** (approved): guided setup in six checked steps that can be skipped and resumed, keys and alert addresses entered in
  the browser, Health page, Docker Compose, guides for Docker, Tailscale and reverse proxies.

## Measured in milestone 7 (development machine)
- Memory: 61 MB idle after a start, 87 MB after heavy browsing, 93 MB at the highest.
- Disk: program 30 MB, database 9 MB with the full catalogue, covers a few MB (capped at 150 MB).
- With Docker: the image is 226 MB.

## Next
Nothing planned. The known problems below still need a try on the owner's server.

## Known problems
- Discord has not been tried with a real webhook. **Owner:** press "Send a test" once it is set up.
- CheapShark's store links are blocked from the development machine. **Owner: please try one from home.**
- Taste rests on six well-played games, so it is a first impression. Favourites and corrections improve it.
- The Tailscale steps come from Tailscale's own command help, but were not tried on a real Tailscale network.
- The Caddy example was not tried. The nginx example and Docker were.

## Approvals given
- 2026-12-24: network access to Steam, CheapShark and Steam's image site while developing.
- 2026-12-24: the overall plan, including the deal score and recommendation formulas.
- 2026-12-24: milestone 1, and the Night nest visual direction.
- 2026-12-24: the repository made public by the owner, after replacing two game names in the tests.
- 2026-12-24: milestone 2; a past giveaway counts as $0; a "magpie" environment with ntfy.sh and discord.com.
- 2026-12-24: milestone 3. The app was installed on the owner's server and starts through systemd.
- 2026-12-24: milestone 4.
- 2026-12-24: milestone 5.
- 2026-12-24: milestone 6.
- 2026-12-24: milestone 7.
