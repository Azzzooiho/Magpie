# Deal score

Approved with the plan on 2026-12-24. Built in `magpie/core/deal_score.py`; every example below is a test.

**1. Honest regular price.** Use the lower of the store's claimed regular price and the regular price
that applied for most of the last 90 days. This handles both inflated prices and permanent cuts.

**2. Three parts, each 0 to 100**

| Part | Weight | Calculation |
|---|---|---|
| Closeness to the low | 45 | 100 at or below the low, 0 at the regular price, straight line between |
| Discount | 25 | 100 at 75% off or more, in proportion below that |
| Your target | 30 | 100 at or below target, 0 at 1.5 times target. Only if you set one |

A missing part is left out and the others share its weight; the explanation says so. A low
recorded only by Magpie counts after 30 days, then gains weight until day 180.

**3. Taste.** Multiply by `0.3 + 0.7 × min(1, fit / 70)`. Games you wishlisted or added count as at
least 70, because you already said you want them. Unknown taste uses 0.85 and says so.

**4. Limits.** Fit below 30 can't exceed 34. Without a known all-time low or 90 days of watching, the
maximum is 79 unless your own target is reached.

**Words:** 80+ Grab it · 60–79 Good price · 35–59 Wait · below 35 Skip

**Worked examples** (no target set; fit 90 unless noted)

| Case | Regular | Low | Now | Low part | Discount part | Score |
|---|---|---|---|---|---|---|
| New low | $39.99 | $15.99 | $13.99 | 100 | 86.7 | **95 Grab it** |
| Matched low | $29.99 | $14.99 | $14.99 | 100 | 66.7 | **88 Grab it** |
| Average sale | $29.99 | $8.99 | $19.99 | 47.6 | 44.5 | **46 Wait** |
| Fake "70% off $59.99", usually $19.99 | $19.99 | $9.99 | $17.99 | 20.0 | 13.3 | **18 Skip** |
| No history | $24.99 | unknown | $12.49 | left out | 66.7 | **67 Good price** |
| Permanent cut from $39.99 | $19.99 | $7.99 | $9.99 | 83.3 | 66.7 | **77 Good price** |
| 90% off, fit 20 | $39.99 | $3.99 | $3.99 | 100 | 100 | **34 Skip** |
| Once given away free | $24.99 | $0.00 | $8.16 | 67.3 | 89.8 | **75 Good price** |

Average sale in full: (45 × 47.6 + 25 × 44.5) ÷ 70 = 46.5, times 1.0 for taste, shown as 46
(46.49 before rounding). A past giveaway counts as a low of $0 (owner's choice, 2026-12-24).

**Alert defaults:** target is 50% off the regular price, marked as Magpie's suggestion and not used in
the score. Checks every 6 hours. Quiet 22:00–08:00. At most 5 alerts a day, the rest in one digest.
More than 5 new deals in one check become one grouped message.


## What gets its own alert

- Free to keep, your own target reached, a score of 80 or more, or a game you gave high priority.
- Everything else (Magpie's suggested target, smaller lows, low priority games) goes in the daily digest at
  18:00, unless the sale ends before then.
- "Smallest discount" applies to lows and suggested targets. Your own target and free games ignore it.

## When the same deal may be told again

- Its price falls at least 5% below the price you were told, or reaches your own target for the first time.
- The sale ended (price up 10% or gone from the store in two checks) and came back.

## Worked steps for every example

| Case | Sum before taste |
|---|---|
| New low | (45 × 100 + 25 × 86.7) ÷ 70 = 95.2 |
| Matched low | (45 × 100 + 25 × 66.7) ÷ 70 = 88.1 |
| Average sale | (45 × 47.6 + 25 × 44.5) ÷ 70 = 46.5 |
| Fake discount | (45 × 20.0 + 25 × 13.3) ÷ 70 = 17.6 |
| No history | only the discount part counts = 66.7 |
| Permanent cut | (45 × 83.3 + 25 × 66.7) ÷ 70 = 77.4 |
| Poor taste match | (45 × 100 + 25 × 100) ÷ 70 = 100, × 0.5 = 50, limited to 34 |

Scores are rounded to the nearest whole number at the very end.
