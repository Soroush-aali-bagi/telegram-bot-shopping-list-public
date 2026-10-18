from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bot import Bot, Store, parse_items
from list_bot import data

SCHEMA = Path(__file__).resolve().parents[1] / "migrations" / "0001_initial.sql"


class SQLite:
    """Run the exact production SQL against SQLite, the database underlying D1."""
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA foreign_keys=ON')
        self.query_count = 0
        for migration in sorted(SCHEMA.parent.glob("*.sql")):
            self.connection.executescript(migration.read_text())

    async def query(self, sql, *params):
        self.query_count += 1
        cursor = self.connection.execute(sql, params)
        rows = [dict(row) for row in cursor.fetchall()]
        self.connection.commit()
        return rows

    async def batch(self, statements):
        with self.connection:
            for sql, params in statements:
                self.connection.execute(sql, params)


class FakeTelegram:
    def __init__(self):
        self.calls = []
        self.fail_next = False

    async def call(self, method, payload):
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("Simulated Telegram outage")
        self.calls.append((method, payload))
        return {"message_id": 100}


def message(update_id, text, user=123, chat_type="private"):
    return {"update_id": update_id, "message": {
        "message_id": update_id, "chat": {"id": user, "type": chat_type},
        "from": {"id": user}, "text": text,
    }}


def callback(update_id, data, user=123):
    return {"update_id": update_id, "callback_query": {
        "id": str(update_id), "from": {"id": user}, "data": data,
        "message": {"message_id": 100, "chat": {"id": user, "type": "private"}},
    }}


class BotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = SQLite()
        self.store = Store(self.db)
        self.telegram = FakeTelegram()
        self.bot = Bot(self.store, self.telegram)

    def tearDown(self):
        self.db.connection.close()

    async def test_add_list_remove_and_undo(self):
        await self.bot.handle(message(1, "milk, eggs\nbread"))
        await self.bot.handle(message(2, "/list"))
        payload = self.telegram.calls[-1][1]
        self.assertIn("3 items", payload["text"])
        button = payload["reply_markup"]["inline_keyboard"][0][0]
        await self.bot.handle(callback(3, button["callback_data"]))
        self.assertEqual((await self.store.page(123, 0))[1], 2)
        undo = next(b for row in self.telegram.calls[-1][1]["reply_markup"]["inline_keyboard"] for b in row if 'Undo' in b['text'])
        await self.bot.handle(callback(4, undo["callback_data"]))
        self.assertEqual((await self.store.page(123, 0))[1], 3)

    async def test_duplicate_webhook_and_retry_after_telegram_failure(self):
        self.telegram.fail_next = True
        with self.assertRaises(RuntimeError):
            await self.bot.handle(message(1, "milk, milk"))
        self.assertFalse(await self.store.delivered(1))
        await self.bot.handle(message(1, "milk, milk"))
        self.assertEqual((await self.store.page(123, 0))[1], 2)
        calls = len(self.telegram.calls)
        await self.bot.handle(message(1, "milk, milk"))
        self.assertEqual(len(self.telegram.calls), calls)

    async def test_repeated_removal_does_not_toggle(self):
        await self.bot.handle(message(1, "milk"))
        await self.bot.handle(callback(2, data('buy', 1, 1, 1, 0, 0)))
        await self.bot.handle(callback(3, data('buy', 1, 1, 1, 0, 0)))
        self.assertEqual((await self.store.page(123, 0))[1], 0)

    async def test_private_lists_and_forged_item_id(self):
        await self.bot.handle(message(1, "milk"))
        await self.bot.handle(message(2, "eggs", user=456))
        await self.bot.handle(callback(3, data('buy', 1, 1, 1, 0, 0), user=456))
        self.assertEqual((await self.store.page(123, 0))[1], 1)
        self.assertEqual((await self.store.page(456, 0))[0][0]["name"], "eggs")
        self.assertNotIn("milk", self.telegram.calls[-1][1]["text"])

    async def test_groups_and_disallowed_users_cannot_add(self):
        await self.bot.handle(message(1, "milk", chat_type="group"))
        await Bot(self.store, self.telegram, "456").handle(message(2, "milk"))
        self.assertEqual((await self.store.page(123, 0))[1], 0)

    async def test_pagination_and_shrinking_last_page(self):
        await self.bot.handle(message(1, ",".join(f"item {i}" for i in range(20))))
        await self.bot.handle(message(2, "last item"))
        await self.bot.handle(callback(3, data('page', 1, 1, 999999999)))
        self.assertIn("Page 3 of 3", self.telegram.calls[-1][1]["text"])
        await self.bot.handle(callback(4, data('buy', 1, 1, 21, 0, 2)))
        payload = self.telegram.calls[-1][1]
        self.assertIn("item 10", payload["text"])
        self.assertIn("Page 2 of 2", payload["text"])

    async def test_long_names_unicode_and_plain_text(self):
        names = ["🥦" * 160] * 20
        await self.bot.handle(message(1, ",".join(names)))
        await self.bot.handle(message(2, "/list"))
        for method, payload in self.telegram.calls:
            if "text" in payload:
                self.assertLess(len(payload["text"].encode("utf-16-le")) // 2, 4096)
        self.assertEqual(parse_items("<milk> & bread"), ["<milk> & bread"])

    async def test_validation_never_partially_adds(self):
        for update_id, text in enumerate(("milk," + "x" * 161, ",".join(["x"] * 21), "/add", "/unknown", "\x00"), 1):
            await self.bot.handle(message(update_id, text))
        self.assertEqual((await self.store.page(123, 0))[1], 0)

    async def test_cleanup_retains_active_items_and_recent_undo(self):
        await self.bot.handle(message(1, "active, recent, old"))
        await self.store.mutate(123, 2, 'complete', list_id=1, context=1, resource=2, payload={'revision': 0})
        await self.db.query("UPDATE items SET completed_at = unixepoch() - 700000 WHERE id = 3")
        await self.db.query("UPDATE delivered_updates SET delivered_at = unixepoch() - 700000")
        await self.store.cleanup()
        self.assertEqual(len(await self.db.query("SELECT id FROM items")), 2)
        self.assertFalse(await self.store.delivered(1))
        self.assertTrue((await self.store.mutate(123, 3, 'undo', list_id=1, context=1, resource=2, payload={'revision': 1}))['ok'])


if __name__ == "__main__":
    unittest.main()
