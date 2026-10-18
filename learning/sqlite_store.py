"""Lesson 4: the ShoppingStore contract implemented with local, durable SQL."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3

from shopping_core import Item


class SQLiteStore:
    def __init__(self, path: Path | str):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        schema = Path(__file__).with_name("04_schema.sql").read_text(encoding="utf-8")
        with self.connection() as connection:
            connection.executescript(schema)

    @contextmanager
    def connection(self):
        # Each operation creates its connection in the calling thread.
        # Explicit transaction mode avoids depending on sqlite3's legacy defaults.
        connection = sqlite3.connect(self.path, timeout=5, autocommit=False)
        connection.row_factory = sqlite3.Row
        try:
            # Commit on normal exit; roll back if the operation raises.
            with connection:
                yield connection
        finally:
            # A Connection context manager handles transactions, not connection closing.
            connection.close()

    def add(self, chat_id: int, names: list[str]) -> list[Item]:
        added = []
        with self.connection() as connection:
            for name in names:
                row = connection.execute(
                    "INSERT INTO items(chat_id, name) VALUES (?, ?) RETURNING id, name",
                    (chat_id, name),
                ).fetchone()
                added.append(Item(row["id"], row["name"]))
        return added

    def list(self, chat_id: int) -> list[Item]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT id, name FROM items WHERE chat_id = ? ORDER BY id",
                (chat_id,),
            ).fetchall()
            return [Item(row["id"], row["name"]) for row in rows]

    def remove(self, chat_id: int, item_id: int) -> Item | None:
        with self.connection() as connection:
            row = connection.execute(
                "DELETE FROM items WHERE chat_id = ? AND id = ? RETURNING id, name",
                (chat_id, item_id),
            ).fetchone()
            return Item(row["id"], row["name"]) if row else None
