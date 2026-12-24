# Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12-24 | No IsThereAnyDeal | New API keys are paused and the owner has none. Dropped entirely. |
| 2026-12-24 | CheapShark for other stores and all-time lows | No key, US dollars, matches by Steam app ID. Passed live tests. |
| 2026-12-24 | US prices in US dollars | Owner's choice. History can't be converted, so a change means starting again. |
| 2026-12-24 | Tailscale for access away from home | Owner's choice. Its addresses count as local. |
| 2026-12-24 | One process: web app plus one worker thread | Lowest memory. Schedules live in the database, so restarts lose nothing. |
| 2026-12-24 | Plain SQL and numbered migrations | Fewer parts and less memory than a database toolkit. |
| 2026-12-24 | Login built on Python's standard library (scrypt) | No extra dependency. Checks run one at a time because each needs 32 MB. |
| 2026-12-24 | Requests from other sites are refused by checking `Origin` | Simple, and covers every form at once. |
| 2026-12-24 | Public internet addresses are refused by default | "Local network only" holds even if the server has a public address. |
| 2026-12-24 | A drop of more than half (from 6+ games) pauses a sync and asks | More likely a Steam fault than a real clear-out. |
| 2026-12-24 | Games missing from Steam are marked, never deleted | A refund and a fault look the same. |
| 2026-12-24 | Steam's "some nudity" flag doesn't count as adult content | It covers mainstream games. "Adults only" and "frequent" do count. |
| 2026-12-24 | FastAPI's built-in usage reporting is switched off in code | No tracking, whatever the server's environment says. |
| 2026-12-24 | Each update installs beside the old version | A failed update can go back by itself, data included. |
| 2026-12-24 | Personal data stays out of the repo | Test samples and docs contain no real library, ID or key. |
| 2026-12-24 | Night nest is the visual direction | Owner's choice. |
| 2026-12-24 | Steam's own price beats CheapShark's copy of it | First-hand and with a sale end date. CheapShark's is used only if Steam has been silent for a day. |
| 2026-12-24 | A store must be missing from two checks before its offer ends | One odd reply shouldn't create a false "deal ended". |
| 2026-12-24 | Prices not confirmed for 3 days, or past their sale's end, don't count as today's best | Shown with their age instead of being trusted. |
| 2026-12-24 | Longer pauses in checking leave a hole in the chart | Nobody knows what the price was then. |
| 2026-12-24 | Steam prices count only for the game's own package | Bundles, sets and bigger editions must never pass for the game. |
| 2026-12-24 | A snooze ends when the price rises by 10% or falls at all | Small wobbles between stores are still the same sale. |
| 2026-12-24 | No voucher codes | Neither source provides them. |
| 2026-12-24 | Fonts are served by the app (SIL Open Font License) | The browser contacts nobody else. |
| 2026-12-24 | A past giveaway counts as a lowest price of $0 | Owner's choice. Such games rarely reach "Grab it". |
| 2026-12-24 | Alerts are worked out from saved prices after a full check, not store by store | Otherwise Steam's price and a better one a second later would be two alerts. A crash in between loses nothing: the next round finds the same deal. |
| 2026-12-24 | If it's unclear whether a message arrived, it is not sent again | "Never repeat" wins over "maybe missed". Recent alerts says so. |
| 2026-12-24 | A new low is claimed only if the record before it is known; otherwise "lowest price" | No guessing. |
| 2026-12-24 | "Not for me" on a tag puts such games below strangers; "I love this" counts like a loved game | What you say always beats what was worked out. |
| 2026-12-24 | Webhook and ntfy addresses live in .env like other keys | Whoever has them can post or read. They are never shown in the browser. |
| 2026-12-24 | A separate "magpie" development environment | Keeps its allowed sites off the owner's Default one. |
| 2026-12-24 | Default port 6247 (MAGP on a phone keypad); installs from before 0.3.1 keep 8420 | Moving a running server would break bookmarks and alert links, and make the older updater undo itself. |
| 2026-12-24 | Uninstalling keeps data unless you type DELETE | A mistake shouldn't cost your history. |
| 2026-12-24 | A find goes in the nest from "Good price" (60) up, at most six; each opens its game | The nest repeats the page's words and never adds a claim of its own. |
| 2026-12-24 | "Nothing worth buying" is said only if prices were checked within a day | Otherwise the home screen says it isn't sure. A sleeping bird is a claim too. |
| 2026-12-24 | The nest is ready-made SVG in the page, coloured by CSS | Nothing to compute on the phone, works in both themes, about 20 KB before compression. |
| 2026-12-24 | Light or dark is remembered per device, in a cookie | The phone and the PC can differ. It follows the device unless you choose. |
| 2026-12-24 | "Sync now" moved from Home to Games; Home shows it only when something is wrong | Home answers one question. |
| 2026-12-24 | The catalogue is Steam's best reviewed list, overall and per tag, never its popular lists | Popularity must not decide what can be recommended. |
| 2026-12-24 | "Taste" moved from the menu into "For you" | Five menu items fit on a phone, and the two belong together. |
| 2026-12-24 | Only picks shown in the last two days, 40 at most, get price checks from every store | Good API citizen; the rest use Steam's weekly catalogue price and say how old it is. |
| 2026-12-24 | "Not for me" hides the game at once and asks why afterwards | One tap is enough; the reason is optional. |
| 2026-12-24 | Money left over doesn't carry to the next month | The simplest rule to understand; easy to add later if wanted. |
| 2026-12-24 | "Best use of my budget" suggests five games at most | Without a limit it would fill up on cheap games nobody has time to play. |
| 2026-12-24 | Budget opens from Home, not from the menu | A sixth menu item doesn't fit on a phone. |
| 2026-12-24 | Logging a purchase moves the game to your games | One action instead of two, and its alerts stop at once. |
| 2026-12-24 | Keys typed in the browser are saved in `.env` on the server, and never shown again | One place for keys, no restart needed, and no terminal. A key is only kept if Steam accepts it. |
| 2026-12-24 | Setup suggests a random ntfy topic | Anyone who knows a topic can read it, so a guessable one would leak your alerts. |
| 2026-12-24 | The installer no longer asks for the Steam key | The guided setup asks for it, explains it and checks it. |
| 2026-12-24 | Accounts from before the guided setup count as set up | An update shouldn't send anyone back to the start. It can be opened from Settings. |
| 2026-12-24 | Health opens from Settings, and Home mentions it only when something needs a look | A sixth menu item doesn't fit on a phone, and good news needs no space. |
| 2026-12-24 | Updates follow the repository's default branch, whatever it is called | The project moved to `main` for its first release; servers installed earlier must keep updating. |
