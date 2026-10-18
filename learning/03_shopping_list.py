"""Lesson 3: start the HTTP adapter with an in-memory store."""

from shopping_core import InMemoryStore, ShoppingBot
from webhook_server import ShoppingServer


if __name__ == "__main__":
    server = ShoppingServer(("127.0.0.1", 8081), ShoppingBot(InMemoryStore()))
    print("Shopping-list lesson: http://127.0.0.1:8081/webhook", flush=True)
    print("State lives in this process. Ctrl+C stops the server and discards the lists.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
