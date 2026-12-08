CREATE TABLE pilot_users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    window_started TIMESTAMPTZ NOT NULL DEFAULT now()
);
