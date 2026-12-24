# The budget

The code is in `magpie/core/budget.py`, the examples are in `tests/test_budget.py`.

- **A budget applies from the month you set it.** Earlier months keep the one they had. What's left over doesn't
  carry over. Months follow the server's clock.
- **What's left** = the budget minus this month's purchases. It can go below zero; nothing is blocked.
- **Purchases in another currency** are listed but never converted or subtracted.
- **Logging a purchase** also moves the game to your games, which stops its alerts. Undo reverses exactly that,
  and never removes a game that was already yours. Pressing the button twice counts once.

## Best use of my budget

1. Take every deal scoring 60 or more ("Good price"): watched games that aren't muted or snoozed, and today's picks.
   Free games and prices too old to trust are left out.
2. Give each a value: (score - 59) times 3 for high priority, 2 for normal, 1 for low priority and for picks.
3. Find the set with the highest total value that fits what's left, with at most five games. This is exact: every
   combination is covered. If two sets are worth the same, the cheaper one wins.

**Example** with $30 left:

| Deal | Price | Score | Priority | Value |
|---|---|---|---|---|
| A | $10.00 | 95 | Normal | 36 x 2 = 72 |
| B | $25.00 | 95 | High | 36 x 3 = 108 |
| C | $8.00 | 80 | Normal | 21 x 2 = 42 |
| D | $12.00 | 70 | Normal | 11 x 2 = 22 |

A + C + D costs exactly $30.00 and is worth 136, which beats B alone at 108. So A, C and D.

Prices are before sales tax, so the real total can be a little higher. Log what you really paid.

## "You already own games like this"

Shown when at least three games in your library are much like this one (their tags match by 0.5 or more on a scale
of 0 to 1) and were played for under 30 minutes. Games with unknown playtime don't count. It's only a remark: it
changes no score and blocks nothing.
