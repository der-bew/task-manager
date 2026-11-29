"""Import users and tasks from a SQLite snapshot into an empty PostgreSQL database."""

import argparse
import asyncio
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from core.config import settings
from db.base import Base
from models.task import Task
from models.user import User


def read_columns(source: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in source.execute(f'PRAGMA table_info("{table}")')}


async def copy_table(
    source: sqlite3.Connection, target: AsyncConnection, model: type[User | Task]
) -> int:
    table = model.__table__
    expected = {column.name for column in table.columns}
    actual = read_columns(source, table.name)
    optional = {"attachment_url"} if table.name == "tasks" else set()
    if not expected - optional <= actual or actual - expected:
        raise RuntimeError(
            f"Unexpected SQLite schema for {table.name}: "
            f"missing {sorted(expected - optional - actual)}, extra {sorted(actual - expected)}"
        )

    cursor = source.execute(f'SELECT * FROM "{table.name}" ORDER BY id')
    count = 0
    while rows := cursor.fetchmany(500):
        batch = []
        for row in rows:
            values = dict(row)
            for name in ("created_at", "updated_at"):
                if name in values and values[name] is not None:
                    value = datetime.fromisoformat(values[name])
                    values[name] = value if value.tzinfo else value.replace(tzinfo=UTC)
            for name in ("is_active", "is_admin", "is_completed"):
                if name in values:
                    if values[name] not in (0, 1):
                        raise ValueError(f"Invalid {table.name}.{name} value")
                    values[name] = bool(values[name])
            if optional - actual:
                values["attachment_url"] = None
            batch.append(values)
        await target.execute(insert(table), batch)
        count += len(batch)
    return count


async def migrate(source_path: Path, database_url: str) -> tuple[int, int]:
    source_path = source_path.resolve(strict=True)
    engine = create_async_engine(database_url)
    try:
        if engine.dialect.name != "postgresql":
            raise ValueError("DATABASE_URL must point to PostgreSQL.")
        with sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True) as source:
            source.row_factory = sqlite3.Row
            source.execute("BEGIN")
            async with engine.begin() as target:
                await target.run_sync(Base.metadata.create_all)
                await target.execute(text("LOCK TABLE users, tasks IN ACCESS EXCLUSIVE MODE"))
                if await target.scalar(select(User.id).limit(1)) is not None or (
                    await target.scalar(select(Task.id).limit(1)) is not None
                ):
                    raise RuntimeError("The PostgreSQL users and tasks tables must both be empty.")
                users = await copy_table(source, target, User)
                tasks = await copy_table(source, target, Task)
                for table in ("users", "tasks"):
                    await target.execute(text(
                        f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                        f"COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {table}"
                    ))
            return users, tasks
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sqlite_path", type=Path, help="Path to the existing SQLite database")
    args = parser.parse_args()
    users, tasks = asyncio.run(migrate(args.sqlite_path, settings.DATABASE_URL))
    print(f"Imported {users} users and {tasks} tasks.")


if __name__ == "__main__":
    main()
