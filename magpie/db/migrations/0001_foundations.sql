CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE TABLE login_attempts (
  id INTEGER PRIMARY KEY,
  address TEXT NOT NULL,
  at INTEGER NOT NULL
);
CREATE INDEX login_attempts_recent ON login_attempts(address, at);
CREATE TABLE settings (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  key TEXT NOT NULL,
  value TEXT NOT NULL,
  PRIMARY KEY (user_id, key)
);

CREATE TABLE games (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'unknown',
  kind_set_by_user INTEGER NOT NULL DEFAULT 0,
  edition TEXT NOT NULL DEFAULT '',
  release_state TEXT NOT NULL DEFAULT 'unknown',
  release_date INTEGER,
  is_free INTEGER,
  is_early_access INTEGER,
  is_adult INTEGER NOT NULL DEFAULT 0,
  developer TEXT NOT NULL DEFAULT '',
  publisher TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  cover TEXT NOT NULL DEFAULT '',
  linux INTEGER,
  deck_level INTEGER,
  player_modes TEXT NOT NULL DEFAULT '',
  parent_app TEXT,
  details_checked_at INTEGER,
  created_at INTEGER NOT NULL
);
CREATE TABLE external_ids (
  source TEXT NOT NULL,
  external_id TEXT NOT NULL,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  PRIMARY KEY (source, external_id)
);
CREATE INDEX external_ids_game ON external_ids(game_id);
CREATE TABLE tags (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL
);
CREATE TABLE game_tags (
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL,
  weight INTEGER NOT NULL,
  PRIMARY KEY (game_id, tag_id)
) WITHOUT ROWID;
CREATE TABLE reviews (
  game_id INTEGER PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
  percent_positive INTEGER NOT NULL,
  total INTEGER NOT NULL,
  checked_at INTEGER NOT NULL
);
CREATE TABLE match_issues (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  reason TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  resolved_at INTEGER,
  UNIQUE (user_id, game_id, reason)
);

CREATE TABLE library (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  source TEXT NOT NULL CHECK (source IN ('steam', 'manual')),
  minutes_total INTEGER,
  minutes_recent INTEGER,
  last_played INTEGER,
  added_at INTEGER NOT NULL,
  missing_since INTEGER,
  PRIMARY KEY (user_id, game_id, source)
);
CREATE TABLE watchlist (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  source TEXT NOT NULL CHECK (source IN ('steam', 'manual')),
  state TEXT NOT NULL DEFAULT 'watching' CHECK (state IN ('watching', 'owned', 'removed')),
  steam_priority INTEGER,
  added_at INTEGER NOT NULL,
  state_changed_at INTEGER NOT NULL,
  PRIMARY KEY (user_id, game_id, source)
);

CREATE TABLE jobs (
  name TEXT PRIMARY KEY,
  interval_seconds INTEGER NOT NULL,
  next_run INTEGER NOT NULL,
  running_since INTEGER,
  failures INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE job_runs (
  id INTEGER PRIMARY KEY,
  job TEXT NOT NULL,
  started_at INTEGER NOT NULL,
  finished_at INTEGER,
  outcome TEXT NOT NULL DEFAULT 'running',
  message_key TEXT NOT NULL DEFAULT '',
  message_args TEXT NOT NULL DEFAULT '{}',
  detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX job_runs_recent ON job_runs(job, started_at);
CREATE TABLE source_status (
  source TEXT PRIMARY KEY,
  last_ok INTEGER,
  last_error_at INTEGER,
  last_error TEXT NOT NULL DEFAULT '',
  blocked_until INTEGER
);
CREATE TABLE http_cache (
  key TEXT PRIMARY KEY,
  body TEXT NOT NULL,
  fetched_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
