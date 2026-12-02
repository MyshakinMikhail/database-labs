from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest

from restaurant import api
from restaurant.database import connect
from restaurant.manage import migrate, seed, temporary_database


def key():
    return str(uuid4())


def book(client, party):
    result = client.post("/reservations", json=party)
    assert result.status_code == 201, result.text
    return result.json()["id"]


def ticket(client, party, **extra):
    dish = client.get("/menu", params={"q": "Чай"}).json()[0]
    staff = client.get("/staff", params={"q": "Анна"}).json()[0]
    return {"staff_id": staff["id"], "table_id": party["table_id"],
            "items": [{"menu_item_id": dish["id"], "quantity": 2}], **extra}


def test_migration_and_seed(test_database):
    with temporary_database() as name, connect(admin=True, database=name) as db:
        migrate(db)
        seed(db, 400)
        seed(db, 400)
        row = db.execute("""SELECT (SELECT count(*) FROM orders) + (SELECT count(*) FROM reservations)
            + (SELECT count(*) FROM payments) + (SELECT count(*) FROM order_items) AS n""").fetchone()
        assert row["n"] >= 1000
        assert db.execute("SELECT count(*) AS n FROM reservations").fetchone()["n"] == 400


def test_catalog_crud(client):
    obj = client.post("/guests", json={"full_name": "Алексей", "phone": "+79999999999"}).json()
    path = f"/guests/{obj['id']}"
    assert client.get(path).json()["full_name"] == "Алексей"
    assert client.put(path, json={"full_name": "Александр", "phone": obj["phone"]}).status_code == 200
    assert client.get("/guests?q=Александр&sort=full_name&descending=true&limit=1").json()[0]["id"] == obj["id"]
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404
    assert client.post("/guests", json={"full_name": " ", "phone": "123"}).status_code == 422
    assert client.get("/menu?sort=unknown").status_code == 422


def test_catalog_rejects_nul_in_text(client):
    name = "Тест\x00"
    assert client.post("/guests", json={"full_name": name, "phone": "+79990009901"}).status_code == 422
    assert client.get("/guests", params={"q": name}).status_code == 422


def test_booking_constraints_and_import(client, party):
    slot = {k: party[k] for k in ("starts_at", "ends_at", "party_size")}
    found = client.get("/availability", params=slot)
    assert found.status_code == 200, found.text
    assert party["table_id"] in [r["id"] for r in found.json()]
    assert client.post("/reservations", json={**party, "party_size": 5}).status_code == 409
    assert client.post("/reservations", json={**party, "ends_at": party["starts_at"]}).status_code == 422
    response = client.post("/reservations/import", json=[party, party])
    assert response.status_code == 409 and "2" in response.json()["detail"]
    assert client.get("/reservations", params={"guest_id": party["guest_id"]}).json() == []
    id_ = book(client, party)
    assert party["table_id"] not in [r["id"] for r in client.get("/availability", params=slot).json()]
    assert client.put(f"/tables/{party['table_id']}", json={"table_number": 999, "seats": 1}).status_code == 409
    assert client.put(f"/reservations/{id_}", json={**party, "party_size": 2}).json()["party_size"] == 2
    assert client.post(f"/reservations/{id_}/cancel").json()["status"] == "cancelled"
    next_start = datetime.fromisoformat(party["ends_at"])
    result = client.post("/reservations/import", json=[party, {**party, "starts_at": party["ends_at"],
        "ends_at": (next_start + timedelta(hours=1)).isoformat()}])
    assert result.status_code == 201 and result.json()["imported"] == 2


def test_automatic_booking_picks_smallest_table_and_reuses_guest(client):
    for table_number, seats in [(102, 18), (100, 19), (101, 18)]:
        response = client.post("/tables", json={"table_number": table_number, "seats": seats})
        assert response.status_code == 201, response.text
    body = {
        "guest": {"full_name": "Гость с автоподбором", "phone": "+79990000100"},
        "starts_at": "2031-02-01T19:00:00+03:00",
        "ends_at": "2031-02-01T20:00:00+03:00",
        "party_size": 18,
    }
    first = client.post("/reservations/auto", json=body)
    assert first.status_code == 201, first.text
    booking = first.json()
    assert booking["table_number"] == 101 and booking["status"] == "booked"
    assert client.get(f"/reservations/{booking['id']}").json()["table_id"] == booking["table_id"]

    second = client.post("/reservations/auto", json={
        **body, "guest": {"full_name": "Другой гость", "phone": "+79990000101"},
    })
    assert second.status_code == 201, second.text
    assert second.json()["table_number"] == 102

    adjacent = client.post("/reservations/auto", json={
        **body, "starts_at": body["ends_at"], "ends_at": "2031-02-01T21:00:00+03:00",
    })
    assert adjacent.status_code == 201, adjacent.text
    assert adjacent.json()["table_number"] == 101
    assert adjacent.json()["guest_id"] == booking["guest_id"]


def test_simultaneous_automatic_bookings_retry_on_conflict(client, monkeypatch):
    response = client.post("/tables", json={"table_number": 103, "seats": 20})
    assert response.status_code == 201, response.text
    slot = {
        "starts_at": "2031-02-02T19:00:00+03:00",
        "ends_at": "2031-02-02T20:00:00+03:00",
        "party_size": 20,
    }
    picked = Barrier(2)
    find_tables = api.find_available_tables

    def find_tables_together(db, body):
        tables = find_tables(db, body)
        assert [table["table_number"] for table in tables] == [6, 103]
        picked.wait(timeout=10)
        return tables

    def book_table(number):
        guest = {"full_name": f"Гость автоподбора {number}", "phone": f"+7999000011{number}"}
        return client.post("/reservations/auto", json={**slot, "guest": guest})

    with monkeypatch.context() as patch:
        patch.setattr(api, "find_available_tables", find_tables_together)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(book_table, (1, 2)))

    assert all(response.status_code == 201 for response in responses), [r.text for r in responses]
    assert sorted(response.json()["table_number"] for response in responses) == [6, 103]
    assert book_table(3).status_code == 409
    assert client.get("/guests", params={"q": "Гость автоподбора 3"}).json() == []


def test_service_payment_rollback_and_audit(client, party):
    reservation = book(client, party)
    body = ticket(client, party, reservation_id=reservation)
    fail = {**body, "items": [{"menu_item_id": 2147483647, "quantity": 1}]}
    assert client.post("/orders", json=fail).status_code == 404
    assert client.get(f"/reservations/{reservation}").json()["status"] == "booked"
    created = client.post("/orders", json=body)
    assert created.status_code == 201, created.text
    order = created.json()["id"]
    path = f"/orders/{order}"
    assert client.get(f"/reservations/{reservation}").json()["status"] == "seated"
    due = client.get(path).json()["order_total"]
    pay = {"amount": 100, "method": "cash", "request_id": key(), "close": True}
    assert client.post(path + "/payments", json=pay).status_code == 409
    assert client.get(path).json()["payments"] == []
    pay["close"] = False
    first = client.post(path + "/payments", json=pay)
    assert first.status_code == 201
    assert client.post(path + "/payments", json=pay).json() == first.json()
    assert client.put(path + f"/items/{body['items'][0]['menu_item_id']}", json={"quantity": 3}).status_code == 409
    second = {**pay, "request_id": key(), "amount": due, "method": "card"}
    assert client.post(path + "/payments", json=second).status_code == 409
    second["amount"] = due - 100
    assert client.post(path + "/payments", json=second).status_code == 201
    summary = client.get(path).json()
    assert summary["status"] == "closed" and summary["outstanding"] == 0 and len(summary["payments"]) == 2
    assert client.get(f"/reservations/{reservation}").json()["status"] == "completed"
    with connect(admin=True) as db:
        events = db.execute("""SELECT * FROM audit_log WHERE entity='reservations' AND entity_id=%s
            ORDER BY id""", (reservation,)).fetchall()
        assert [r["new_data"]["status"] for r in events] == ["booked", "seated", "completed"]
        assert events[-1]["old_data"]["status"] == "seated"
        assert db.execute("""SELECT count(*) AS n FROM audit_log WHERE entity='payments'
            AND (new_data->>'order_id')::int=%s""", (order,)).fetchone()["n"] == 2


def test_simultaneous_reservations(client, party):
    barrier = Barrier(2)
    def attempt():
        with connect() as db:
            barrier.wait(timeout=10)
            try:
                db.execute("""INSERT INTO reservations(guest_id,table_id,party_size,starts_at,ends_at)
                    VALUES (%(guest_id)s,%(table_id)s,%(party_size)s,%(starts_at)s,%(ends_at)s)""", party)
                db.commit()
                return "confirmed"
            except psycopg.errors.ExclusionViolation as exc:
                db.rollback()
                return exc.sqlstate
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))
    assert sorted(results) == ["23P01", "confirmed"]
    assert len(client.get("/reservations", params={"guest_id": party["guest_id"]}).json()) == 1
    assert client.post("/reservations", json=party).status_code == 409


def test_concurrent_payments(client, party):
    body = ticket(client, party)
    order = client.post("/orders", json=body).json()["id"]
    url = f"/orders/{order}/payments"
    total = client.get(f"/orders/{order}").json()["order_total"]
    barrier = Barrier(2)
    def attempt():
        barrier.wait(timeout=10)
        return client.post(url, json={"amount": total, "method": "card", "request_id": key()}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: attempt(), range(2))) == [201, 409]
    assert len(client.get(f"/orders/{order}").json()["payments"]) == 1


def test_application_permissions(test_database):
    for action in ["DELETE FROM payments", "UPDATE orders SET status='closed'", "DELETE FROM audit_log",
                   "CREATE TABLE public.forbidden_test(id integer)",
                   "CREATE TEMP TABLE forbidden_test(id integer)"]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), connect() as db:
            db.execute(action)


def test_reports(client):
    def rows(name):
        response = client.get(f"/reports/{name}?limit=200")
        assert response.status_code == 200, response.text
        return response.json()
    staff = [r for r in rows("staff_monthly") if r["month"] == "2026-08-01"]
    assert sum(r["closed_sales"] for r in staff) == 18240
    assert sum(r["closed_debt"] for r in staff) == 3255
    payments = [r for r in rows("payment_shares") if r["order_number"] == "R-101"]
    assert [r["payment_share_percent"] for r in payments] == [46.08, 53.92]
    october = [r for r in rows("category_sales") if r["month_start"] == "2026-10-01" and r["category_name"] == "Закуски"]
    assert october[0]["sales_amount"] == 4250
    for name in ["staff_sales", "menu_ranking", "unpaid_orders", "table_intervals", "reservation_weekly"]:
        rows(name)

def test_walk_in_cancel_and_price_snapshot(client, party):
    body = ticket(client, party)
    dish = client.post("/menu", json={"category_id": client.get("/categories").json()[0]["id"],
        "name": "Пирог для проверки", "price": "90.25"}).json()
    body["items"] = [{"menu_item_id": dish["id"], "quantity": 1}]
    order_id = client.post("/orders", json=body).json()["id"]
    path = f"/orders/{order_id}"
    assert client.post("/orders", json=body).status_code == 409
    assert client.put(f"/menu/{dish['id']}", json={"category_id": dish["category_id"],
        "name": dish["name"], "price": "100"}).status_code == 200
    assert client.put(path + f"/items/{dish['id']}", json={"quantity": 2}).status_code == 204
    assert client.get(path).json()["order_total"] == 180.5
    assert client.put(path + f"/items/{dish['id']}", json={"quantity": 0}).status_code == 204
    assert client.post(path + "/cancel").status_code == 204
    assert client.get(path).json()["status"] == "cancelled"


def test_no_show_and_weekly_report(client, party):
    timed = {**party, "starts_at": "2011-04-06T12:00:00+03:00", "ends_at": "2011-04-06T13:00:00+03:00"}
    number = book(client, timed)
    assert client.post(f"/reservations/{number}/no-show").json()["status"] == "no_show"
    assert client.put(f"/reservations/{number}", json=timed).status_code == 409
    assert client.get("/reservations", params={"table_id": party["table_id"], "since": timed["starts_at"],
                                              "until": timed["ends_at"]}).json()[0]["id"] == number
    row = next(r for r in client.get("/reports/reservation_weekly").json() if r["week"] == "2011-04-04")
    assert (row["bookings"], row["no_shows"], row["arrived"], row["average_check"]) == (1, 1, 0, None)


def test_refresh_and_staff_journal(client, party):
    body = ticket(client, party)
    order = client.post("/orders", json=body).json()["id"]
    card = client.get(f"/orders/{order}").json()
    period = datetime.fromisoformat(card["opened_at"])
    journal = client.get(f"/staff/{body['staff_id']}/orders", params={
        "since": (period - timedelta(minutes=2)).isoformat(), "until": (period + timedelta(minutes=2)).isoformat()})
    assert order in [r["id"] for r in journal.json()]
    period_key = period.astimezone(ZoneInfo("Europe/Moscow")).date().replace(day=1).isoformat()
    def sales():
        return sum(r["sales_amount"] for r in client.get("/reports/category_sales?limit=200").json()
                   if r["month_start"] == period_key and r["category_name"] == "Напитки")
    with connect(admin=True) as db:
        db.execute("REFRESH MATERIALIZED VIEW mv_monthly_category_sales")
    baseline = sales()
    assert client.post(f"/orders/{order}/payments", json={"amount": card["order_total"], "method": "cash",
                                                          "request_id": key()}).status_code == 201
    assert sales() == baseline
    with connect(admin=True) as db:
        db.execute("REFRESH MATERIALIZED VIEW mv_monthly_category_sales")
    assert sales() == baseline + card["order_total"]
