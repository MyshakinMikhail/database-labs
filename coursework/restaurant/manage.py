import argparse
from contextlib import contextmanager
import os
from uuid import uuid4

from psycopg import sql

from .database import connect, run_script


def create_role(conn):
    if conn.execute("SELECT 1 FROM pg_roles WHERE rolname='restaurant_app'").fetchone() is None:
        conn.execute(sql.SQL("CREATE ROLE restaurant_app LOGIN PASSWORD {}").format(
            sql.Literal(os.environ["DB_APP_PASSWORD"])))


def migrate(conn):
    # One transaction covers the baseline, migrations and grants. Concurrent starts wait here.
    conn.execute("SELECT pg_advisory_xact_lock(739127001)")
    create_role(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS course_migrations (
        version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())""")
    done = {r["version"] for r in conn.execute("SELECT version FROM course_migrations")}
    if "01-bookings" not in done:
        if not conn.execute("SELECT to_regclass('public.orders') AS tab").fetchone()["tab"]:
            for path in ["01_schema", "02_data", "03_orders"]:
                run_script(conn, f"legacy/{path}.sql")
        run_script(conn, "001_reservations.sql")
        run_script(conn, "legacy/04_views.sql")
        run_script(conn, "002_operations.sql")
        conn.execute("INSERT INTO course_migrations(version) VALUES ('01-bookings')")
    if "02-indexes" not in done:
        run_script(conn, "indexes.sql")
        conn.execute("INSERT INTO course_migrations(version) VALUES ('02-indexes')")
    if "03-booking-lock" not in done:
        run_script(conn, "003_booking_lock.sql")
        conn.execute("INSERT INTO course_migrations(version) VALUES ('03-booking-lock')")
    run_script(conn, "access.sql")


def seed(conn, volume):
    conn.execute("SELECT pg_advisory_xact_lock(739127001)")
    if conn.execute("SELECT 1 FROM course_migrations WHERE version='demo-data'").fetchone() is None:
        conn.execute("SELECT set_config('coursework.volume', %s, true)", (str(volume),))
        run_script(conn, "seed.sql")
        conn.execute("INSERT INTO course_migrations(version) VALUES ('demo-data')")


@contextmanager
def temporary_database():
    name = "restaurant_check_" + uuid4().hex
    with connect(admin=True, autocommit=True) as root:
        root.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        try:
            yield name
        finally:
            root.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init", "migrate", "refresh", "benchmark"])
    parser.add_argument("--visits", type=int, default=30000, help="benchmark reservations")
    args = parser.parse_args()
    if args.command == "benchmark":
        from .benchmark import benchmark
        benchmark(args.visits)
        return
    with connect(admin=True) as conn:
        if args.command == "refresh":
            conn.execute("REFRESH MATERIALIZED VIEW mv_monthly_category_sales")
        else:
            migrate(conn)
            if args.command == "init":
                seed(conn, 400)
    print("OK", args.command)


if __name__ == "__main__":
    main()
