CREATE TABLE pilot_recovery_codes (
    username TEXT PRIMARY KEY REFERENCES pilot_users(username) ON DELETE CASCADE,
    code_hash TEXT NOT NULL
);
