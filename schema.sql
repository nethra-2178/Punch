-- Punch attendance schema (PostgreSQL / Supabase).
-- Safe to re-run: every object uses IF NOT EXISTS / OR REPLACE / DROP ... IF EXISTS.
-- All times are TIMESTAMPTZ (stored as UTC). Display conversion happens in the app.

CREATE TABLE IF NOT EXISTS users (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          text        NOT NULL CHECK (length(btrim(name)) > 0),
    email         text        NOT NULL UNIQUE CHECK (email = lower(email)),
    password_hash text        NOT NULL,
    role          text        NOT NULL DEFAULT 'employee' CHECK (role IN ('employee', 'admin')),
    department    text,
    active        boolean     NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- Audit trail for admin corrections of missed punches. Each correction inserts exactly
-- one punch row that points back here (punches.correction_id).
CREATE TABLE IF NOT EXISTS corrections (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id     bigint      NOT NULL REFERENCES users(id),
    date        date        NOT NULL,                       -- Asia/Kolkata date of the corrected punch
    punch_type  text        NOT NULL CHECK (punch_type IN ('in', 'out', 'break_start', 'break_end')),
    punch_time  timestamptz NOT NULL,
    note        text        NOT NULL CHECK (length(btrim(note)) >= 3),  -- mandatory reason
    created_by  bigint      NOT NULL REFERENCES users(id),
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS corrections_user_date_idx ON corrections (user_id, date);

-- Append-only punch log.
CREATE TABLE IF NOT EXISTS punches (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id       bigint      NOT NULL REFERENCES users(id),
    punch_type    text        NOT NULL CHECK (punch_type IN ('in', 'out', 'break_start', 'break_end')),
    "timestamp"   timestamptz NOT NULL DEFAULT now(),
    correction_id bigint      UNIQUE REFERENCES corrections(id),   -- NULL for normal self punches
    created_at    timestamptz NOT NULL DEFAULT now()               -- when the row was written
);
CREATE INDEX IF NOT EXISTS punches_user_ts_idx ON punches (user_id, "timestamp");

-- Upgrade tables created by an earlier version of this schema: CREATE TABLE IF NOT EXISTS
-- leaves an existing table untouched, so add anything that may be missing. Adding a column
-- with a default does not UPDATE rows, so this is compatible with the append-only trigger.
ALTER TABLE users   ADD COLUMN IF NOT EXISTS created_at    timestamptz NOT NULL DEFAULT now();
ALTER TABLE users   ALTER COLUMN role SET DEFAULT 'employee';
ALTER TABLE punches ADD COLUMN IF NOT EXISTS correction_id bigint UNIQUE REFERENCES corrections(id);
ALTER TABLE punches ADD COLUMN IF NOT EXISTS created_at    timestamptz NOT NULL DEFAULT now();
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'users'::regclass AND conname = 'users_email_check') THEN
        ALTER TABLE users ADD CONSTRAINT users_email_check CHECK (email = lower(email));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'users'::regclass AND conname = 'users_name_check') THEN
        ALTER TABLE users ADD CONSTRAINT users_name_check CHECK (length(btrim(name)) > 0);
    END IF;
END
$$;

-- Enforce append-only at the database level.
CREATE OR REPLACE FUNCTION punches_append_only() RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    RAISE EXCEPTION 'punches is append-only: % is not allowed', TG_OP;
END;
$$;
DROP TRIGGER IF EXISTS punches_append_only_trg ON punches;
CREATE TRIGGER punches_append_only_trg
    BEFORE UPDATE OR DELETE ON punches
    FOR EACH ROW EXECUTE FUNCTION punches_append_only();

-- Failed login / sign-up attempts, used for rate limiting (no in-memory state on serverless).
CREATE TABLE IF NOT EXISTS login_attempts (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind         text        NOT NULL CHECK (kind IN ('login', 'signup')),
    email        text,
    ip           text        NOT NULL,
    attempted_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS login_attempts_ip_idx    ON login_attempts (kind, ip, attempted_at);
CREATE INDEX IF NOT EXISTS login_attempts_email_idx ON login_attempts (kind, email, attempted_at);

-- Row Level Security with no policies: the Supabase REST API (anon/authenticated roles)
-- sees nothing. The Flask backend connects as the database owner and is unaffected.
ALTER TABLE users          ENABLE ROW LEVEL SECURITY;
ALTER TABLE corrections    ENABLE ROW LEVEL SECURITY;
ALTER TABLE punches        ENABLE ROW LEVEL SECURITY;
ALTER TABLE login_attempts ENABLE ROW LEVEL SECURITY;

-- Defence in depth on Supabase: remove API-role grants entirely (skipped on plain Postgres).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON users, corrections, punches, login_attempts FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON users, corrections, punches, login_attempts FROM authenticated;
    END IF;
END
$$;
