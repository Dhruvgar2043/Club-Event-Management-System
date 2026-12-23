CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password TEXT NOT NULL,
    admin INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    announcements INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY,
    member INTEGER NOT NULL REFERENCES members,
    expires INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS links (
    digest TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    expires INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    venue TEXT NOT NULL,
    starts INTEGER NOT NULL,
    capacity INTEGER NOT NULL CHECK(capacity > 0),
    cancelled INTEGER NOT NULL DEFAULT 0,
    announced INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS schedule ON events(starts);

CREATE TABLE IF NOT EXISTS registrations (
    event INTEGER NOT NULL REFERENCES events,
    member INTEGER NOT NULL REFERENCES members,
    attended INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(event, member)
);

CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY,
    event INTEGER REFERENCES events,
    note TEXT NOT NULL,
    cents INTEGER NOT NULL CHECK(cents != 0),
    author INTEGER NOT NULL REFERENCES members,
    added TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS by_event ON ledger(event);

CREATE TABLE IF NOT EXISTS mail (
    id INTEGER PRIMARY KEY,
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    expires INTEGER
);

CREATE TABLE IF NOT EXISTS attempts (client TEXT, at INTEGER);
CREATE INDEX IF NOT EXISTS recent ON attempts(at);

-- A separate table lets existing calendars upgrade without rebuilding events.
CREATE TABLE IF NOT EXISTS event_hosts (
    event INTEGER PRIMARY KEY REFERENCES events,
    member INTEGER NOT NULL REFERENCES members
);
CREATE VIEW IF NOT EXISTS hosted_events AS
    SELECT e.*, m.id AS host_id, m.name AS host_name
    FROM events e
    LEFT JOIN event_hosts h ON h.event=e.id
    LEFT JOIN members m ON m.id=h.member AND m.active=1 AND m.admin=1;

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    sender INTEGER REFERENCES members,
    audience TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    event INTEGER REFERENCES events,
    created INTEGER NOT NULL DEFAULT (unixepoch())
);
CREATE INDEX IF NOT EXISTS sent_messages ON messages(sender, id DESC);

CREATE TABLE IF NOT EXISTS inbox (
    member INTEGER NOT NULL REFERENCES members,
    message INTEGER NOT NULL REFERENCES messages,
    seen INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(member, message)
);
CREATE INDEX IF NOT EXISTS unread ON inbox(member) WHERE seen=0;
