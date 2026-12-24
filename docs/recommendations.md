# Recommendations

Approved with the plan on 2026-12-24. The taste profile is built (`magpie/core/taste.py`); the picks come in milestone 5.

**Taste profile**
- Playtime counts as `log(1 + hours)`, so 63 hours weighs 3 times as much as 3 hours, not 21.
  Recent play counts up to twice as much as old play.
- Under 2 hours is weak evidence. Unplayed is no evidence. Playtests and tools are ignored.
- Each game is described by its Steam tags; rare tags say more than common ones like "Multiplayer".
- Fit is half match with your whole profile, half match with your two closest loved games. That keeps
  two very different favourite genres from blurring together. It is shown as a rank against about
  1,100 ordinary Steam games, taken evenly from A to Z and refreshed monthly, so it isn't a popularity list.
- "You usually drop…" needs at least three supporting games. Without them, Magpie says it doesn't know.
- With a small library, setup also asks for a few favourite games from anywhere.

**Ranking:** 60% fit + 25% reviews + 15% price
- Reviews are pulled towards 75% positive as if 200 average reviews were added, so 10 perfect reviews
  don't beat 10,000 great ones. 50% scores 0 and 95% scores 100.
- Price uses the deal score before taste, so taste isn't counted twice. Unknown price counts as 50.
- Example: fit 88, reviews 92% positive after adjustment (93.3), price 60 → 52.8 + 23.3 + 9.0 = **85**.

**The mix of 10:** 7 safe picks, 2 hidden gems (under 5,000 reviews, 85%+ positive, fit 75+) and 1
labelled wildcard (fit 30–55, very well reviewed). At most two per developer and one per series;
near-duplicates lose points. Popularity is never a factor.

**Feedback** is stored as events and the profile is recalculated from them, so undo is exact. "Not for
me" because of genre lowers those tags; look hides only that game; price offers to watch it instead;
difficulty lowers difficulty-related tags.

**Catalogue:** about 8,000 games found through your tags and general quality, refreshed slowly.
Expected size: about 30–50 MB.

**Test:** hide each well-played game in turn, see where it ranks, and compare with a plain
"most reviewed" list. With a small library the result is a hint, not proof.


**Where prices come from:** the catalogue uses Steam's prices. CheapShark forbids building a big
catalogue from its data, so it is only asked about watched games and the picks being shown.
