"""Postgres connections."""

import psycopg

from knowledge_lakehouse.core.config import PostgresSettings


def connect(settings: PostgresSettings, schema: str = "public") -> psycopg.Connection:
    """Open a connection that uses `schema` by default.

    As a context manager, it commits on success and rolls back on error.
    """
    return psycopg.connect(
        host=settings.host,
        port=settings.port,
        dbname=settings.database,
        user=settings.user,
        password=settings.password,
        connect_timeout=10,
        options=f"-c search_path={schema}",
    )
