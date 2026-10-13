"""Telegram behavior and SQL, independent of the Cloudflare runtime."""

import re

PAGE_SIZE = 10
MAX_NAME = 160
MAX_ADD = 20
HELP = (
    "🛒 Your shopping list\n\n"
    "Send an item whenever you remember it: milk\n"
    "Add several with commas or new lines: milk, eggs, bread\n\n"
    "/list — see your list when shopping\n"
    "Tap an item to mark it bought and remove it. Tap Undo to bring it back.\n"
    "/add — add items (ordinary messages work too)\n"
    "/help — show these instructions\n\n"
    "Your list is private to this conversation."
)


def parse_items(text):
    names = [part.strip() for part in re.split(r"[,\n]+", text) if part.strip()]
    if not names:
        raise ValueError("Send an item, such as milk, or several: milk, eggs, bread.")
    if len(names) > MAX_ADD:
        raise ValueError(f"Please send up to {MAX_ADD} items at a time.")
    if any(len(name) > MAX_NAME for name in names):
        raise ValueError(f"Please keep each item under {MAX_NAME + 1} characters.")
    # Avoid invisible control characters in buttons and messages.
    return ["".join(c for c in name if c.isprintable()).strip() for name in names]


class Store:
    def __init__(self, db):
        self.db = db

    async def delivered(self, update_id):
        return bool(await self.db.query(
            "SELECT update_id FROM delivered_updates WHERE update_id = ?", update_id
        ))

    async def mark_delivered(self, update_id):
        await self.db.query(
            "INSERT OR IGNORE INTO delivered_updates(update_id) VALUES (?)", update_id
        )

    async def add(self, chat_id, update_id, names):
        await self.db.batch([
            ("INSERT OR IGNORE INTO items(chat_id, name, source_update, source_index) "
             "VALUES (?, ?, ?, ?)", (chat_id, name, update_id, index))
            for index, name in enumerate(names)
        ])

    async def page(self, chat_id, page):
        rows = await self.db.query(
            "SELECT count(*) AS total FROM items WHERE chat_id = ? AND completed_at IS NULL",
            chat_id,
        )
        total = rows[0]["total"]
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        page = max(0, min(page, pages - 1))
        items = await self.db.query(
            "SELECT id, name FROM items WHERE chat_id = ? AND completed_at IS NULL "
            "ORDER BY id LIMIT ? OFFSET ?", chat_id, PAGE_SIZE, page * PAGE_SIZE
        )
        return items, total, page, pages

    async def complete(self, chat_id, item_id):
        # A repeated tap never toggles an item back into the list.
        return await self.db.query(
            "UPDATE items SET completed_at = coalesce(completed_at, unixepoch()) "
            "WHERE chat_id = ? AND id = ? RETURNING id, name", chat_id, item_id
        )

    async def undo(self, chat_id, item_id):
        return await self.db.query(
            "UPDATE items SET completed_at = NULL WHERE chat_id = ? AND id = ? "
            "RETURNING id, name", chat_id, item_id
        )

    async def cleanup(self):
        await self.db.batch([
            ("DELETE FROM delivered_updates WHERE delivered_at < unixepoch() - 604800", ()),
            ("DELETE FROM items WHERE completed_at < unixepoch() - 604800", ()),
        ])


class Bot:
    def __init__(self, store, telegram, allowed_user_ids=""):
        self.store = store
        self.telegram = telegram
        self.allowed = {int(value.strip()) for value in allowed_user_ids.split(",") if value.strip()}

    async def send(self, chat_id, text, **extra):
        return await self.telegram.call("sendMessage", {"chat_id": chat_id, "text": text, **extra})

    async def show_list(self, chat_id, page=0, message_id=None, undo_id=None, notice=None):
        items, total, page, pages = await self.store.page(chat_id, page)
        lines = [f"🛒 Shopping list · {total} item{'s' if total != 1 else ''}"]
        if notice:
            lines.extend(["", notice])
        if items:
            lines.extend(["", "Tap an item below when you buy it."])
            lines.extend(f"{page * PAGE_SIZE + index + 1}. {item['name']}" for index, item in enumerate(items))
        else:
            lines.extend(["", "All done! Send a message to add your next item."])
        if pages > 1:
            lines.extend(["", f"Page {page + 1} of {pages}"])
        keyboard = [[{"text": f"✓ {item['name']}", "callback_data": f"done:{item['id']}:{page}"}]
                    for item in items]
        navigation = []
        if page:
            navigation.append({"text": "← Previous", "callback_data": f"page:{page - 1}"})
        if page + 1 < pages:
            navigation.append({"text": "Next →", "callback_data": f"page:{page + 1}"})
        if navigation:
            keyboard.append(navigation)
        if undo_id is not None:
            keyboard.append([{"text": "↩ Undo last removal", "callback_data": f"undo:{undo_id}:{page}"}])
        keyboard.append([{"text": "🔄 Refresh list", "callback_data": f"page:{page}"}])
        payload = {"chat_id": chat_id, "text": "\n".join(lines), "reply_markup": {"inline_keyboard": keyboard}}
        if message_id is not None:
            payload["message_id"] = message_id
            await self.telegram.call("editMessageText", payload)
        else:
            await self.telegram.call("sendMessage", payload)

    async def handle(self, update):
        update_id = update["update_id"]
        if await self.store.delivered(update_id):
            return
        callback = update.get("callback_query")
        message = callback.get("message", {}) if callback else update.get("message", {})
        sender = callback.get("from", {}) if callback else message.get("from", {})
        chat = message.get("chat", {})
        chat_id = chat.get("id")
        # Only the owner can read or change a private list, including via stale buttons.
        authorized = (chat.get("type") == "private" and chat_id == sender.get("id")
                      and (not self.allowed or sender.get("id") in self.allowed))
        if not authorized:
            if callback:
                await self.telegram.call("answerCallbackQuery", {
                    "callback_query_id": callback["id"], "text": "Please use your private chat with this bot."
                })
            elif chat_id is not None:
                await self.send(chat_id, "Please use your private chat with this bot.")
        elif callback:
            await self.handle_callback(chat_id, callback)
        else:
            await self.handle_message(chat_id, update_id, message)
        await self.store.mark_delivered(update_id)

    async def handle_message(self, chat_id, update_id, message):
        text = message.get("text")
        if not text:
            await self.send(chat_id, "Send your items as text, for example: milk, eggs, bread.")
            return
        text = text.strip()
        command = None
        if text.startswith("/"):
            parts = text.split(maxsplit=1)
            command = parts[0].split("@", 1)[0].lower()
            text = parts[1] if len(parts) == 2 else ""
        if command in ("/start", "/help"):
            await self.send(chat_id, HELP, reply_markup={
                "keyboard": [[{"text": "🛒 Show my list"}]], "resize_keyboard": True,
                "is_persistent": True,
            })
            await self.show_list(chat_id)
        elif command == "/list" or text == "🛒 Show my list":
            await self.show_list(chat_id)
        elif command not in (None, "/add"):
            await self.send(chat_id, "Use /list to see your items, or simply send an item to add it.")
        else:
            try:
                names = parse_items(text)
                if any(not name for name in names):
                    raise ValueError("Please send visible text for each item.")
            except ValueError as error:
                await self.send(chat_id, str(error))
                return
            await self.store.add(chat_id, update_id, names)
            confirmation = f"Added {len(names)} item{'s' if len(names) != 1 else ''}:\n"
            confirmation += "\n".join(f"• {name}" for name in names[:PAGE_SIZE])
            if len(names) > PAGE_SIZE:
                confirmation += f"\n…and {len(names) - PAGE_SIZE} more. Open your list to see them all."
            await self.send(chat_id, confirmation,
                            reply_markup={"inline_keyboard": [[{"text": "🛒 Open shopping list", "callback_data": "page:0"}]]})

    async def handle_callback(self, chat_id, callback):
        data = callback.get("data", "")
        match = re.fullmatch(r"(done|undo):(\d{1,19}):(\d{1,9})|page:(\d{1,9})", data)
        if not match:
            await self.telegram.call("answerCallbackQuery", {
                "callback_query_id": callback["id"], "text": "Open a fresh list with /list."
            })
            return
        action, item_id, page, page_only = match.groups()
        page = int(page if page is not None else page_only)
        notice, undo_id = None, None
        answer = "List refreshed"
        if action:
            item_id = int(item_id)
            rows = await (self.store.complete(chat_id, item_id) if action == "done"
                          else self.store.undo(chat_id, item_id))
            if rows:
                if action == "done":
                    notice = f"✓ Bought: {rows[0]['name']}"
                    undo_id, answer = item_id, "Bought and removed ✓"
                else:
                    notice, answer = f"↩ Restored: {rows[0]['name']}", "Item restored"
            else:
                answer = "This item is no longer available."
        await self.telegram.call("answerCallbackQuery", {"callback_query_id": callback["id"], "text": answer})
        await self.show_list(chat_id, page, callback["message"]["message_id"], undo_id, notice)
