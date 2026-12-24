# Recommendations

Approved with the plan on 2026-12-24. Taste is in `magpie/core/taste.py`, the picks in `magpie/core/picks.py`.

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

**Details settled while building**
- A safe pick needs fit 60+ and 500 reviews. With a mood or filter on, you simply get the ten best matches.
- Near-duplicates: above 70% alike to a game already chosen, a pick loses up to 25 points.
- A free game's price counts as 50, like an unknown one, so being free isn't an advantage by itself.
- **Advice:** "Buy now" when the deal score says Grab it or Good price, "Skip for now" when the ranking is
  below 55, otherwise "Wait for a sale". The usual sale price is the middle of at least three Steam sales
  seen here. Without that, the lowest known price is shown and called what it is.
- **"Maybe not"** uses the first that applies: a tag you avoid, early access, no single-player, under 80%
  positive, difficult, a style that's new to you, over 10 years old, few reviews. If none does, it says so.
- "Interested" counts like three hours of play. "Kind of game" never lowers tags shared by games you love.
- A pick you ignore for a week makes room for another, and may come back after a month.

**Catalogue:** the best reviewed games overall, plus the best for each tag you love and each mood, refreshed
weekly. In practice about 11,000 games and 9 MB.

## Does it work?

Each well-played game is hidden in turn. The profile is rebuilt without it, and the ranking (without price) is
compared with simply listing the most reviewed games first. Run it yourself with `magpie test-picks`.
Measured on 2026-12-24 against about 11,000 games:

| | Hidden games | Middle place | In the top 10 | In the top 100 |
|---|---|---|---|---|
| Five invented players, by taste | 33 | **4** | **20** | **28** |
| Five invented players, by popularity | 33 | 181 | 1 | 14 |
| A real small library, by taste | 6 | **95** | 0 | 3 |
| A real small library, by popularity | 6 | 107 | 0 | 2 |

The invented players each have a clear taste (farming, factories, stories, roguelikes, big RPGs), which flatters
the method. The real library is small, mixed and made of very popular games, which flatters popularity. Taste
won 32 of 33 and 4 of 6. So: clearly better for a clear taste, only a little better for that small library.

**Where prices come from:** the catalogue uses Steam's prices. CheapShark forbids building a big
catalogue from its data, so it is only asked about watched games and the picks being shown.
