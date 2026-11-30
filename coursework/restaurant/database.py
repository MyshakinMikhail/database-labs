import os
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
SQL = ROOT / "sql"


def connection_info(*, admin=False, database=None):
    return make_conninfo(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=database or os.getenv("DB_NAME", "restaurant_course"),
        user=os.getenv("DB_ADMIN", "postgres") if admin else "restaurant_app",
        password=os.environ["DB_ADMIN_PASSWORD" if admin else "DB_APP_PASSWORD"],
        connect_timeout=8,
    )


def connect(*, admin=False, database=None, autocommit=False):
    return psycopg.connect(connection_info(admin=admin, database=database),
                           row_factory=dict_row, autocommit=autocommit)


def run_script(conn, path):
    conn.execute((SQL / path).read_text(encoding="utf-8"), prepare=False)
