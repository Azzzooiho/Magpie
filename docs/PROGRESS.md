# Progress

**Status:** milestone 4 (Look and feel) built, waiting for the owner's review.

## Done
- **1. Foundations** (approved): data sources checked, database, login, Steam sync, "Needs a look", games
  added by hand, background worker, install, update with automatic undo, backup, restore, stats.
- **2. Prices** (approved): price checks from Steam and CheapShark, history saved only on change, watchlist,
  game pages with prices by store and a chart, per-game choices, Night nest style.
- **3. Sniping** (approved): taste profile with corrections and favourites, deal score with its reasons, alerts through
  Discord and ntfy, quiet hours, daily limit, grouping, daily digest, "Recent alerts" page.
- **Early from milestone 7, at the owner's request:** one-command install, `magpie-uninstall`, default port 6247.

- **4. Look and feel:** the nest on the home screen with full, calm, unsure, busy and empty states, home
  screen and wording around one question, feather scores, small animations, light or dark per device.

## Measured in milestone 4 (development machine, 6 watched games)
- Memory: 61 MB idle after a start, 75 MB after browsing, 108 MB at the highest moment.
- Disk: database 0.8 MB, covers 1.3 MB.
- Scrolling the home screen with the processor slowed four times: 60 frames a second, slowest frame 25 ms.

## Next
1. **Owner:** review milestone 4.
2. Milestone 5: catalogue, picks, feedback, moods, filters, hidden-game test. Adds today's picks to Home.
3. Milestone 6: budget. Adds "budget left" to Home.

## Known problems
- Discord has not been tried with a real webhook. **Owner:** press "Send a test" once it is set up.
- CheapShark's store links are blocked from the development machine. **Owner: please try one from home.**
- Home doesn't show picks or the budget yet; they arrive with milestones 5 and 6.
- Taste rests on six well-played games, so it is a first impression. Favourites and corrections improve it.

## Approvals given
- 2026-12-24: network access to Steam, CheapShark and Steam's image site while developing.
- 2026-12-24: the overall plan, including the deal score and recommendation formulas.
- 2026-12-24: milestone 1, and the Night nest visual direction.
- 2026-12-24: the repository made public by the owner, after replacing two game names in the tests.
- 2026-12-24: milestone 2; a past giveaway counts as $0; a "magpie" environment with ntfy.sh and discord.com.
- 2026-12-24: milestone 3. The app was installed on the owner's server and starts through systemd.
