# Progress

**Status:** milestone 2 (Prices) built, waiting for the owner's review.

## Done
- **1. Foundations** (approved): data sources checked, database, login, Steam sync, "Needs a look", games
  added by hand, background worker, install, update with automatic undo, backup, restore, stats.
- **2. Prices:** price checks from Steam and CheapShark, history saved only on change, watchlist with
  sorting and quick target edits, game pages with prices by store and a history chart, per-game choices,
  snooze and mute, price settings. The app now wears the Night nest style.

## Measured in milestone 2 (development machine, 11 watched games)
- Memory: 60 MB idle after a start, 72 MB after browsing, 100 MB at the highest moment.
- Disk: program 30 MB, database 0.4 MB, covers 1.3 MB.

## Next
1. **Owner:** review milestone 2.
2. Milestone 3: taste profile, deal score, alerts, digest.

## Known problems
- Not yet run on the owner's server, so starting through systemd is untested.
- CheapShark's store links are blocked from the development machine, even in a real browser. **Owner:
  please try one from home.** If they fail there too, those stores need another kind of link.
- Mute, snooze, priority and smallest discount are saved but have nothing to act on until alerts exist.
- The home screen has the new style but not the nest itself. That is milestone 4.
- "Fit with my taste" on game pages waits for the taste profile in milestone 3.
- A past giveaway makes the "lowest ever" price $0.00, which drags the deal score down. The approved
  formula doesn't cover it. Ask the owner in milestone 3.
- Discord and ntfy docs can't be reached from the development environment. Needed before milestone 3.

## Approvals given
- 2026-12-24: network access to Steam, CheapShark and Steam's image site while developing.
- 2026-12-24: the overall plan, including the deal score and recommendation formulas.
- 2026-12-24: milestone 1, and the Night nest visual direction.
