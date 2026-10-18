"""Executable checks of persistence, isolation, transactions, and SQL parameters."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from sqlite_store import SQLiteStore


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "test.sqlite3"
        self.store = SQLiteStore(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def test_data_survives_a_new_python_process(self):
        item = self.store.add(123, ["milk"])[0]
        program = (
            "from sqlite_store import SQLiteStore; import json,sys; "
            "print(json.dumps([(x.id,x.name) for x in SQLiteStore(sys.argv[1]).list(123)]))"
        )
        result = subprocess.run([sys.executable, "-c", program, str(self.path)],
            cwd=Path(__file__).parent, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), [[item.id, "milk"]])

    def test_one_chat_cannot_read_or_remove_another_chat_item(self):
        item = self.store.add(123, ["milk"])[0]
        self.assertEqual(self.store.list(456), [])
        self.assertIsNone(self.store.remove(456, item.id))
        self.assertEqual(self.store.list(123), [item])

    def test_constraint_failure_rolls_back_the_entire_add(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.add(123, ["milk", ""])
        self.assertEqual(self.store.list(123), [])

    def test_sql_like_item_names_are_stored_as_literal_data(self):
        name = "milk'); DROP TABLE items; --"
        item = self.store.add(123, [name])[0]
        self.assertEqual(self.store.list(123), [item])
        self.assertEqual(self.store.add(123, ["eggs"])[0].name, "eggs")

    def test_committed_ids_are_not_reused_after_deletion_and_restart(self):
        item = self.store.add(123, ["milk"])[0]
        self.assertEqual(self.store.remove(123, item.id), item)
        next_item = SQLiteStore(self.path).add(123, ["eggs"])[0]
        self.assertGreater(next_item.id, item.id)

    def test_concurrent_writers_use_database_coordination(self):
        # Separate store objects share no Python lock or connection.
        def add(index):
            return SQLiteStore(self.path).add(123, [f"item {index}"])[0]
        with ThreadPoolExecutor(max_workers=8) as executor:
            items = list(executor.map(add, range(16)))
        self.assertEqual(len({item.id for item in items}), 16)
        self.assertEqual(len(self.store.list(123)), 16)


if __name__ == "__main__":
    unittest.main(verbosity=2)
