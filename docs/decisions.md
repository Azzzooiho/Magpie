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
