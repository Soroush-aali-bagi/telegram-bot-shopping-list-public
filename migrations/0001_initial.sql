CREATE TABLE items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 160),
    source_update INTEGER NOT NULL,
    source_index INTEGER NOT NULL,
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    completed_at INTEGER,
    UNIQUE (chat_id, source_update, source_index)
);
CREATE INDEX items_active ON items(chat_id, completed_at, id);
CREATE INDEX items_cleanup ON items(completed_at) WHERE completed_at IS NOT NULL;

CREATE TABLE delivered_updates (
    update_id INTEGER PRIMARY KEY,
    delivered_at INTEGER NOT NULL DEFAULT (unixepoch())
);
CREATE INDEX delivered_cleanup ON delivered_updates(delivered_at);
