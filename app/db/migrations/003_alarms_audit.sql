-- 003 · Alarm manual (cause and remedy per alarm code) and the audit log.

-- One row per alarm code, loaded from the maintenance manual by tools/import_alarm_manual.py.
-- simple_* is the plain-language version written by the local AI model from this row only (cached, can be redone).
CREATE TABLE alarm_codes (
    code         text PRIMARY KEY,                       -- e.g. SRVO-062
    facility     text NOT NULL,                          -- SRVO, INTP, MOTN, ...
    number       integer NOT NULL,
    title        text NOT NULL,
    explanation  text NOT NULL DEFAULT '',               -- cause, as written in the manual
    actions      jsonb NOT NULL DEFAULT '[]'::jsonb,     -- remedy steps in the manual's order
    notes        jsonb NOT NULL DEFAULT '[]'::jsonb,     -- WARNING / CAUTION / "before action n" notes
    see_also     text[] NOT NULL DEFAULT '{}',
    related      text[] NOT NULL DEFAULT '{}',           -- codes described in the same entry
    document     text NOT NULL,
    page         integer,                                -- PDF page
    origin       text NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'admin')),
    simple_text  text,
    simple_model text,
    simple_at    timestamptz,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    updated_by   text
);
CREATE INDEX alarm_codes_facility ON alarm_codes (facility, number);

-- Who did what in the application (sign-in, users, manual changes). Robot connections and robot alarms have their own
-- tables (robot_connections, events); the audit page shows all three together.
CREATE TABLE audit_log (
    id        bigserial PRIMARY KEY,
    t         timestamptz NOT NULL DEFAULT now(),
    actor     text,                                      -- username, or NULL for the system
    action    text NOT NULL,                             -- sign_in, sign_in_failed, user_created, role_changed, ...
    target    text,                                      -- user name, alarm code, ...
    detail    jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX audit_log_t ON audit_log (t DESC);

-- Append-only: rows cannot be changed, and deleted only by an explicit purge (SET twin.audit_purge = 'on').
CREATE FUNCTION audit_log_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND current_setting('twin.audit_purge', true) = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_log is append-only (%)', TG_OP;
END $$;
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_guard();
