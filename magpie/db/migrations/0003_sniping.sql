ALTER TABLE price_facts ADD COLUMN low_prev_minor INTEGER;  -- the record before this one, if we saw it fall
ALTER TABLE price_facts ADD COLUMN low_seen_at INTEGER;     -- when we first saw the current record

CREATE TABLE taste_sample (       -- ordinary Steam games, only to compare against
  app_id INTEGER PRIMARY KEY,
  tags TEXT NOT NULL,
  fetched_at INTEGER NOT NULL
);
CREATE TABLE taste_state (        -- worked out from the tables below, never edited
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  body TEXT NOT NULL,
  computed_at INTEGER NOT NULL
);
CREATE TABLE taste_corrections (  -- 1: I love this, 0: ignore it, -1: I avoid this
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL,
  opinion INTEGER NOT NULL CHECK (opinion IN (-1, 0, 1)),
  at INTEGER NOT NULL,
  PRIMARY KEY (user_id, tag_id)
);
CREATE TABLE favourites (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  at INTEGER NOT NULL,
  PRIMARY KEY (user_id, game_id)
);

CREATE TABLE deal_episodes (      -- one sale of one game, from its first alert until it is over
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  started_at INTEGER NOT NULL,
  ended_at INTEGER,
  minor INTEGER NOT NULL,         -- the lowest price already told
  currency TEXT NOT NULL,
  kinds TEXT NOT NULL
);
CREATE UNIQUE INDEX one_open_episode ON deal_episodes(user_id, game_id) WHERE ended_at IS NULL;
CREATE TABLE messages (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('single', 'group', 'digest')),
  body TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE deliveries (
  message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
  channel TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'ready' CHECK (state IN ('ready', 'sending', 'sent', 'unsure', 'failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  next_try INTEGER NOT NULL,
  error TEXT NOT NULL DEFAULT '',
  finished_at INTEGER,
  PRIMARY KEY (message_id, channel)
);
CREATE TABLE alerts (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  episode_id INTEGER NOT NULL REFERENCES deal_episodes(id) ON DELETE CASCADE,
  kinds TEXT NOT NULL,
  minor INTEGER NOT NULL,
  currency TEXT NOT NULL,
  urgent INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'told', 'only_here', 'dropped')),
  message_id INTEGER REFERENCES messages(id) ON DELETE SET NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX alerts_recent ON alerts(user_id, created_at);
