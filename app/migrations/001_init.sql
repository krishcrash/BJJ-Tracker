-- Initial schema. One `node` table holds the whole position > sub-position > move tree.

CREATE TABLE node (
    id              INTEGER PRIMARY KEY,
    kind            TEXT NOT NULL CHECK (kind IN ('position','subposition','move')),
    parent_id       INTEGER REFERENCES node(id),
    name            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    gi_mode         TEXT NOT NULL DEFAULT 'both' CHECK (gi_mode IN ('both','gi','nogi')),
    starred         INTEGER NOT NULL DEFAULT 0,
    archived        INTEGER NOT NULL DEFAULT 0,
    merged_into_id  INTEGER REFERENCES node(id),
    is_starter      INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX node_parent ON node(parent_id);

-- "leads to" links between any two nodes
CREATE TABLE link (
    id          INTEGER PRIMARY KEY,
    from_node   INTEGER NOT NULL REFERENCES node(id),
    to_node     INTEGER NOT NULL REFERENCES node(id),
    note        TEXT NOT NULL DEFAULT '',
    starred     INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    UNIQUE (from_node, to_node)
);

CREATE TABLE session (
    id            INTEGER PRIMARY KEY,
    date          TEXT NOT NULL,              -- YYYY-MM-DD
    gi            TEXT NOT NULL CHECK (gi IN ('gi','nogi')),
    session_type  TEXT NOT NULL DEFAULT '',
    duration_min  INTEGER,
    notes         TEXT NOT NULL DEFAULT '',
    injury_note   TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX session_date ON session(date);

-- One thing drilled or one thing that happened in sparring.
CREATE TABLE item (
    id                   INTEGER PRIMARY KEY,
    session_id           INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
    part                 TEXT NOT NULL CHECK (part IN ('drill','spar')),
    sub                  INTEGER NOT NULL DEFAULT 0,   -- spar only: a submission (landed=good, conceded=bad)
    outcome              TEXT CHECK (outcome IN ('good','bad')),
    node_id              INTEGER REFERENCES node(id),  -- never required
    description          TEXT NOT NULL DEFAULT '',     -- in your own words
    struggle             TEXT NOT NULL DEFAULT '',     -- "struggled with..." even if it went well
    note                 TEXT NOT NULL DEFAULT '',
    side                 TEXT CHECK (side IN ('top','bottom')),
    goal                 TEXT CHECK (goal IN ('sweep','pass','escape','submit','takedown','retain')),
    opened_up            TEXT NOT NULL DEFAULT '',
    copied_from_item_id  INTEGER REFERENCES item(id) ON DELETE SET NULL,
    sort                 INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX item_session ON item(session_id);
CREATE INDEX item_node ON item(node_id);

CREATE TABLE sticking_point (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    node_id     INTEGER REFERENCES node(id),
    status      TEXT NOT NULL DEFAULT 'struggling' CHECK (status IN ('struggling','improving','solved')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE sp_occurrence (
    sticking_point_id  INTEGER NOT NULL REFERENCES sticking_point(id) ON DELETE CASCADE,
    item_id            INTEGER NOT NULL REFERENCES item(id) ON DELETE CASCADE,
    PRIMARY KEY (sticking_point_id, item_id)
);

CREATE TABLE sp_status_log (
    id                 INTEGER PRIMARY KEY,
    sticking_point_id  INTEGER NOT NULL REFERENCES sticking_point(id) ON DELETE CASCADE,
    status             TEXT NOT NULL,
    note               TEXT NOT NULL DEFAULT '',
    changed_at         TEXT NOT NULL
);

CREATE TABLE focus (
    id                 INTEGER PRIMARY KEY,
    sticking_point_id  INTEGER NOT NULL REFERENCES sticking_point(id) ON DELETE CASCADE,
    started_at         TEXT NOT NULL,
    ended_at           TEXT
);

CREATE TABLE focus_check (
    id          INTEGER PRIMARY KEY,
    session_id  INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
    focus_id    INTEGER NOT NULL REFERENCES focus(id) ON DELETE CASCADE,
    result      TEXT NOT NULL CHECK (result IN ('not_tried','tried','worked')),
    UNIQUE (session_id, focus_id)
);

CREATE TABLE coach_question (
    id           INTEGER PRIMARY KEY,
    node_id      INTEGER NOT NULL REFERENCES node(id),
    question     TEXT NOT NULL,
    answer       TEXT,
    asked_at     TEXT NOT NULL,
    answered_at  TEXT
);

CREATE TABLE setting (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
