# Progress

**Status:** milestone 3 (Sniping) built, waiting for the owner's review.

## Done
- **1. Foundations** (approved): data sources checked, database, login, Steam sync, "Needs a look", games
  added by hand, background worker, install, update with automatic undo, backup, restore, stats.
- **2. Prices** (approved): price checks from Steam and CheapShark, history saved only on change, watchlist,
  game pages with prices by store and a chart, per-game choices, Night nest style.
- **3. Sniping:** taste profile with corrections and favourites, deal score with its reasons, alerts through
  Discord and ntfy, quiet hours, daily limit, grouping, daily digest, "Recent alerts" page.
- **Early from milestone 7, at the owner's request:** one-command install, `magpie-uninstall`, default port 6247.

## Measured in milestone 3 (development machine, 6 watched games)
- Memory: 60-66 MB idle after a start, 76 MB after browsing, 101 MB at the highest moment.
- Disk: program 31 MB, database 0.8 MB, covers 1.3 MB.

## Next
1. **Owner:** review milestone 3.
2. Milestone 4: the nest, home screen, wording, animation, light and dark polish.

## Known problems
- Not yet run on the owner's server, so starting through systemd is untested.
- Discord has not been tried with a real webhook. **Owner:** press "Send a test" once it is set up.
- CheapShark's store links are blocked from the development machine. **Owner: please try one from home.**
- The home screen has the style but not the nest itself. That is milestone 4.
- Taste rests on six well-played games, so it is a first impression. Favourites and corrections improve it.

## Approvals given
- 2026-12-24: network access to Steam, CheapShark and Steam's image site while developing.
- 2026-12-24: the overall plan, including the deal score and recommendation formulas.
- 2026-12-24: milestone 1, and the Night nest visual direction.
- 2026-12-24: the repository made public by the owner, after replacing two game names in the tests.
- 2026-12-24: milestone 2; a past giveaway counts as $0; a "magpie" environment with ntfy.sh and discord.com.
