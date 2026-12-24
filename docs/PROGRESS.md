# Progress

**Status:** milestone 1 (Foundations) built, waiting for the owner's review and choice of visual direction.

## Done
- Data sources checked with real calls (`docs/data-sources.md`).
- Project, database and migrations, login, Steam library and wishlist sync, "Needs a look", games added
  by hand, background worker, CheapShark client.
- Three visual directions for the home screen (`docs/design/`).
- Checked by keyboard, with reduced motion, and in both themes at phone and desktop sizes.
- Install, update (with automatic undo), backup, restore and stats scripts.

## Next
1. **Owner:** choose a visual direction and review milestone 1.
2. Milestone 2: watchlist, price tracking, game page and price chart, in the chosen style.

## Known problems
- Not yet run on the owner's server, so starting through systemd is untested.
- CheapShark's store links answered 403 to an automated request. Try one in a browser in milestone 2.
- The app itself still has a plain temporary look until a direction is chosen.
- A past giveaway makes the "lowest ever" price $0.00, which drags the deal score down. The approved
  formula doesn't cover it. Ask the owner in milestone 3.
- Discord and ntfy docs can't be reached from the development environment. Needed before milestone 3.

## Approvals given
- 2026-12-24: network access to Steam, CheapShark and Steam's image site while developing.
- 2026-12-24: the overall plan, including the deal score and recommendation formulas.
