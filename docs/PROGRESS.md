# Progress

**Status:** milestone 1 (Foundations) in progress. Plan, deal score and recommendation formulas approved.

## Done
- Data sources checked with real calls (`docs/data-sources.md`).
- Project, database and migrations, login, Steam library and wishlist sync, "Needs a look", games added
  by hand, background worker, CheapShark client.
- Install, update (with automatic undo), backup, restore and stats scripts.

## Next
1. Three visual directions for the home screen. **Needs the owner's choice.**
2. Finish the milestone 1 checks and send the summary.

## Known problems
- Not yet run on the owner's server, so starting through systemd is untested.
- CheapShark's store links answered 403 to an automated request. Try one in a browser in milestone 2.
- Discord and ntfy docs can't be reached from the development environment. Needed before milestone 3.

## Approvals given
- 2026-12-24: network access to Steam, CheapShark and Steam's image site while developing.
- 2026-12-24: the overall plan, including the deal score and recommendation formulas.
