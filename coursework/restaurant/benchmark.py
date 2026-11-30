import json
from statistics import median

from .database import connect, run_script
from .manage import migrate, seed, temporary_database

# Same selections as a guest's history, a table's schedule, and the staff order journal.
QUERIES = [
    ("История броней гостя", """SELECT * FROM reservations WHERE guest_id =
        (SELECT id FROM guests WHERE phone='+79800000001') ORDER BY starts_at DESC LIMIT 20"""),
    ("Расписание столика", """SELECT * FROM reservations WHERE table_id =
        (SELECT id FROM dining_tables WHERE table_number=101)
        AND starts_at >= '2019-03-01 00:00+03' AND starts_at < '2019-03-02 00:00+03'
        ORDER BY starts_at"""),
    ("Заказы сотрудника за день", """SELECT id,order_number,opened_at,status FROM orders WHERE staff_id =
        (SELECT id FROM staff WHERE email='anna.ivanova@restaurant.example')
        AND opened_at >= '2019-03-01 00:00+03' AND opened_at < '2019-03-02 00:00+03'
        ORDER BY opened_at DESC"""),
]


def collect(conn, query):
    runs = [conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query).fetchone()["QUERY PLAN"][0]
            for _ in range(6)]
    runs = sorted(runs[1:], key=lambda row: row["Execution Time"])
    sample = runs[2]
    plan = sample["Plan"]

    def paths(node):
        yield node["Node Type"] + (" / " + node["Index Name"] if "Index Name" in node else "")
        for child in node.get("Plans", []):
            yield from paths(child)

    return {"time_ms": median(r["Execution Time"] for r in runs),
            "rows": plan["Actual Rows"], "shared_blocks": plan["Shared Hit Blocks"] + plan["Shared Read Blocks"],
            "nodes": list(paths(plan)), "plan": sample}


def benchmark(volume):
    if volume < 30000:
        raise ValueError("Для замера требуется не менее 30 000 посещений")
    with temporary_database() as name, connect(admin=True, database=name) as db:
        migrate(db)
        seed(db, volume)
        db.execute("DROP INDEX booking_guest_time_idx, booking_schedule_idx, orders_staff_time_idx")
        db.execute("ANALYZE")
        counts = db.execute("""SELECT (SELECT count(*) FROM reservations) AS reservations,
            (SELECT count(*) FROM orders) AS orders, (SELECT count(*) FROM order_items) AS items,
            (SELECT count(*) FROM payments) AS payments""").fetchone()
        before = [collect(db, query) for _, query in QUERIES]
        run_script(db, "indexes.sql")
        after = [collect(db, query) for _, query in QUERIES]
        size = db.execute("""SELECT sum(pg_relation_size(indexrelid)) AS bytes FROM pg_index
            WHERE indexrelid IN ('booking_guest_time_idx'::regclass,'booking_schedule_idx'::regclass,
                                 'orders_staff_time_idx'::regclass)""").fetchone()["bytes"]
        result = {"postgres": db.info.server_version, "rows": counts, "index_bytes": int(size),
                  "queries": [{"name": label, "sql": query, "before": a, "after": b}
                              for (label, query), a, b in zip(QUERIES, before, after)]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
