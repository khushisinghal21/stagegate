import os

import psycopg
import pytest

ADMIN = os.environ.get("STAGEGATE_ADMIN_DSN", "postgresql://postgres@/postgres?host=/tmp&port=5433")
TEST_DSN = os.environ.get("STAGEGATE_TEST_DSN", "postgresql://postgres@/stagegate_test?host=/tmp&port=5433")
os.environ.setdefault("STAGEGATE_DSN", TEST_DSN)

from app import service  # noqa: E402  (reads STAGEGATE_DSN at import)


@pytest.fixture(scope="session", autouse=True)
def _database():
    with psycopg.connect(ADMIN, autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = 'stagegate_test'").fetchone():
            c.execute("CREATE DATABASE stagegate_test")
    yield


@pytest.fixture
def conn():
    c = service.connect(TEST_DSN)
    service.init_schema(c, reset=True)
    yield c
    c.close()
