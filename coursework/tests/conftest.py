from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from restaurant.api import app
from restaurant.database import connect, run_script
from restaurant.manage import migrate, temporary_database

LAB_TABLES = ["staff", "dining_tables", "menu_categories", "menu_items", "orders", "order_items", "payments"]


def snapshot(conn):
    # Compare every pre-existing field, including NULLs and historical prices.
    return {table: conn.execute(f"SELECT to_jsonb(t) - 'reservation_id' - 'request_id' AS row "
                                f"FROM {table} AS t ORDER BY id").fetchall() for table in LAB_TABLES}


@pytest.fixture(scope="session")
def test_database():
    with temporary_database() as name:
        with connect(admin=True, database=name) as db:
            for part in ("01_schema", "02_data", "03_orders"):
                run_script(db, f"legacy/{part}.sql")
            baseline = snapshot(db)
            migrate(db)
            migrate(db)
            assert snapshot(db) == baseline
        with pytest.MonkeyPatch.context() as env:
            env.setenv("DB_NAME", name)
            yield name


@pytest.fixture()
def client(test_database):
    with TestClient(app) as session:
        yield session


@pytest.fixture()
def party(client):
    from datetime import datetime, timedelta, timezone
    table_number = uuid4().int % 900000000 + 1000
    table = client.post("/tables", json={"table_number": table_number, "seats": 4}).json()
    guest = client.post("/guests", json={"full_name": "Тест", "phone": "+7" + str(table_number).zfill(10)}).json()
    now = datetime.now(timezone.utc)
    return {"table_id": table["id"], "guest_id": guest["id"], "party_size": 3,
            "starts_at": (now - timedelta(minutes=5)).isoformat(), "ends_at": (now + timedelta(hours=1)).isoformat()}
