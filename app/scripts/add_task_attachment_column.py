import asyncio

from sqlalchemy import inspect
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection

from db.session import engine


def _add_attachment_column(connection: Connection) -> bool:
    inspector = inspect(connection)
    if not inspector.has_table("tasks"):
        raise RuntimeError("The tasks table does not exist in the configured database.")
    if any(column["name"] == "attachment_url" for column in inspector.get_columns("tasks")):
        return False
    connection.exec_driver_sql("ALTER TABLE tasks ADD COLUMN attachment_url VARCHAR(500)")
    return True


async def add_attachment_column(connection: AsyncConnection) -> bool:
    return await connection.run_sync(_add_attachment_column)


async def main() -> None:
    try:
        async with engine.begin() as connection:
            added = await add_attachment_column(connection)
        print("Added tasks.attachment_url." if added else "tasks.attachment_url already exists.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
