CREATE TABLE IF NOT EXISTS skills (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  path TEXT NOT NULL UNIQUE,
  root TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  tree_hash TEXT NOT NULL,
  norm_hash TEXT NOT NULL,
  tokens_est INTEGER NOT NULL,
  desc_tokens_est INTEGER NOT NULL,
  meta_source TEXT,
  meta_version TEXT,
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS candidates (
  id INTEGER PRIMARY KEY,
  category TEXT NOT NULL,
  name TEXT NOT NULL,
  source_url TEXT NOT NULL UNIQUE,
  raw_url TEXT,
  stars INTEGER,
  installs INTEGER,
  pushed_at TEXT,
  license TEXT,
  content_hash TEXT,
  norm_hash TEXT,
  fetched_at TEXT NOT NULL,
  rubric_json TEXT,
  static_score REAL,
  blocked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS provenance (
  id INTEGER PRIMARY KEY,
  skill_id INTEGER NOT NULL REFERENCES skills(id),
  source_url TEXT NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('lock','metadata','exact','fuzzy','user')),
  similarity REAL NOT NULL,
  confirmed INTEGER NOT NULL DEFAULT 0,
  confirmed_at TEXT,
  content_hash_at_confirm TEXT,
  UNIQUE (skill_id, source_url)
);
CREATE TABLE IF NOT EXISTS usage (
  skill_name TEXT PRIMARY KEY,
  last_used TEXT,
  uses_90d INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS eval_runs (
  id INTEGER PRIMARY KEY,
  run_id TEXT NOT NULL,
  skill_ref TEXT NOT NULL,
  task_id TEXT NOT NULL,
  trial INTEGER NOT NULL,
  passed INTEGER NOT NULL,
  total INTEGER NOT NULL,
  failures_json TEXT NOT NULL,
  tokens INTEGER,
  seconds REAL,
  status TEXT NOT NULL,
  output_sha256 TEXT
);
CREATE TABLE IF NOT EXISTS plans (
  plan_id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  plan_json TEXT NOT NULL,
  applied_at TEXT
);
CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY,
  plan_id TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('quarantine','install')),
  skill_name TEXT NOT NULL,
  src_path TEXT NOT NULL,
  dst_path TEXT NOT NULL,
  tree_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  rolled_back_at TEXT
);
CREATE TABLE IF NOT EXISTS digest_state (
  key TEXT PRIMARY KEY,
  fingerprint TEXT NOT NULL,
  emitted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS consent (
  service TEXT PRIMARY KEY,
  granted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trusted (
  tree_hash TEXT PRIMARY KEY,
  source_url TEXT NOT NULL,
  commit_sha TEXT,
  skill_name TEXT NOT NULL,
  added_at TEXT NOT NULL
);

-- where each installed folder's skill came from, and its text when it was last looked at (digest.note_sources)
CREATE TABLE IF NOT EXISTS folder_sources (
  path TEXT PRIMARY KEY,
  note TEXT NOT NULL,
  text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS candidates_norm ON candidates(norm_hash);
