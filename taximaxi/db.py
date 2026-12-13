"""Տվյալների բազա։ Արտադրությունում՝ PostgreSQL (asyncpg), թեստերում՝ SQLite։

Բոլոր հարցումները գրվում են PostgreSQL-ի ոճով ($1, $2 ...). SQLite-ի համար դրանք
ավտոմատ փոխարկվում են (?1, ?2 ...)։
"""
from __future__ import annotations

import asyncio
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any


class Database:
    dialect = "base"

    async def connect(self) -> None: ...
    async def close(self) -> None: ...
    async def fetch(self, sql: str, *args: Any) -> list[dict]: raise NotImplementedError
    async def execute(self, sql: str, *args: Any) -> int: raise NotImplementedError

    async def execute_tx(self, stmts: list[tuple]) -> None:
        """Մի քանի հարցում մեկ տրանզակցիայում (կամ բոլորը, կամ ոչ մեկը)։"""
        raise NotImplementedError

    async def columns(self, table: str) -> list[str]:
        raise NotImplementedError

    async def fetchrow(self, sql: str, *args: Any) -> dict | None:
        rows = await self.fetch(sql, *args)
        return rows[0] if rows else None

    async def fetchval(self, sql: str, *args: Any) -> Any:
        row = await self.fetchrow(sql, *args)
        return next(iter(row.values())) if row else None

    async def migrate(self) -> None:
        for stmt in schema(self.dialect):
            await self.execute(stmt)
        # Պատվերների համարները սկսվում են 1001-ից (ինչպես Apps Script տարբերակում)
        if self.dialect == "sqlite":
            n = await self.fetchval("SELECT COUNT(*) FROM sqlite_sequence WHERE name='orders'")
            if not n:
                await self.execute("INSERT INTO sqlite_sequence(name, seq) VALUES ('orders', 1000)")


class PgDatabase(Database):
    dialect = "pg"

    def __init__(self, url: str):
        self.url = url
        self.pool = None

    async def connect(self) -> None:
        import asyncpg  # noqa: WPS433 — միայն արտադրությունում

        self.pool = await asyncpg.create_pool(self.url, min_size=1, max_size=5, command_timeout=30)

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()

    async def fetch(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.acquire() as c:
            return [dict(r) for r in await c.fetch(sql, *args)]

    async def execute(self, sql: str, *args: Any) -> int:
        async with self.pool.acquire() as c:
            status = await c.execute(sql, *args)
        # «UPDATE 1», «INSERT 0 1», «DELETE 3» → վերջին թիվը
        m = re.search(r"(\d+)\s*$", status or "")
        return int(m.group(1)) if m else 0

    async def execute_tx(self, stmts: list[tuple]) -> None:
        async with self.pool.acquire() as c:
            async with c.transaction():
                for sql, *args in stmts:
                    await c.execute(sql, *args)

    async def columns(self, table: str) -> list[str]:
        rows = await self.fetch("SELECT column_name FROM information_schema.columns WHERE table_name=$1 "
                                "ORDER BY ordinal_position", table)
        return [r["column_name"] for r in rows]


def _ts_convert(b: bytes) -> datetime:
    d = datetime.fromisoformat(b.decode())
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


sqlite3.register_adapter(datetime, lambda d: d.isoformat())
sqlite3.register_adapter(bool, int)
sqlite3.register_converter("TIMESTAMPTZ", _ts_convert)
sqlite3.register_converter("BOOLEAN", lambda b: b not in (b"0", b""))


class SqliteDatabase(Database):
    """Տեղական փորձարկման և թեստերի համար։"""

    dialect = "sqlite"

    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES,
                                    check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = asyncio.Lock()

    @staticmethod
    def _sql(sql: str) -> str:
        sql = re.sub(r"\$(\d+)", r"?\1", sql)
        return sql

    async def fetch(self, sql: str, *args: Any) -> list[dict]:
        async with self.lock:
            cur = self.conn.execute(self._sql(sql), args)
            return [dict(r) for r in cur.fetchall()]

    async def execute(self, sql: str, *args: Any) -> int:
        async with self.lock:
            cur = self.conn.execute(self._sql(sql), args)
            return cur.rowcount if cur.rowcount is not None else 0

    async def execute_tx(self, stmts: list[tuple]) -> None:
        async with self.lock:
            self.conn.execute("BEGIN")
            try:
                for sql, *args in stmts:
                    self.conn.execute(self._sql(sql), args)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    async def columns(self, table: str) -> list[str]:
        async with self.lock:
            return [r[1] for r in self.conn.execute(f"PRAGMA table_info({table})").fetchall()]

    async def close(self) -> None:
        self.conn.close()


def make_database(url: str) -> Database:
    if url.startswith(("postgres://", "postgresql://")):
        return PgDatabase(url)
    if url.startswith("sqlite:///"):
        return SqliteDatabase(url[len("sqlite:///"):])
    if url == "sqlite://":
        return SqliteDatabase(":memory:")
    raise ValueError("DATABASE_URL-ը պետք է սկսվի postgres:// կամ sqlite:/// -ով")


def schema(dialect: str) -> list[str]:
    ident = ("BIGINT GENERATED BY DEFAULT AS IDENTITY (START WITH 1001) PRIMARY KEY"
             if dialect == "pg" else "INTEGER PRIMARY KEY AUTOINCREMENT")
    ident1 = ("BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"
              if dialect == "pg" else "INTEGER PRIMARY KEY AUTOINCREMENT")
    dbl = "DOUBLE PRECISION" if dialect == "pg" else "REAL"
    return [
        """CREATE TABLE IF NOT EXISTS users (
            chat_id BIGINT PRIMARY KEY, name TEXT, username TEXT, phone TEXT, created TIMESTAMPTZ,
            lang TEXT NOT NULL DEFAULT 'hy')""",
        f"""CREATE TABLE IF NOT EXISTS drivers (
            chat_id BIGINT PRIMARY KEY, name TEXT, phone TEXT, car TEXT, plate TEXT,
            status TEXT NOT NULL DEFAULT 'pending', rating_sum INTEGER NOT NULL DEFAULT 0,
            rating_count INTEGER NOT NULL DEFAULT 0, created TIMESTAMPTZ,
            lat {dbl}, lng {dbl}, loc_at TIMESTAMPTZ, car_photo TEXT, license_photo TEXT,
            applied_at TIMESTAMPTZ, reviewed_by TEXT, block_reason TEXT, blocked_at TIMESTAMPTZ,
            blocked_by TEXT, tariffs TEXT)""",
        f"""CREATE TABLE IF NOT EXISTS orders (
            id {ident}, created TIMESTAMPTZ, passenger_id BIGINT, passenger_name TEXT, passenger_phone TEXT,
            from_text TEXT, from_lat {dbl}, from_lng {dbl}, to_text TEXT, to_lat {dbl}, to_lng {dbl},
            tariff TEXT, km {dbl}, price INTEGER, status TEXT NOT NULL DEFAULT 'new', driver_id BIGINT,
            accepted_at TIMESTAMPTZ, arrived_at TIMESTAMPTZ, finished_at TIMESTAMPTZ, rating INTEGER,
            wave INTEGER NOT NULL DEFAULT 0, notified TEXT NOT NULL DEFAULT '', last_dispatch TIMESTAMPTZ,
            track_msg_id BIGINT)""",
        "CREATE INDEX IF NOT EXISTS orders_status_idx ON orders(status)",
        "CREATE INDEX IF NOT EXISTS orders_driver_idx ON orders(driver_id)",
        "CREATE INDEX IF NOT EXISTS orders_passenger_idx ON orders(passenger_id)",
        f"""CREATE TABLE IF NOT EXISTS favorites (
            id {ident1}, chat_id BIGINT, name TEXT, address TEXT, lat {dbl}, lng {dbl}, created TIMESTAMPTZ)""",
        "CREATE INDEX IF NOT EXISTS favorites_chat_idx ON favorites(chat_id)",
        f"""CREATE TABLE IF NOT EXISTS places (
            id {ident1}, name TEXT, aliases TEXT, address TEXT, lat {dbl}, lng {dbl},
            active BOOLEAN NOT NULL DEFAULT TRUE, created_by TEXT, created TIMESTAMPTZ)""",
        """CREATE TABLE IF NOT EXISTS tariffs (
            key TEXT PRIMARY KEY, name TEXT NOT NULL, name_ru TEXT, name_en TEXT, base INTEGER NOT NULL, per_km INTEGER NOT NULL,
            min_price INTEGER NOT NULL, active BOOLEAN NOT NULL DEFAULT TRUE, sort INTEGER NOT NULL DEFAULT 0)""",
        f"""CREATE TABLE IF NOT EXISTS broadcasts (
            id {ident1}, time TIMESTAMPTZ, admin_id BIGINT, admin TEXT, target TEXT, text TEXT, photo TEXT,
            recipients INTEGER NOT NULL DEFAULT 0, sent INTEGER NOT NULL DEFAULT 0,
            failed INTEGER NOT NULL DEFAULT 0, pos INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'running')""",
        """CREATE TABLE IF NOT EXISTS states (chat_id BIGINT PRIMARY KEY, data TEXT, updated TIMESTAMPTZ)""",
        f"""CREATE TABLE IF NOT EXISTS logs (id {ident1}, time TIMESTAMPTZ, error TEXT, context TEXT)""",
        """CREATE TABLE IF NOT EXISTS updates (update_id BIGINT PRIMARY KEY, time TIMESTAMPTZ)""",
        """CREATE TABLE IF NOT EXISTS admins (chat_id BIGINT PRIMARY KEY, added_by TEXT, created TIMESTAMPTZ)""",
        """CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)""",
    ]
