"""Feature 001 acceptance tests against the production SQLite statements."""
import asyncio
import hashlib
import json
from pathlib import Path
import sqlite3
import unittest

from test_bot import SQLite, FakeTelegram, message, callback
from lists import ListStore, normalize_name
from bot import Bot, Store


class ListTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = SQLite()
        self.store = ListStore(self.db)
        self.seq = 1000

    def tearDown(self):
        self.db.connection.close()

    async def op(self, actor, kind, **kwargs):
        self.seq += 1
        await self.store.register(actor, f"Person {actor}")
        active = await self.store.active(actor)
        kwargs.setdefault("list_id", active["id"] if active else None)
        kwargs.setdefault("context", active["context_version"] if active else 0)
        return await self.store.mutate(actor, self.seq, kind, **kwargs)

    async def create(self, actor=123, name="Home"):
        result = await self.op(actor, "create", payload={"name": name, "name_key": normalize_name(name)[1]})
        self.assertTrue(result["ok"], result)
        return result["list_id"]

    async def test_first_grocery_default_and_replay_after_switch_ac01_15(self):
        first = await self.op(123, "add", payload={"names": ["milk", "eggs"]})
        self.assertTrue(first["ok"])
        update = self.seq
        await self.create(name="Travel")
        replay = await self.store.mutate(123, update, "add", payload={"names": ["milk", "eggs"]})
        self.assertEqual(replay["list_id"], first["list_id"])
        self.assertEqual((await self.store.page(123, 0))[1], 0)
        self.assertEqual(len(await self.db.query("SELECT id FROM items")), 2)

    async def test_names_owned_limits_and_independent_choices_ac03_14(self):
        home = await self.create(name="Home")
        duplicate = await self.op(123, "create", payload={"name": "HOME", "name_key": "home"})
        self.assertFalse(duplicate["ok"])
        for i in range(4):
            await self.create(name=f"List {i}")
        self.assertFalse((await self.op(123, "create", payload={"name": "Six", "name_key": "six"}))["ok"])
        await self.store.register(456, "Partner")
        self.assertEqual((await self.op(123, "share", list_id=home, peer=456))["code"], "shared")
        self.assertEqual((await self.store.active(123))["name"], "List 3")
        self.assertEqual((await self.store.active(456))["id"], home)
        self.assertEqual(normalize_name("  خانه‌  ما  ")[0], "خانه‌ ما")
        with self.assertRaises(ValueError):
            normalize_name("\x00\u200d")

    async def test_sharing_controls_and_permission_checks_ac06_09_11(self):
        home = await self.create()
        await self.create(456, "Personal")
        self.assertEqual((await self.op(123, "share", peer=456))["code"], "shared")
        self.assertEqual((await self.store.active(456))["name"], "Personal")
        for kind in ("rename", "share", "delete", "remove"):
            result = await self.op(456, kind, list_id=home, peer=123, payload={"name": "Hacked", "name_key": "hacked"})
            self.assertFalse(result["ok"], kind)
        self.assertIsNone(await self.store.get_list(789, home))
        await self.op(456, "setting", payload={"allow": False})
        other = await self.create(name="Other")
        token = hashlib.sha256(b"secret").hexdigest()
        result = await self.op(123, "share", peer=456, payload={"token_hash": token})
        self.assertEqual(result["code"], "invited")
        self.assertIsNone(await self.store.get_list(456, other))

    async def test_targeted_invites_expiry_replay_and_reservations_ac07_08_14(self):
        home = await self.create()
        token = hashlib.sha256(b"test").hexdigest()
        result = await self.op(123, "share", peer=456, payload={"token_hash": token})
        self.assertEqual(result["code"], "invited")
        self.assertFalse((await self.op(789, "join", payload={"token_hash": token}))["ok"])
        self.assertTrue((await self.op(456, "join", payload={"token_hash": token}))["ok"])
        replay = await self.store.mutate(456, self.seq, "join", payload={"token_hash": token})
        self.assertTrue(replay["ok"])
        self.assertEqual((await self.store.active(456))["id"], home)
        for peer in (777, 778, 779):
            self.assertTrue((await self.op(123, "share", peer=peer, payload={"token_hash": str(peer)}))["ok"])
        self.assertFalse((await self.op(123, "share", peer=780, payload={"token_hash": "full"}))["ok"])
        await self.db.query("UPDATE list_invites SET expires_at = unixepoch()-1")
        self.assertFalse((await self.op(777, "join", payload={"token_hash": "777"}))["ok"])
        self.assertTrue((await self.op(123, "share", peer=780, payload={"token_hash": "now-free"}))["ok"])

    async def test_purchase_revision_undo_expiry_and_revocation_ac10_12(self):
        await self.op(123, "add", payload={"names": ["milk"]})
        home = (await self.store.active(123))["id"]
        await self.store.register(456, "Partner")
        await self.op(123, "share", peer=456)
        done = await self.op(456, "complete", resource=1, payload={"revision": 0})
        self.assertTrue(done["ok"])
        await self.op(123, "complete", resource=1, payload={"revision": 0})
        self.assertEqual((await self.db.query("SELECT revision FROM items"))[0]["revision"], 1)
        self.assertTrue((await self.op(123, "undo", resource=1, payload={"revision": 1}))["ok"])
        await self.op(456, "complete", resource=1, payload={"revision": 2})
        self.assertFalse((await self.op(123, "undo", resource=1, payload={"revision": 1}))["ok"])
        await self.db.query("UPDATE items SET completed_at = unixepoch()-604801")
        self.assertFalse((await self.op(123, "undo", resource=1, payload={"revision": 3}))["ok"])
        self.assertTrue((await self.op(123, "remove", peer=456))["ok"])
        self.assertIsNone(await self.store.get_list(456, home))
        self.assertFalse((await self.op(456, "add", list_id=home, payload={"names": ["stolen"]}))["ok"])

    async def test_stale_context_and_deletion_do_not_resurrect_data_ac05_13(self):
        await self.op(123, "add", payload={"names": ["milk"]})
        home = await self.store.active(123)
        await self.create(name="Travel")
        result = await self.op(123, "complete", list_id=home["id"], context=home["context_version"], resource=1,
                               payload={"revision": 0})
        self.assertFalse(result["ok"])
        await self.op(123, "switch", list_id=home["id"])
        deleted = await self.op(123, "delete")
        self.assertTrue(deleted["ok"])
        self.assertIsNone(await self.store.get_list(123, home["id"]))
        self.assertEqual((await self.store.active(123))["name"], "Travel")
        self.assertIsNone((await self.db.query("SELECT name FROM shopping_lists WHERE id=?", home["id"]))[0]["name"])
        await self.store.cleanup_lists()
        self.assertEqual(await self.db.query("SELECT id FROM items"), [])

    async def test_atomic_limits_no_partial_items_and_receipt_has_no_bodies_ac14_15(self):
        await self.op(123, "add", payload={"names": ["private"] * 20})
        for _ in range(8):
            await self.op(123, "add", payload={"names": ["private"] * 20})
        result = await self.op(123, "add", payload={"names": ["private"] * 21})
        self.assertFalse(result["ok"])
        self.assertEqual(len(await self.db.query("SELECT id FROM items")), 180)
        self.assertTrue((await self.op(123,'add',payload={'names':['private']*20}))['ok'])
        self.assertFalse((await self.op(123,'add',payload={'names':['overflow','overflow']}))['ok'])
        self.assertEqual(len(await self.db.query('SELECT id FROM items')),200)
        await self.create(name='Another list')
        self.assertFalse((await self.op(123,'add',payload={'names':['daily overflow']}))['ok'])
        receipts = await self.db.query("SELECT payload FROM mutation_receipts")
        self.assertTrue(all(r["payload"] is None for r in receipts))

    async def test_transaction_failure_rolls_back_items_list_and_receipt_ac15(self):
        await self.store.register(123)
        self.db.connection.executescript("CREATE TRIGGER inject_failure BEFORE INSERT ON items WHEN NEW.name='fail' "
                                        "BEGIN SELECT RAISE(ABORT,'injected'); END;")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.store.mutate(123, 2, 'add', payload={'names': ['milk', 'fail']})
        self.db.connection.rollback()
        for table in ('items','shopping_lists','list_members','mutation_receipts'):
            self.assertEqual(await self.db.query(f'SELECT * FROM {table}'), [])

    async def test_total_membership_cap_and_invite_replacement_ac08_14(self):
        await self.store.register(999)
        for actor in range(10, 21):
            await self.op(actor, 'create', payload={'name': 'Home'})
            result = await self.op(actor, 'share', peer=999)
            self.assertEqual(bool(result['ok']), actor < 20)
        await self.create()
        await self.op(123, 'share', peer=456, payload={'token_hash': 'old'})
        await self.op(123, 'reissue', peer=456, payload={'token_hash': 'new'})
        self.assertFalse((await self.op(456, 'join', payload={'token_hash': 'old'}))['ok'])
        await self.op(123, 'revoke', peer=456)
        self.assertFalse((await self.op(456, 'join', payload={'token_hash': 'new'}))['ok'])

    async def test_concurrent_create_caps_separate_connections_ac14(self):
        import tempfile
        import threading
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'races.sqlite')
            conn = sqlite3.connect(path)
            for migration in sorted(Path(__file__).resolve().parents[1].joinpath('migrations').glob('*.sql')):
                conn.executescript(migration.read_text())
            conn.execute('INSERT INTO bot_users(user_id) VALUES (123)'); conn.commit(); conn.close()
            barrier = threading.Barrier(8)
            def create(i):
                conn = sqlite3.connect(path, timeout=15)
                conn.row_factory = sqlite3.Row
                try:
                    barrier.wait(timeout=10)
                    conn.execute('INSERT INTO mutation_receipts(update_id,actor_id,kind,payload) VALUES (?,123,\'create\',?)',
                                 (i, json.dumps({'name':f'List {i}','name_key':f'list {i}'})))
                    conn.commit()
                    return conn.execute('SELECT ok FROM mutation_receipts WHERE update_id=?',(i,)).fetchone()[0]
                finally:
                    conn.close()
            results = await asyncio.gather(*(asyncio.to_thread(create, i) for i in range(8)))
            self.assertEqual(sum(results), 5)

    async def test_cleanup_is_bounded_and_keeps_live_lists_ac17(self):
        home = await self.create()
        await self.op(123, 'add', payload={'names':['keep']})
        deleted = await self.create(name='Discard')
        self.db.connection.executemany('INSERT INTO items(chat_id,name,source_update,source_index,list_id) VALUES (123,\'old\',99999,?,?)',
                                      [(i,deleted) for i in range(501)])
        self.db.connection.commit()
        await self.op(123, 'delete')
        await self.db.query('UPDATE shopping_lists SET deleted_at=unixepoch()-604801 WHERE id=?',deleted)
        await self.store.cleanup_lists()
        self.assertEqual((await self.db.query('SELECT count(*) AS n FROM items WHERE list_id=?',deleted))[0]['n'],1)
        await self.store.cleanup_lists()
        self.assertIsNotNone(await self.store.get_list(123,home))
        self.assertEqual(await self.db.query('SELECT id FROM shopping_lists WHERE id=?',deleted),[])

    async def test_tombstone_delete_does_not_reset_daily_create_counter_ac14(self):
        for i in range(5):
            await self.create(name=f'List {i}')
            await self.op(123,'delete')
        self.assertFalse((await self.op(123,'create',payload={'name':'Too many'}))['ok'])

    async def test_repeated_sharing_does_not_consume_new_sharing_quota_ac14(self):
        await self.create()
        await self.store.register(456)
        await self.op(123,'share',peer=456)
        for _ in range(12):
            self.assertEqual((await self.op(123,'share',peer=456))['code'],'already')
        result=await self.op(123,'share',peer=789,payload={'token_hash':'original'})
        self.assertTrue(result['ok'],result)
        for _ in range(12):
            await self.op(123,'share',peer=789,payload={'token_hash':'replacement'})
        self.assertEqual((await self.db.query('SELECT token_hash FROM list_invites WHERE recipient_id=789'))[0]['token_hash'],'original')
        self.assertTrue((await self.op(123,'share',peer=790,payload={'token_hash':'another'}))['ok'])

    async def test_revocation_between_context_read_and_item_read_does_not_leak_ac12(self):
        await self.op(123,'add',payload={'names':['private item']})
        await self.store.register(456)
        await self.op(123,'share',peer=456)
        original=self.db.query
        revoked=False
        async def query(sql,*params):
            nonlocal revoked
            rows=await original(sql,*params)
            if sql.startswith('SELECT l.*,u.context_version FROM bot_users') and not revoked:
                revoked=True
                await original('DELETE FROM list_members WHERE user_id=456')
            return rows
        from unittest.mock import patch
        with patch.object(self.db,'query',side_effect=query):
            items,total,_,_=await self.store.page(456)
        self.assertEqual((items,total),([],0))

    def test_legacy_migration_preserves_data_ids_and_query_plan_ac02(self):
        conn = sqlite3.connect(':memory:')
        try:
            conn.execute('PRAGMA foreign_keys=ON')
            migrations=sorted(Path(__file__).resolve().parents[1].joinpath('migrations').glob('*.sql'))
            for migration in migrations[:3]:
                conn.executescript(migration.read_text())
            conn.execute("INSERT INTO items(id,chat_id,name,source_update,source_index,created_at,completed_at) VALUES (42,123,'old',1,0,100,200)")
            conn.execute("INSERT INTO feedback(chat_id,body,source_update) VALUES (456,'private',2)")
            conn.executescript(migrations[3].read_text())
            self.assertEqual(conn.execute('SELECT id,name,created_at,completed_at FROM items').fetchone(),(42,'old',100,200))
            self.assertEqual(conn.execute('SELECT count(*) FROM shopping_lists').fetchone()[0],1)
            self.assertEqual(conn.execute('SELECT count(*) FROM bot_users').fetchone()[0],2)
            plan=conn.execute('EXPLAIN QUERY PLAN SELECT id,name FROM items WHERE list_id=1 AND completed_at IS NULL ORDER BY id LIMIT 10').fetchall()
            self.assertIn('items_list_active',str(plan))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO items(chat_id,name,source_update,source_index) VALUES (123,'unrouted',2,0)")
        finally:
            conn.close()


class MultiBotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = SQLite()
        self.telegram = FakeTelegram()
        self.bot = Bot(Store(self.db), self.telegram, bot_user_id=999, bot_username="test_bot")

    def tearDown(self):
        self.db.connection.close()

    async def test_named_flow_pin_and_old_buttons_ac01_04_05(self):
        await self.bot.handle(message(1, "milk"))
        self.assertTrue(any(m == "pinChatMessage" for m, _ in self.telegram.calls))
        await self.bot.handle(message(2, "/list"))
        panel = self.telegram.calls[-1][1]
        old = panel["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        await self.bot.handle(message(3, "/newlist Travel"))
        await self.bot.handle(callback(4, old))
        self.assertIsNone((await self.db.query("SELECT completed_at FROM items"))[0]["completed_at"])
        self.assertTrue(any("another list" in p.get("text", "") for _, p in self.telegram.calls))

    async def test_feedback_stays_separate_during_name_dialog_ac18(self):
        await self.bot.handle(message(1, "/newlist"))
        await self.bot.handle(message(2, "/feedback Good bot"))
        self.assertEqual((await self.db.query("SELECT body FROM feedback"))[0]["body"], "Good bot")
        self.assertEqual(await self.db.query("SELECT id FROM shopping_lists"), [])

    async def test_person_picker_confirm_and_nonactive_recipient_leave_ac06_12(self):
        await self.bot.handle(message(1,'/newlist Home'))
        await self.bot.handle(message(2,'/newlist Personal',user=456))
        await self.bot.handle(message(3,'/share'))
        dialog=await self.bot.store.dialog(123)
        update=message(4,None)
        update['message']['users_shared']={'request_id':dialog['request_id'],'users':[{'user_id':456,'first_name':'Partner'}]}
        await self.bot.handle(update)
        confirmation=self.telegram.calls[-1][1]['reply_markup']['inline_keyboard'][0][0]['callback_data']
        await self.bot.handle(callback(5,confirmation))
        notice=next(p for m,p in self.telegram.calls if p.get('chat_id')==456 and 'was shared' in p.get('text',''))
        self.assertEqual((await self.bot.store.active(456))['name'],'Personal')
        await self.bot.handle(callback(6,notice['reply_markup']['inline_keyboard'][0][1]['callback_data'],user=456))
        block=self.telegram.calls[-1][1]['reply_markup']['inline_keyboard'][1][0]['callback_data']
        await self.bot.handle(callback(7,block,user=456))
        self.assertIsNone(await self.bot.store.get_list(456,1))
        self.assertFalse((await self.bot.store.user(456))['allow_auto_share'])
        self.assertEqual((await self.bot.store.active(456))['name'],'Personal')

    async def test_name_reply_and_expired_dialog_never_become_items_ac18(self):
        await self.bot.handle(message(1,'/newlist'))
        prompt=self.telegram.calls[-1][1]
        update=message(2,'Home')
        update['message']['reply_to_message']={'message_id':100,'text':prompt['text'],'from':{'id':999},'chat':{'id':123,'type':'private'}}
        await self.bot.handle(update)
        self.assertEqual((await self.bot.store.active(123))['name'],'Home')
        await self.bot.handle(message(3,'/rename'))
        await self.db.query('UPDATE bot_users SET dialog_expires_at=0')
        update['update_id']=4; update['message']['text']='Do not add this'
        await self.bot.handle(update)
        self.assertEqual(await self.db.query('SELECT id FROM items'),[])

    async def test_pin_failure_is_nonfatal_and_unpins_only_own_status_ac04(self):
        original=self.telegram.call
        async def fail_pin(method,payload):
            if method=='pinChatMessage':
                raise RuntimeError('pin denied')
            return await original(method,payload)
        from unittest.mock import patch
        with patch.object(self.telegram,'call',side_effect=fail_pin):
            await self.bot.handle(message(1,'milk'))
        self.assertEqual((await self.bot.store.page(123))[1],1)
        await self.bot.handle(message(2,'/pin off'))
        unpins=[p for m,p in self.telegram.calls if m=='unpinChatMessage']
        self.assertEqual(unpins,[{'chat_id':123,'message_id':100}])
        self.assertFalse(any(m=='unpinAllChatMessages' for m,_ in self.telegram.calls))

    async def test_twenty_item_add_fits_query_and_payload_budgets(self):
        await self.bot.handle(message(1,','.join(['milk']*20)))
        self.assertLessEqual(self.db.query_count,35)
        self.assertLessEqual(len(__import__('list_bot').data('buy',2**63-1,2**31,2**63-1,2**31,100).encode()),64)


if __name__ == "__main__":
    unittest.main()
