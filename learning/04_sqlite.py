"""Lesson 4: start the same bot and HTTP adapter with persistent SQLite storage."""

from pathlib import Path

from shopping_core import ShoppingBot
from sqlite_store import SQLiteStore
from webhook_server import ShoppingServer


if __name__ == "__main__":
    database_path = Path(__file__).resolve().parents[1] / ".cache" / "learning" / "shopping.sqlite3"
    server = ShoppingServer(("127.0.0.1", 8082), ShoppingBot(SQLiteStore(database_path)))
    print("SQLite lesson: http://127.0.0.1:8082/webhook", flush=True)
    print(f"Persistent local database: {database_path}", flush=True)
    print("Restart this server and use /list to see persisted items.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
