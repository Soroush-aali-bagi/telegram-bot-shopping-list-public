import asyncio
from pathlib import Path
import sys
from time import time
import unittest
from unittest.mock import patch

from test_bot import SQLite, FakeTelegram, message
from bot import Bot, Store, FEEDBACK_PROMPT, FEEDBACK_RETENTION

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from feedback import feedback_query


def reply(update_id, text, user=123, age=0, prompt_user=None):
    update = message(update_id, text, user=user)
    update["message"]["reply_to_message"] = {
        "message_id": 100, "text": FEEDBACK_PROMPT, "date": int(time()) - age,
        "from": {"id": 999, "is_bot": True},
        "chat": {"id": user if prompt_user is None else prompt_user, "type": "private"},
    }
    return update


class FeedbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = SQLite()
        self.store = Store(self.db)
        self.telegram = FakeTelegram()
        self.bot = Bot(self.store, self.telegram, bot_user_id=999)

    def tearDown(self):
        self.db.connection.close()

    async def rows(self):
        return await self.db.query("SELECT * FROM feedback ORDER BY id")

    async def test_command_and_reply_keep_punctuation_and_groceries_separate(self):
        await self.bot.handle(message(1, "/feedback"))
        prompt = self.telegram.calls[-1][1]
        self.assertEqual(prompt["text"], FEEDBACK_PROMPT)
        self.assertTrue(prompt["reply_markup"]["force_reply"])
        await self.bot.handle(reply(2, "Great bot, thanks!\nPlease add categories."))
        await self.bot.handle(message(3, "milk"))
        rows = await self.rows()
        self.assertEqual(rows[0]["body"], "Great bot, thanks!\nPlease add categories.")
        items = (await self.store.page(123, 0))[0]
        self.assertEqual([item["name"] for item in items], ["milk"])
        self.assertTrue(any('Thanks!' in p.get('text','') for _, p in self.telegram.calls))

    async def test_inline_command_supports_bot_suffix_and_unicode(self):
        await self.bot.handle(message(1, "/feedback@list_kharid_bot لطفاً، دسته‌بندی اضافه کنید 🛒"))
        self.assertEqual((await self.rows())[0]["body"], "لطفاً، دسته‌بندی اضافه کنید 🛒")
        self.assertEqual((await self.store.page(123, 0))[1], 0)

    async def test_prompt_and_ack_omit_retention_wording(self):
        await self.bot.handle(message(1, "/feedback"))
        await self.bot.handle(message(2, "/feedback suggestion"))
        for _, payload in self.telegram.calls:
            for phrase in ("31", "30 days", "deleted", "removed"):
                self.assertNotIn(phrase, payload["text"])

    async def test_owner_alert_is_private_plain_text_and_retry_safe(self):
        self.bot.feedback_admin_chat_id = 999
        await self.bot.handle(message(1, "/feedback <b>suggestion</b> https://example.com"))
        await self.bot.handle(message(2, "/feedback other person", user=456))
        alerts = [p for _, p in self.telegram.calls if p["chat_id"] == 999]
        self.assertEqual(len(alerts), 2)
        self.assertIn("<b>suggestion</b>", alerts[0]["text"])
        self.assertNotIn("parse_mode", alerts[0])
        self.assertTrue(alerts[0]["link_preview_options"]["is_disabled"])
        self.assertEqual([p["chat_id"] for _, p in self.telegram.calls], [999, 123, 999, 456])
        await self.db.query("DELETE FROM delivered_updates WHERE update_id = 1")
        await self.bot.handle(message(1, "/feedback <b>suggestion</b> https://example.com"))
        await self.bot.handle(message(1, "/feedback <b>suggestion</b> https://example.com"))
        self.assertEqual(len([p for _, p in self.telegram.calls if p["chat_id"] == 999]), 2)
        self.assertTrue(all(r["notified_at"] and r["notification_attempts"] == 1 for r in await self.rows()))

    async def test_failed_or_blocked_alert_is_saved_acknowledged_and_retried(self):
        for blocked in (False, True):
            with self.subTest(blocked=blocked):
                self.bot.feedback_admin_chat_id = 999
                original = self.telegram.call

                async def unavailable(method, payload):
                    if payload["chat_id"] == 999:
                        if blocked:
                            return None
                        raise RuntimeError("private failure details")
                    return await original(method, payload)

                with patch.object(self.telegram, "call", side_effect=unavailable), patch("builtins.print") as log:
                    await self.bot.handle(message(10 + int(blocked), "/feedback suggestion"))
                self.assertIn("Thanks!", self.telegram.calls[-1][1]["text"])
                self.assertNotIn("private failure details", log.call_args[0][0])
                row = (await self.rows())[-1]
                self.assertIsNone(row["notified_at"])
                self.assertEqual(row["notification_attempts"], 1)
                self.assertGreater(row["notification_retry_at"], time())
                count = len(self.telegram.calls)
                await self.bot.retry_feedback_notifications()
                self.assertEqual(len(self.telegram.calls), count)
                await self.db.query("UPDATE feedback SET notification_retry_at = 0 WHERE id = ?", row["id"])
                await self.bot.retry_feedback_notifications()
                updated = (await self.rows())[-1]
                self.assertTrue(updated["notified_at"])
                self.assertEqual(updated["notification_attempts"], 2)

    async def test_notification_claims_limits_expiry_and_missing_configuration(self):
        for i in range(1, 9):
            await self.store.save_feedback(100 + i, i, "suggestion")
        await self.db.query("UPDATE feedback SET notification_attempts = 8 WHERE id = 1")
        await self.db.query("UPDATE feedback SET created_at = unixepoch() - ? WHERE id = 2", FEEDBACK_RETENTION + 1)
        self.assertEqual(len(await self.store.pending_feedback_notifications()), 5)
        await self.bot.retry_feedback_notifications()
        self.assertEqual(self.telegram.calls, [])
        first = await self.store.claim_feedback_notification(3)
        self.assertIsNotNone(first)
        self.assertIsNone(await self.store.claim_feedback_notification(3))
        self.assertIsNone(await self.store.claim_feedback_notification(1))
        self.assertIsNone(await self.store.claim_feedback_notification(2))
        self.bot.feedback_admin_chat_id = 999
        await self.bot.retry_feedback_notifications()
        self.assertEqual(len(self.telegram.calls), 5)
        self.assertTrue(all(p["chat_id"] == 999 for _, p in self.telegram.calls))

    async def test_upgrade_does_not_notify_historical_feedback(self):
        import sqlite3
        connection = sqlite3.connect(":memory:")
        try:
            migrations = sorted(Path(__file__).resolve().parents[1].joinpath("migrations").glob("*.sql"))
            for migration in migrations[:2]:
                connection.executescript(migration.read_text())
            connection.execute("INSERT INTO feedback(chat_id, body, source_update) VALUES (123, 'old', 1)")
            connection.executescript(migrations[2].read_text())
            self.assertIsNotNone(connection.execute("SELECT notified_at FROM feedback").fetchone()[0])
        finally:
            connection.close()

    async def test_prompt_does_not_capture_next_message_without_reply(self):
        await self.bot.handle(message(1, "/feedback"))
        await self.bot.handle(message(2, "milk, eggs"))
        self.assertEqual(await self.rows(), [])
        self.assertEqual((await self.store.page(123, 0))[1], 2)

    async def test_commands_in_reply_still_work(self):
        await self.bot.handle(message(100, '/newlist Home'))
        await self.bot.handle(reply(1, "/list"))
        self.assertIn("Shopping list", self.telegram.calls[-1][1]["text"])
        await self.bot.handle(reply(2, "/add milk"))
        self.assertEqual((await self.store.page(123, 0))[1], 1)
        await self.bot.handle(reply(3, "🛒 Show my list"))
        self.assertIn("Shopping list", self.telegram.calls[-1][1]["text"])
        self.assertEqual(await self.rows(), [])

    async def test_previous_prompt_wording_and_emoji_joiners_work(self):
        update = reply(1, "Please support families 👨‍👩‍👦")
        update["message"]["reply_to_message"]["text"] = "💬 Feedback\n\nAn earlier version of the instructions."
        await self.bot.handle(update)
        self.assertEqual((await self.rows())[0]["body"], "Please support families 👨‍👩‍👦")

    async def test_expired_missing_future_and_wrong_chat_prompts_are_rejected(self):
        updates = [reply(1, "suggestion", age=86401), reply(2, "suggestion", age=-120),
                   reply(3, "suggestion", prompt_user=456), reply(4, "suggestion")]
        updates[-1]["message"]["reply_to_message"].pop("date")
        for update in updates:
            await self.bot.handle(update)
            self.assertIn("expired", self.telegram.calls[-1][1]["text"])
        self.assertEqual(await self.rows(), [])
        self.assertEqual((await self.store.page(123, 0))[1], 0)

    async def test_groups_and_forged_sender_cannot_submit(self):
        await self.bot.handle(message(1, "/feedback private", chat_type="group"))
        forged = reply(2, "private")
        forged["message"]["from"]["id"] = 456
        await self.bot.handle(forged)
        await Bot(self.store, self.telegram, "456", bot_user_id=999).handle(message(3, "/feedback private"))
        self.assertEqual(await self.rows(), [])

    async def test_daily_limit_is_per_person_and_retry_does_not_consume_it(self):
        for i in range(1, 6):
            await self.bot.handle(message(i, "/feedback suggestion"))
        await self.bot.handle(message(6, "/feedback sixth"))
        self.assertIn("last 24 hours", self.telegram.calls[-1][1]["text"])
        await self.bot.handle(message(7, "/feedback another person", user=456))
        self.assertEqual(len(await self.rows()), 6)
        # Retry a saved submission whose Telegram acknowledgement never completed.
        await self.db.query("DELETE FROM delivered_updates WHERE update_id = 5")
        await self.bot.handle(message(5, "/feedback suggestion"))
        self.assertIn("Thanks!", self.telegram.calls[-1][1]["text"])
        self.assertEqual(len(await self.rows()), 6)
        await self.db.query("UPDATE feedback SET created_at = unixepoch() - 86401 WHERE chat_id = 123")
        await self.bot.handle(message(8, "/feedback next day"))
        self.assertEqual(len(await self.rows()), 7)

    async def test_ack_failure_and_duplicate_update_store_only_once(self):
        self.telegram.fail_next = True
        with self.assertRaises(RuntimeError):
            await self.bot.handle(message(1, "/feedback hello"))
        self.assertEqual(len(await self.rows()), 1)
        self.assertFalse(await self.store.delivered(1))
        await self.bot.handle(message(1, "/feedback hello"))
        await self.bot.handle(message(1, "/feedback hello"))
        self.assertEqual(len(await self.rows()), 1)

    async def test_invalid_text_media_and_controls_never_become_groceries(self):
        for i, body in enumerate(("x" * 2001, "\x1b\x00", "\t"), 1):
            await self.bot.handle(reply(i, body))
        await self.bot.handle(reply(4, None))
        self.assertEqual(await self.rows(), [])
        self.assertEqual((await self.store.page(123, 0))[1], 0)
        await self.bot.handle(message(5, "/feedback " + "🥦" * 2000))
        self.assertEqual(len((await self.rows())[0]["body"]), 2000)

    async def test_source_id_cannot_be_claimed_by_another_person(self):
        self.assertTrue(await self.store.save_feedback(123, 1, "private"))
        self.assertFalse(await self.store.save_feedback(456, 1, "other"))
        self.assertEqual([(r["chat_id"], r["body"]) for r in await self.rows()], [(123, "private")])
        await self.bot.handle(message(2, "/feedbacks", user=456))
        self.assertNotIn("private", self.telegram.calls[-1][1]["text"])

    async def test_cleanup_and_reader_expiry_and_pagination(self):
        await self.store.save_feedback(123, 1, "recent")
        await self.store.save_feedback(456, 2, "old")
        await self.db.query("UPDATE feedback SET created_at = unixepoch() - ? WHERE source_update = 2", FEEDBACK_RETENTION + 1)
        visible = await self.db.query(feedback_query(20))
        self.assertEqual([r["body"] for r in visible], ["recent"])
        await self.bot.handle(message(3, "keep this grocery"))
        await self.store.cleanup()
        self.assertEqual([r["body"] for r in await self.rows()], ["recent"])
        self.assertEqual((await self.store.page(123, 0))[1], 1)
        await self.store.save_feedback(123, 4, "newest")
        newest = (await self.db.query(feedback_query(1)))[0]
        older = await self.db.query(feedback_query(20, newest["id"]))
        self.assertEqual([r["body"] for r in older], ["recent"])
        for limit, before in ((0, None), (101, None), (20, -1), (20, 2**64)):
            with self.assertRaises(ValueError):
                feedback_query(limit, before)

    async def test_cleanup_is_bounded_and_reports_backlog_without_contents(self):
        self.db.connection.executemany(
            "INSERT INTO feedback(chat_id, body, source_update, created_at) VALUES (123, 'private', ?, unixepoch()-2592001)",
            [(i,) for i in range(5001)],
        )
        self.db.connection.commit()
        with patch("builtins.print") as log:
            await self.store.cleanup()
        self.assertEqual(len(await self.rows()), 1)
        self.assertIn("backlog", log.call_args[0][0])
        self.assertNotIn("private", log.call_args[0][0])

    async def test_atomic_rate_check_under_separate_database_connections(self):
        # Multiple connections submit simultaneously, using the real conditional SQL.
        import tempfile
        import sqlite3
        import threading
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "concurrent.sqlite")
            setup = sqlite3.connect(path)
            for migration in sorted(Path(__file__).resolve().parents[1].joinpath("migrations").glob("*.sql")):
                setup.executescript(migration.read_text())
            setup.close()
            barrier = threading.Barrier(8)

            def submit(index):
                class Connection:
                    async def query(self, sql, *params):
                        cursor = conn.execute(sql, params)
                        rows = [dict(row) for row in cursor.fetchall()]
                        conn.commit()
                        return rows
                conn = sqlite3.connect(path, timeout=15)
                conn.row_factory = sqlite3.Row
                try:
                    barrier.wait(timeout=10)
                    return asyncio.run(Store(Connection()).save_feedback(123, index, "test"))
                finally:
                    conn.close()

            results = await asyncio.gather(*(asyncio.to_thread(submit, i) for i in range(8)))
            self.assertEqual(sum(results), 5)


if __name__ == "__main__":
    unittest.main()
