"""Telegram behavior and SQL, independent of the Cloudflare runtime."""

import re
from time import time

PAGE_SIZE = 10
MAX_NAME = 160
MAX_ADD = 20
MAX_FEEDBACK = 2000
FEEDBACK_DAILY_LIMIT = 5
FEEDBACK_RETENTION = 30 * 86400
FEEDBACK_TITLE = "💬 Feedback\n\n"
FEEDBACK_PROMPT = (
    FEEDBACK_TITLE +
    "What works well? What could be better? What feature would you like?\n\n"
    "Reply to this message with your feedback (up to 2,000 characters). "
    "You can also send /feedback followed by your suggestion.\n\n"
    "Your feedback is shared with the bot maintainer. "
    "Please avoid personal or sensitive details.\n\n"
    "This prompt works for 24 hours. Close the reply to keep adding groceries."
)
HELP = (
    "🛒 Your shopping list\n\n"
    "Send an item whenever you remember it: milk\n"
    "Add several with commas or new lines: milk, eggs, bread\n\n"
    "/list — see your list when shopping\n"
    "Tap an item to mark it bought and remove it. Tap Undo to bring it back.\n"
    "/add — add items (ordinary messages work too)\n"
    "/feedback — share an opinion or suggest a feature\n"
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
            ("DELETE FROM feedback WHERE id IN (SELECT id FROM feedback "
             "WHERE created_at < unixepoch() - ? ORDER BY created_at LIMIT 5000)",
             (FEEDBACK_RETENTION,)),
        ])
        if await self.db.query(
            "SELECT id FROM feedback WHERE created_at < unixepoch() - ? LIMIT 1",
            FEEDBACK_RETENTION,
        ):
            print("Feedback cleanup backlog remains; review the cleanup schedule.")

    async def save_feedback(self, chat_id, update_id, body):
        # The rate check and insert are one statement, not a check-then-write race.
        await self.db.query(
            "INSERT INTO feedback(chat_id, body, source_update) SELECT ?, ?, ? "
            "WHERE (SELECT count(*) FROM feedback WHERE chat_id = ? "
            "AND created_at >= unixepoch() - 86400) < ? "
            "ON CONFLICT(source_update) DO NOTHING",
            chat_id, body, update_id, chat_id, FEEDBACK_DAILY_LIMIT,
        )
        # A retry after the acknowledgement failed must succeed even at the limit.
        return bool(await self.db.query(
            "SELECT id FROM feedback WHERE source_update = ? AND chat_id = ?",
            update_id, chat_id,
        ))

    async def feedback_for_update(self, chat_id, update_id):
        rows = await self.db.query(
            "SELECT id FROM feedback WHERE chat_id = ? AND source_update = ?", chat_id, update_id,
        )
        return rows[0]["id"] if rows else None

    async def claim_feedback_notification(self, feedback_id):
        # A short lease prevents concurrent webhook/cron attempts from sending the same alert.
        rows = await self.db.query(
            "UPDATE feedback SET notification_attempts = notification_attempts + 1, "
            "notification_retry_at = unixepoch() + 120 WHERE id = ? AND notified_at IS NULL "
            "AND notification_attempts < 8 AND notification_retry_at <= unixepoch() "
            "AND created_at >= unixepoch() - ? RETURNING id, body, notification_attempts",
            feedback_id, FEEDBACK_RETENTION,
        )
        return rows[0] if rows else None

    async def finish_feedback_notification(self, feedback_id, attempt):
        await self.db.query(
            "UPDATE feedback SET notified_at = unixepoch() WHERE id = ? AND notification_attempts = ?",
            feedback_id, attempt,
        )

    async def defer_feedback_notification(self, feedback_id, attempt):
        await self.db.query(
            "UPDATE feedback SET notification_retry_at = unixepoch() + ? "
            "WHERE id = ? AND notification_attempts = ? AND notified_at IS NULL",
            min(3600, 60 * 2**attempt), feedback_id, attempt,
        )

    async def pending_feedback_notifications(self):
        return await self.db.query(
            "SELECT id FROM feedback WHERE notified_at IS NULL AND notification_attempts < 8 "
            "AND notification_retry_at <= unixepoch() AND created_at >= unixepoch() - ? "
            "ORDER BY notification_retry_at, id LIMIT 5", FEEDBACK_RETENTION,
        )


class Bot:
    def __init__(self, store, telegram, allowed_user_ids="", bot_user_id=None,
                 feedback_admin_chat_id=None):
        self.store = store
        self.telegram = telegram
        self.allowed = {int(value.strip()) for value in allowed_user_ids.split(",") if value.strip()}
        self.bot_user_id = bot_user_id
        self.feedback_admin_chat_id = int(feedback_admin_chat_id) if feedback_admin_chat_id else None
        if self.feedback_admin_chat_id is not None and self.feedback_admin_chat_id <= 0:
            raise ValueError("Feedback notifications require a private numeric chat ID.")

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
        reply = message.get("reply_to_message", {})
        feedback_reply = bool(
            self.bot_user_id and reply.get("from", {}).get("id") == self.bot_user_id
            and reply.get("text", "").startswith(FEEDBACK_TITLE)
        )
        if not text:
            await self.send(chat_id, "Please send feedback as text, or use /feedback followed by your suggestion."
                            if feedback_reply else "Send your items as text, for example: milk, eggs, bread.")
            return
        text = text.strip()
        command = None
        if text.startswith("/"):
            parts = text.split(maxsplit=1)
            command = parts[0].split("@", 1)[0].lower()
            text = parts[1] if len(parts) == 2 else ""
        if command == "/feedback":
            if text:
                await self.submit_feedback(chat_id, update_id, text)
            else:
                await self.send(chat_id, FEEDBACK_PROMPT, reply_markup={
                    "force_reply": True, "input_field_placeholder": "Your feedback or suggestion",
                })
        elif feedback_reply and command is None and text != "🛒 Show my list":
            date = reply.get("date")
            if (reply.get("chat", {}).get("id") != chat_id or type(date) is not int
                    or not -60 <= time() - date <= 86400):
                await self.send(chat_id, "That feedback prompt has expired. Send /feedback to start again.")
            else:
                await self.submit_feedback(chat_id, update_id, text)
        elif command in ("/start", "/help"):
            await self.send(chat_id, HELP, reply_markup={
                "keyboard": [[{"text": "🛒 Show my list"}]], "resize_keyboard": True,
                "is_persistent": True,
            })
            await self.show_list(chat_id)
        elif command == "/list" or text == "🛒 Show my list":
            await self.show_list(chat_id)
        elif command not in (None, "/add"):
            await self.send(chat_id, "Use /list for shopping, /feedback for suggestions, or send an item to add it.")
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

    async def submit_feedback(self, chat_id, update_id, text):
        body = "".join(c for c in text if c.isprintable() or c in "\n\t\u200c\u200d").strip()
        if not body or len(body) > MAX_FEEDBACK:
            await self.send(chat_id, "Please send between 1 and 2,000 characters of feedback. "
                            "Use /feedback followed by your message, or reply to the feedback prompt.")
            return
        if not await self.store.save_feedback(chat_id, update_id, body):
            await self.send(chat_id, "You've sent 5 feedback messages in the last 24 hours. "
                            "Please try again later. Your shopping list is still available.")
            return
        if self.feedback_admin_chat_id:
            feedback_id = await self.store.feedback_for_update(chat_id, update_id)
            await self.notify_feedback(feedback_id)
        await self.send(chat_id, "Thanks! Your feedback has been saved for the bot maintainer. "
                        "Use /list to return to shopping.")

    async def notify_feedback(self, feedback_id):
        if not self.feedback_admin_chat_id or feedback_id is None:
            return
        record = await self.store.claim_feedback_notification(feedback_id)
        if not record:
            return
        attempt = record["notification_attempts"]
        try:
            result = await self.telegram.call("sendMessage", {
                "chat_id": self.feedback_admin_chat_id,
                "text": f"💬 New feedback #{record['id']}\n\n{record['body']}",
                "link_preview_options": {"is_disabled": True},
            })
            # The Telegram adapter returns None for a blocked chat; that isn't successful delivery.
            if not isinstance(result, dict) or not result.get("message_id"):
                raise RuntimeError("Feedback notification was not delivered")
            await self.store.finish_feedback_notification(feedback_id, attempt)
        except Exception as error:
            await self.store.defer_feedback_notification(feedback_id, attempt)
            print(f"Feedback notification failed: {type(error).__name__}; attempt {attempt}/8")

    async def retry_feedback_notifications(self):
        if self.feedback_admin_chat_id:
            for record in await self.store.pending_feedback_notifications():
                await self.notify_feedback(record["id"])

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
