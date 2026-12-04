-- 002 · Users (sign-in) and robot connection history.

CREATE TABLE users (
    id            serial PRIMARY KEY,
    username      text NOT NULL UNIQUE,
    password_hash text NOT NULL,             -- pbkdf2_sha256$iterations$salt$hash
    role          text NOT NULL CHECK (role IN ('admin', 'engineer', 'operator', 'viewer')),
    is_active     boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz
);

-- Every connect / disconnect / failure, who did it and what was found (channels, errors).
CREATE TABLE robot_connections (
    id          bigserial PRIMARY KEY,
    t           timestamptz NOT NULL DEFAULT now(),
    username    text,
    robot_id    text NOT NULL,
    model       text NOT NULL,
    controller  text NOT NULL,
    action      text NOT NULL CHECK (action IN ('connect', 'connected', 'disconnect', 'failed')),
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX robot_connections_t ON robot_connections (t DESC);
