from enum import Enum
from pydantic import AwareDatetime
from typing import Annotated, Literal

import psycopg
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from psycopg import sql

from .database import SQL, connect
from .models import AutoBooking, Availability, Booking, Category, Guest, Key, MenuItem, Payment, Quantity, Slot, Staff, Table, Ticket

app = FastAPI(title="Ресторан · бронирования и заказы", version="1.0.0",
              description="Бронирование столиков, обслуживание гостей, оплата и отчёты.")
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


@app.exception_handler(psycopg.Error)
def database_error(request: Request, exc: psycopg.Error):
    code = exc.sqlstate or ""
    if code == "P0002":
        return JSONResponse({"detail": exc.diag.message_primary}, 404)
    if code in {"40P01", "40001"}:
        return JSONResponse({"detail": "Конфликт транзакций. Повторите запрос."}, 409)
    if code.startswith("23"):
        messages = {"23P01": "Столик уже забронирован на это время",
                    "23505": "Запись с таким ключом уже существует",
                    "23503": "Не найдена связанная запись или запись используется"}
        detail = messages.get(code, exc.diag.message_primary if not exc.diag.constraint_name
                              else "Нарушено ограничение данных")
        return JSONResponse({"detail": detail}, 409)
    if code.startswith("22") or (not code and isinstance(exc, psycopg.DataError)):
        return JSONResponse({"detail": "Недопустимое значение"}, 422)
    if isinstance(exc, psycopg.OperationalError):
        return JSONResponse({"detail": "База данных временно недоступна"}, 503)
    raise exc


def one(cursor):
    row = cursor.fetchone()
    if row is None:
        raise HTTPException(404, "Запись не найдена")
    return row


@app.get("/health", tags=["Система"])
def health():
    with connect() as db:
        db.execute("SELECT 1")
    return {"status": "ok"}


def find_available_tables(db, slot: Slot, *, limit: int | None = None, offset: int = 0):
    return db.execute("""
        SELECT t.* FROM dining_tables t WHERE seats >= %(party_size)s
        AND NOT EXISTS (SELECT FROM reservations r WHERE r.table_id=t.id
            AND r.status IN ('booked','seated','completed')
            AND tstzrange(r.starts_at,r.ends_at,'[)') && tstzrange(%(starts_at)s,%(ends_at)s,'[)'))
        ORDER BY seats, table_number LIMIT %(limit)s OFFSET %(offset)s
    """, {"party_size": slot.party_size, "starts_at": slot.starts_at, "ends_at": slot.ends_at,
          "limit": limit, "offset": offset}).fetchall()


@app.get("/availability", tags=["Бронирования"], summary="Свободные столики для интервала")
def availability(slot: Annotated[Availability, Query()]):
    with connect() as db:
        return find_available_tables(db, slot, limit=slot.limit, offset=slot.offset)


def register_catalog(path, table, model, search_field):
    ident = sql.Identifier(table)
    fields = list(model.model_fields)
    cols = sql.SQL(", ").join(map(sql.Identifier, fields))
    params = sql.SQL(", ").join(sql.Placeholder() for _ in fields)
    changes = sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(f)) for f in fields)

    def listing(q: str = "", sort: str = "id", descending: bool = False,
                limit: Limit = 50, offset: Offset = 0):
        if sort not in ["id", *fields]:
            raise HTTPException(422, "Неизвестное поле сортировки")
        query = sql.SQL("""SELECT * FROM {} WHERE {}::text ILIKE %s
            ORDER BY {} {}, id LIMIT %s OFFSET %s""").format(
            ident, sql.Identifier(search_field), sql.Identifier(sort), sql.SQL("DESC" if descending else "ASC"))
        with connect() as db:
            return db.execute(query, (f"%{q}%", limit, offset)).fetchall()

    def create(body: model):
        with connect() as db:
            return one(db.execute(sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *")
                                  .format(ident, cols, params), tuple(body.model_dump().values())))

    def detail(record_id: Key):
        with connect() as db:
            return one(db.execute(sql.SQL("SELECT * FROM {} WHERE id=%s").format(ident), (record_id,)))

    def replace(record_id: Key, body: model):
        with connect() as db:
            return one(db.execute(sql.SQL("UPDATE {} SET {} WHERE id=%s RETURNING *")
                                  .format(ident, changes), (*body.model_dump().values(), record_id)))

    def delete(record_id: Key):
        with connect() as db:
            one(db.execute(sql.SQL("DELETE FROM {} WHERE id=%s RETURNING id").format(ident), (record_id,)))
        return Response(status_code=204)

    for fn, suffix, method, status in [(listing, "", "GET", 200), (create, "", "POST", 201),
            (detail, "/{record_id}", "GET", 200), (replace, "/{record_id}", "PUT", 200),
            (delete, "/{record_id}", "DELETE", 204)]:
        app.add_api_route("/" + path + suffix, fn, methods=[method], status_code=status,
                          tags=[path], name=f"{fn.__name__}_{table}")


for resource in [
    ("guests", "guests", Guest, "full_name"), ("tables", "dining_tables", Table, "table_number"),
    ("staff", "staff", Staff, "full_name"), ("categories", "menu_categories", Category, "name"),
    ("menu", "menu_items", MenuItem, "name"),
]:
    register_catalog(*resource)


def insert_booking(db, booking):
    return one(db.execute("""INSERT INTO reservations (guest_id, table_id, starts_at, ends_at, party_size)
        VALUES (%(guest_id)s,%(table_id)s,%(starts_at)s,%(ends_at)s,%(party_size)s) RETURNING *""",
                          booking.model_dump()))


@app.post("/reservations", tags=["Бронирования"], status_code=201)
def reserve(body: Booking):
    with connect() as db:
        return insert_booking(db, body)


def booking_guest_id(db, guest: Guest):
    record = db.execute("""
        INSERT INTO guests (full_name, phone)
        VALUES (%(full_name)s, %(phone)s)
        ON CONFLICT (phone) DO NOTHING
        RETURNING id
    """, guest.model_dump()).fetchone()
    if record is None:
        record = one(db.execute("SELECT id FROM guests WHERE phone = %s FOR KEY SHARE", (guest.phone,)))
    return record["id"]


@app.post("/reservations/auto", tags=["Бронирования"], status_code=201,
          summary="Подобрать столик и оформить бронь")
def reserve_automatically(body: AutoBooking):
    slot = body.model_dump(exclude={"guest"})
    with connect() as db:
        for candidate in find_available_tables(db, body):
            try:
                with db.transaction():
                    table = db.execute("""
                        SELECT id, table_number FROM dining_tables
                        WHERE id = %s AND seats >= %s FOR NO KEY UPDATE
                    """, (candidate["id"], body.party_size)).fetchone()
                    if table is None:
                        continue
                    guest_id = booking_guest_id(db, body.guest)
                    reservation = insert_booking(db, Booking(guest_id=guest_id, table_id=table["id"], **slot))
                return {**reservation, "table_number": table["table_number"]}
            except psycopg.errors.ExclusionViolation:
                continue
        raise HTTPException(409, "Нет свободного столика на указанное время")


@app.post("/reservations/import", tags=["Бронирования"], status_code=201,
          summary="Загрузить JSON-пакет броней одной транзакцией")
def import_bookings(rows: Annotated[list[Booking], Body(min_length=1, max_length=1000)]):
    with connect() as db:
        for i, booking in enumerate(rows, start=1):
            try:
                insert_booking(db, booking)
            except psycopg.IntegrityError as exc:
                raise HTTPException(409, f"Строка {i}: конфликт или нарушение ограничения ({exc.sqlstate})") from exc
    return {"imported": len(rows)}


@app.get("/reservations", tags=["Бронирования"])
def reservations(guest_id: Key | None = None, table_id: Key | None = None, status: str | None = None,
                 since: AwareDatetime | None = None, until: AwareDatetime | None = None, descending: bool = True,
                 limit: Limit = 50, offset: Offset = 0):
    direction = sql.SQL("DESC" if descending else "ASC")
    query = sql.SQL("""SELECT * FROM reservations WHERE (%s::int IS NULL OR guest_id=%s)
        AND (%s::int IS NULL OR table_id=%s) AND (%s::text IS NULL OR status=%s)
        AND (%s::timestamptz IS NULL OR starts_at >= %s) AND (%s::timestamptz IS NULL OR starts_at < %s)
        ORDER BY starts_at {}, id LIMIT %s OFFSET %s""").format(direction)
    with connect() as db:
        return db.execute(query, (guest_id, guest_id, table_id, table_id, status, status,
                                  since, since, until, until, limit, offset)).fetchall()


@app.get("/reservations/{booking_id}", tags=["Бронирования"])
def booking_detail(booking_id: Key):
    with connect() as db:
        return one(db.execute("SELECT * FROM reservations WHERE id=%s", (booking_id,)))


@app.put("/reservations/{booking_id}", tags=["Бронирования"])
def reschedule(booking_id: Key, body: Booking):
    with connect() as db:
        return one(db.execute("""SELECT * FROM revise_booking(%(id)s,%(guest_id)s,%(table_id)s,
            %(starts_at)s,%(ends_at)s,%(party_size)s::smallint,'booked')""", {"id": booking_id, **body.model_dump()}))


@app.post("/reservations/{booking_id}/{action}", tags=["Бронирования"])
def finish_booking(booking_id: Key, action: Literal["cancel", "no-show"]):
    status = "cancelled" if action == "cancel" else "no_show"
    with connect() as db:
        return one(db.execute("SELECT * FROM revise_booking(%s,NULL,NULL,NULL,NULL,NULL,%s)", (booking_id, status)))


@app.post("/orders", tags=["Заказы"], status_code=201, summary="Открыть заказ и добавить первые блюда")
def open_ticket(body: Ticket):
    with connect() as db:
        row = one(db.execute("SELECT open_order(%s,%s,%s) AS id",
                             (body.staff_id, body.table_id, body.reservation_id)))
        for item in body.items:
            db.execute("SELECT set_order_item(%s,%s,%s)", (row["id"], item.menu_item_id, item.quantity))
        return row


@app.get("/orders", tags=["Заказы"])
def orders(status: Literal["open", "closed", "cancelled"] | None = None, descending: bool = True,
           limit: Limit = 50, offset: Offset = 0):
    query = sql.SQL("""SELECT * FROM v_order_overview WHERE (%s::text IS NULL OR status=%s)
        ORDER BY opened_at {}, order_id LIMIT %s OFFSET %s""").format(sql.SQL("DESC" if descending else "ASC"))
    with connect() as db:
        return db.execute(query, (status, status, limit, offset)).fetchall()


@app.get("/staff/{staff_id}/orders", tags=["Заказы"], summary="Заказы сотрудника за период")
def staff_orders(staff_id: Key, since: AwareDatetime, until: AwareDatetime,
                limit: Limit = 50, offset: Offset = 0):
    if until <= since:
        raise HTTPException(422, "Конец периода должен быть позже начала")
    with connect() as db:
        return db.execute("""SELECT id,order_number,opened_at,status FROM orders
            WHERE staff_id=%s AND opened_at >= %s AND opened_at < %s
            ORDER BY opened_at DESC, id LIMIT %s OFFSET %s""", (staff_id, since, until, limit, offset)).fetchall()


@app.get("/orders/{order_id}", tags=["Заказы"])
def order_detail(order_id: Key):
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        row = one(db.execute("SELECT * FROM v_order_overview WHERE order_id=%s", (order_id,)))
        row["items"] = db.execute("SELECT * FROM order_items WHERE order_id=%s ORDER BY id", (order_id,)).fetchall()
        row["payments"] = db.execute("SELECT * FROM payments WHERE order_id=%s ORDER BY id", (order_id,)).fetchall()
        return row


@app.put("/orders/{order_id}/items/{menu_item_id}", tags=["Заказы"], status_code=204)
def edit_item(order_id: Key, menu_item_id: Key, body: Quantity):
    with connect() as db:
        db.execute("SELECT set_order_item(%s,%s,%s)", (order_id, menu_item_id, body.quantity))
    return Response(status_code=204)


@app.post("/orders/{order_id}/cancel", tags=["Заказы"], status_code=204)
def cancel(order_id: Key):
    with connect() as db:
        db.execute("SELECT cancel_order(%s)", (order_id,))
    return Response(status_code=204)


@app.post("/orders/{order_id}/payments", tags=["Оплаты"], status_code=201)
def pay(order_id: Key, body: Payment):
    with connect() as db:
        return one(db.execute("SELECT take_payment(%s,%s,%s,%s,%s) AS payment_id",
                              (order_id, body.amount, body.method, body.close, body.request_id)))


Report = Enum("Report", {p.stem: p.stem for p in sorted((SQL / "reports").glob("*.sql"))}, type=str)


@app.get("/reports/{report}", tags=["Аналитика"])
def report_rows(report: Report, limit: Limit = 50, offset: Offset = 0):
    statement = (SQL / "reports" / (report.value + ".sql")).read_text(encoding="utf-8")
    with connect() as db:
        return db.execute(statement + "\n LIMIT %s OFFSET %s", (limit, offset)).fetchall()
