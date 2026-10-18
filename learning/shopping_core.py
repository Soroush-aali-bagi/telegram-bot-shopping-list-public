"""Lesson 3: domain state and Telegram routing, independent of HTTP and hosting."""

from dataclasses import dataclass
import re
from threading import Lock
from typing import Protocol


@dataclass(frozen=True)
class Item:
    id: int
    name: str


class ShoppingStore(Protocol):
    def add(self, chat_id: int, names: list[str]) -> list[Item]: ...
    def list(self, chat_id: int) -> list[Item]: ...
    def remove(self, chat_id: int, item_id: int) -> Item | None: ...


class InMemoryStore:
    def __init__(self):
        self._items: dict[int, dict[int, Item]] = {}
        self._next_id = 1
        self._lock = Lock()

    def add(self, chat_id: int, names: list[str]) -> list[Item]:
        with self._lock:
            items = self._items.setdefault(chat_id, {})
            added = []
            for name in names:
                item = Item(self._next_id, name)
                self._next_id += 1
                items[item.id] = item
                added.append(item)
            return added

    def list(self, chat_id: int) -> list[Item]:
        with self._lock:
            return list(self._items.get(chat_id, {}).values())

    def remove(self, chat_id: int, item_id: int) -> Item | None:
        with self._lock:
            return self._items.get(chat_id, {}).pop(item_id, None)


class ShoppingBot:
    def __init__(self, store: ShoppingStore):
        self.store = store

    def handle(self, update: dict) -> dict | None:
        message = update.get("message")
        if not isinstance(message, dict):
            return None
        chat = message.get("chat", {})
        sender = message.get("from", {})
        text = message.get("text")
        chat_id = chat.get("id")
        if (chat.get("type") != "private" or type(chat_id) is not int
                or sender.get("id") != chat_id):
            return None
        if not isinstance(text, str) or not text.strip():
            return None

        text = text.strip()
        command, arguments = None, text
        if text.startswith("/"):
            parts = text.split(maxsplit=1)
            command = parts[0].split("@", 1)[0].lower()
            arguments = parts[1] if len(parts) == 2 else ""

        if command in ("/start", "/help"):
            reply = "Send items or /add milk, eggs. Use /list and /done ITEM_ID."
        elif command == "/list":
            items = self.store.list(chat_id)
            reply = ("Shopping list:\n" + "\n".join(f"{item.id}. {item.name}" for item in items)
                     if items else "Your shopping list is empty.")
        elif command == "/done":
            try:
                item_id = int(arguments)
                if item_id <= 0:
                    raise ValueError("Invalid item ID")
            except ValueError:
                reply = "Use /done ITEM_ID, for example /done 1."
            else:
                item = self.store.remove(chat_id, item_id)
                reply = f"Bought and removed: {item.name}" if item else "Item not found in your list."
        elif command in (None, "/add"):
            names = [part.strip() for part in re.split(r"[,\n]+", arguments) if part.strip()]
            if not names or len(names) > 20 or any(len(name) > 160 for name in names):
                reply = "Send 1–20 items, up to 160 characters each, separated by commas or new lines."
            else:
                items = self.store.add(chat_id, names)
                reply = "Added:\n" + "\n".join(f"{item.id}. {item.name}" for item in items)
        else:
            reply = "Unknown command. Use /add, /list, or /done."

        return {"method": "sendMessage", "chat_id": chat_id, "text": reply}
