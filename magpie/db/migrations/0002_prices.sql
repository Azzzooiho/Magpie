-- How exact release_date is: day, month, or year (also used for "unknown").
ALTER TABLE games ADD COLUMN release_precision TEXT NOT NULL DEFAULT 'year';

-- Every change is one row; nothing is written while a price stays the same.
-- offer: a price. ended: the store stopped listing it. unwatched: nobody checked for days.
CREATE TABLE price_changes (
  id INTEGER PRIMARY KEY,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  store TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('offer', 'ended', 'unwatched')),
  minor INTEGER,
  regular_minor INTEGER,
  currency TEXT NOT NULL,
  at INTEGER NOT NULL
);
CREATE INDEX price_changes_game ON price_changes(game_id, at);
CREATE TABLE price_state (
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  store TEXT NOT NULL,
  source TEXT NOT NULL,
  available INTEGER NOT NULL,
  minor INTEGER NOT NULL,
  regular_minor INTEGER,
  currency TEXT NOT NULL,
  link TEXT NOT NULL,
  ends_at INTEGER,
  since INTEGER NOT NULL,
  checked_at INTEGER NOT NULL,
  misses INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (game_id, store)
);
CREATE TABLE price_checks (
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  source TEXT NOT NULL,
  checked_at INTEGER NOT NULL,
  recheck INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (game_id, source)
);
CREATE TABLE price_facts (
  game_id INTEGER PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
  low_minor INTEGER,
  low_currency TEXT,
  low_at INTEGER,
  steam_key INTEGER,
  steam_key_checked_at INTEGER
);
CREATE TABLE watch_settings (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  target_minor INTEGER,
  target_currency TEXT,
  min_discount INTEGER,
  stores TEXT,
  priority INTEGER NOT NULL DEFAULT 2 CHECK (priority IN (1, 2, 3)),
  muted INTEGER NOT NULL DEFAULT 0,
  snoozed_minor INTEGER,
  PRIMARY KEY (user_id, game_id)
);
