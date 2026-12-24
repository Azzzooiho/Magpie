-- The amount that applies from this month on, until a later row. NULL: no budget any more.
CREATE TABLE budgets (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  month TEXT NOT NULL,              -- 2026-12
  minor INTEGER,
  currency TEXT NOT NULL,
  PRIMARY KEY (user_id, month)
) WITHOUT ROWID;
CREATE TABLE purchases (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER REFERENCES games(id) ON DELETE SET NULL,
  title TEXT NOT NULL,              -- kept even if the game is forgotten
  store TEXT NOT NULL DEFAULT '',
  minor INTEGER NOT NULL,
  currency TEXT NOT NULL,
  bought_at INTEGER NOT NULL,
  created_at INTEGER NOT NULL,
  moved INTEGER NOT NULL DEFAULT 0  -- 1: logging it put the game in the library, so undo takes it out
);
CREATE INDEX purchases_when ON purchases(user_id, bought_at);
