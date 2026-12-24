# Progress

**Status:** before planning. No application code yet.

## Done
- Read the ITAD and Steam docs and tested every call that works without a key (`docs/data-sources.md`).
- Tested a Steam Web API key: accepted by all five calls tried. The key is not stored here.

## Next
1. Get the Steam profile address and find out whether an ITAD key already exists.
2. Read the real library and wishlist once; make one real ITAD price call if there is a key.
3. Plan mode: architecture, schema, deal score, recommendations, milestones, risks, questions.

## Known problems
- The first Steam key was shared in a chat, so it should be replaced before Magpie goes live.
- ITAD has paused new API registrations (expected back Q1 2027). Without a key there are no
  multi-store prices and no historical lows.
- Discord and ntfy docs and calls are still to be checked.

## Approvals given
- 2026-12-24: allow the ITAD and Steam sites in the cloud development environment.
