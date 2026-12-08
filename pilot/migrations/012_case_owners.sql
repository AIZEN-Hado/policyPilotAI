CREATE TABLE case_owners (
    case_id UUID PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    owner TEXT NOT NULL
);
CREATE INDEX case_owners_owner ON case_owners(owner);
