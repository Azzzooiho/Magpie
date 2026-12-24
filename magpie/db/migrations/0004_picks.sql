CREATE TABLE catalogue (          -- well-reviewed Steam games to choose picks from; refreshed weekly
  app_id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  developer TEXT NOT NULL,
  publisher TEXT NOT NULL,
  series TEXT NOT NULL,
  description TEXT NOT NULL,
  cover TEXT NOT NULL,
  release_date INTEGER,
  is_free INTEGER NOT NULL,
  is_early_access INTEGER NOT NULL,
  is_adult INTEGER NOT NULL,
  vr_only INTEGER NOT NULL,
  controller INTEGER,             -- 2 full, 1 partial, 0 none listed
  linux INTEGER,
  deck_level INTEGER,
  player_modes TEXT NOT NULL,
  tags TEXT NOT NULL,
  review_percent INTEGER NOT NULL,
  review_total INTEGER NOT NULL,
  minor INTEGER,
  regular_minor INTEGER,
  currency TEXT NOT NULL,
  ends_at INTEGER,
  fetched_at INTEGER NOT NULL
);
CREATE TABLE catalogue_parts (    -- 0: the best reviewed games overall; otherwise one tag's best
  tag_id INTEGER PRIMARY KEY,
  fetched_at INTEGER NOT NULL
);
CREATE TABLE pick_fits (          -- worked out from taste and catalogue, never edited
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  app_id INTEGER NOT NULL,
  fit INTEGER NOT NULL,
  because TEXT NOT NULL,
  PRIMARY KEY (user_id, app_id)
) WITHOUT ROWID;
CREATE TABLE pick_state (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  marker TEXT NOT NULL
);
CREATE TABLE pick_seen (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  first_at INTEGER NOT NULL,
  last_at INTEGER NOT NULL,
  PRIMARY KEY (user_id, game_id)
);
CREATE TABLE feedback (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  answer TEXT NOT NULL CHECK (answer IN ('interested', 'not_for_me', 'played')),
  reason TEXT NOT NULL DEFAULT '' CHECK (reason IN ('', 'genre', 'look', 'price', 'difficulty')),
  at INTEGER NOT NULL,
  UNIQUE (user_id, game_id)
);
CREATE TABLE blocked_tags (       -- never recommend these at all
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL,
  at INTEGER NOT NULL,
  PRIMARY KEY (user_id, tag_id)
);
