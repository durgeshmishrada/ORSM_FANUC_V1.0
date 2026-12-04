-- 001 · Initial schema for the OMINISIGHT FANUC twin (plain PostgreSQL 16, no extensions).
-- Raw samples are partitioned by day so retention is a cheap DROP of old partitions.
-- All timestamps are gateway time, UTC (timestamptz).

CREATE TABLE robots (
    robot_id    text PRIMARY KEY,
    model       text NOT NULL,
    name        text NOT NULL,
    controller  text,                       -- IP / host of the controller (NULL for simulator)
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Full-rate motion and state samples (one row per gateway sample).
CREATE TABLE samples (
    t           timestamptz NOT NULL,
    robot_id    text NOT NULL,
    source      text NOT NULL CHECK (source IN ('live', 'roboguide', 'simulated', 'replay')),
    q           real[] NOT NULL,            -- J1..J6, deg, controller (teach-pendant) terms
    qd          real[],                     -- joint speed, deg/s (derived)
    tcp         real[],                     -- X Y Z (mm) W P R (deg), FANUC world frame
    tcp_speed   real,                       -- mm/s (derived)
    override    smallint,                   -- %
    mode        text,                       -- AUTO / T1 / T2
    status      text,                       -- running / paused / aborted / idle / alarm
    program     text,
    line        integer,
    dio         bigint                      -- bit set of the monitored DI/DO/UO (see signal map)
) PARTITION BY RANGE (t);
CREATE INDEX samples_robot_t ON samples (robot_id, t);

-- One row per robot per second: what the history charts and analytics read.
CREATE TABLE samples_1s (
    t           timestamptz NOT NULL,       -- start of the second
    robot_id    text NOT NULL,
    source      text NOT NULL,
    n           integer NOT NULL,           -- samples aggregated
    q           real[] NOT NULL,            -- last value in the second
    qd_max      real[],                     -- max |joint speed| in the second
    tcp         real[],
    tcp_speed_avg real,
    tcp_speed_max real,
    status      text,
    program     text,
    PRIMARY KEY (robot_id, t)
);

-- Discrete events: alarms, cycles, I/O changes, program/mode changes, backups.
CREATE TABLE events (
    id          bigserial PRIMARY KEY,
    t           timestamptz NOT NULL,
    robot_id    text NOT NULL,
    source      text NOT NULL,
    type        text NOT NULL,
    code        text,                       -- e.g. alarm code SRVO-050, signal name DO[1]
    message     text,
    data        jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX events_robot_t ON events (robot_id, t);
CREATE INDEX events_type_t ON events (type, t);

-- How well the data path itself works (achieved rate, jitter, missed polls, DB backlog).
CREATE TABLE gateway_health (
    t           timestamptz NOT NULL,
    robot_id    text NOT NULL,
    source      text NOT NULL,
    channel     text NOT NULL,
    rate_hz     real,
    jitter_ms   real,
    missed      integer,
    backlog     integer,
    dropped     integer,
    PRIMARY KEY (robot_id, channel, t)
);
