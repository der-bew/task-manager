import sqlite3
import unittest

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from db.base import Base
from models.task import Task
from models.user import User
from scripts.migrate_sqlite_to_postgres import copy_table


class SQLiteImportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.source = sqlite3.connect(":memory:")
        self.source.row_factory = sqlite3.Row
        self.source.executescript("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY, email TEXT, hashed_password TEXT,
                is_active BOOLEAN, is_admin BOOLEAN, created_at TEXT
            );
            CREATE TABLE tasks (
                id INTEGER PRIMARY KEY, title TEXT, description TEXT, is_completed BOOLEAN,
                owner_id INTEGER, created_at TEXT, updated_at TEXT
            );
            INSERT INTO users VALUES (7, 'user@example.com', 'hash', 1, 0, '2025-01-01 12:00:00');
            INSERT INTO tasks VALUES (12, 'Existing', NULL, 0, 7,
                                      '2025-01-01 12:00:00', '2025-01-02 12:00:00');
        """)
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as target:
            await target.run_sync(Base.metadata.create_all)

    async def asyncTearDown(self):
        self.source.close()
        await self.engine.dispose()

    async def test_copies_legacy_tasks_with_ids_and_null_attachment(self):
        async with self.engine.begin() as target:
            self.assertEqual(await copy_table(self.source, target, User), 1)
            self.assertEqual(await copy_table(self.source, target, Task), 1)
            row = (await target.execute(select(Task.__table__))).one()
            self.assertEqual((row.id, row.owner_id, row.title, row.attachment_url), (12, 7, "Existing", None))

    async def test_rejects_unrecognized_columns(self):
        self.source.execute("ALTER TABLE users ADD COLUMN extra_data TEXT")
        async with self.engine.begin() as target:
            with self.assertRaisesRegex(RuntimeError, "extra_data"):
                await copy_table(self.source, target, User)
