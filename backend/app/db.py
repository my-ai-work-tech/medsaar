from pathlib import Path
from typing import Optional
import asyncpg

from app.config import settings

_pool: Optional[asyncpg.Pool] = None


async def init_db_pool() -> asyncpg.Pool:
    global _pool
    ssl_arg = "require" if settings.DB_SSL.lower() == "require" else False
    _pool = await asyncpg.create_pool(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        database=settings.DB_NAME,
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        ssl=ssl_arg,
        min_size=2,
        max_size=10,
    )
    if settings.AUTO_INIT_SCHEMA:
        schema_path = Path(__file__).resolve().parent.parent / "sql" / "medsaar_schema_pg18.sql"
        if schema_path.exists():
            sql_script = schema_path.read_text(encoding="utf-8")
            async with _pool.acquire() as conn:
                await conn.execute(sql_script)
    return _pool


async def close_db_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("Database pool has not been initialized.")
    return _pool


async def log_audit(
    conn: asyncpg.Connection,
    action: str,
    detail: str,
    account_id: Optional[str] = None,
    profile_id: Optional[str] = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO audit_logs (account_id, profile_id, action, detail)
        VALUES ($1::uuid, $2, $3, $4)
        """,
        account_id,
        profile_id,
        action,
        detail,
    )

