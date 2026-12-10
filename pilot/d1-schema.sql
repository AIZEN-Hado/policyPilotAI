CREATE TABLE IF NOT EXISTS workspace_version (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  version INTEGER NOT NULL
);
INSERT OR IGNORE INTO workspace_version VALUES (1, 0);

CREATE TABLE IF NOT EXISTS workspace_conflict (
  id INTEGER PRIMARY KEY CHECK (id = 1)
);

CREATE TABLE IF NOT EXISTS cases (
  id TEXT PRIMARY KEY NOT NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'draft' CHECK (state IN ('draft','queued','processing','ready','failed')),
  result TEXT,
  error TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00','now')),
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00','now'))
);
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY NOT NULL,
  case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
  filename TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('policy','schedule','endorsement','claim_form','bill','discharge','receipt','other')),
  sha256 TEXT NOT NULL,
  bytes INTEGER NOT NULL,
  pages TEXT,
  UNIQUE(case_id, sha256)
);
CREATE TABLE IF NOT EXISTS case_owners (
  case_id TEXT PRIMARY KEY NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
  owner TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS case_owners_owner ON case_owners(owner);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT REFERENCES cases(id) ON DELETE CASCADE,
  action TEXT NOT NULL,
  actor TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00','now')),
  review_revision TEXT
);
CREATE INDEX IF NOT EXISTS events_case ON events(case_id, id);
CREATE INDEX IF NOT EXISTS events_case_review_revision ON events(case_id, review_revision)
  WHERE review_revision IS NOT NULL;
CREATE TABLE IF NOT EXISTS storage_cleanup (
  document_id TEXT PRIMARY KEY NOT NULL,
  eligible_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00','now','+1 hour'))
);
CREATE INDEX IF NOT EXISTS storage_cleanup_eligible ON storage_cleanup(eligible_at);

CREATE TABLE IF NOT EXISTS pilot_sessions (
  token_hash TEXT PRIMARY KEY NOT NULL,
  username TEXT NOT NULL,
  credential_hash TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pilot_sessions_expiry ON pilot_sessions(expires_at);
CREATE TABLE IF NOT EXISTS pilot_login_guard (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  attempts INTEGER NOT NULL DEFAULT 0,
  window_started TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00','now'))
);
INSERT OR IGNORE INTO pilot_login_guard(id) VALUES (1);
CREATE TABLE IF NOT EXISTS pilot_users (
  username TEXT PRIMARY KEY NOT NULL,
  password_hash TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  window_started TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00','now'))
);
CREATE TABLE IF NOT EXISTS pilot_recovery_codes (
  username TEXT PRIMARY KEY NOT NULL REFERENCES pilot_users(username) ON DELETE CASCADE,
  code_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_control (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  enabled INTEGER NOT NULL,
  phase TEXT NOT NULL,
  generation INTEGER NOT NULL,
  started_at TEXT,
  warmup_job TEXT,
  model_revision TEXT,
  updated_at TEXT NOT NULL,
  ended_at TEXT
);
CREATE TABLE IF NOT EXISTS model_jobs (
  id TEXT PRIMARY KEY NOT NULL,
  provider_id TEXT,
  generation INTEGER NOT NULL,
  kind TEXT NOT NULL,
  case_id TEXT REFERENCES cases(id) ON DELETE SET NULL,
  snapshot TEXT,
  payload TEXT NOT NULL,
  state TEXT NOT NULL,
  result TEXT,
  created_at TEXT NOT NULL,
  reserved_compute_usd TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS case_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
  question TEXT NOT NULL,
  snapshot TEXT NOT NULL,
  response TEXT,
  state TEXT NOT NULL,
  job_id TEXT REFERENCES model_jobs(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS case_messages_case ON case_messages(case_id, id);
CREATE TABLE IF NOT EXISTS inference_allowance (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  compute_reservation_limit_usd TEXT NOT NULL,
  compute_reserved_usd TEXT NOT NULL,
  approved_total_usd TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_snapshots (
  case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
  evidence_revision TEXT NOT NULL,
  result TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00','now')),
  PRIMARY KEY (case_id, evidence_revision)
);
CREATE TABLE IF NOT EXISTS review_corrections (
  id TEXT PRIMARY KEY NOT NULL,
  case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
  evidence_revision TEXT NOT NULL,
  review_revision TEXT NOT NULL,
  field TEXT NOT NULL,
  value TEXT NOT NULL,
  reason TEXT NOT NULL,
  document_id TEXT NOT NULL,
  page INTEGER NOT NULL,
  start_offset INTEGER NOT NULL,
  end_offset INTEGER NOT NULL,
  source_text TEXT NOT NULL,
  source TEXT NOT NULL CHECK (source IN ('rules','neural')),
  outcome TEXT NOT NULL CHECK (outcome IN ('accepted','corrected','no_prediction')),
  previous_suggestions TEXT NOT NULL,
  actor TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00','now')),
  FOREIGN KEY (case_id,evidence_revision) REFERENCES review_snapshots(case_id,evidence_revision) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS review_corrections_case ON review_corrections(case_id,created_at);
