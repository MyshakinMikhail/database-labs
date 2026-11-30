"""Walk through a real service at RESTAURANT_URL; keep one closed check as demonstration history."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from os import getenv
from uuid import uuid4

import httpx


def main():
    with httpx.Client(base_url=getenv("RESTAURANT_URL", "http://127.0.0.1:8000"), timeout=10) as api:
        api.get("/health").raise_for_status()
        suffix = uuid4().int % 990000000 + 1000000

        def post(path, body):
            res = api.post(path, json=body)
            res.raise_for_status()
            return res.json()

        guest = post("/guests", {"full_name": "Гость демонстрации", "phone": "+7" + str(suffix).zfill(10)})
        table = post("/tables", {"table_number": suffix, "seats": 4})
        now = datetime.now(timezone.utc)
        slot = {"starts_at": (now - timedelta(minutes=1)).isoformat(),
                "ends_at": (now + timedelta(hours=1)).isoformat(), "party_size": 3}
        booking = {**slot, "table_id": table["id"], "guest_id": guest["id"]}
        reservation = post("/reservations", booking)
        clash = api.post("/reservations", json=booking)
        assert clash.status_code == 409, clash.text
        print(f"Столик {table['table_number']}, бронь {reservation['id']}. Повторная бронь: HTTP 409.")
        dish = api.get("/menu", params={"q": "Чай"}).raise_for_status().json()[0]
        staff = api.get("/staff", params={"q": "Анна"}).raise_for_status().json()[0]
        order = post("/orders", {"table_id": table["id"], "staff_id": staff["id"],
            "reservation_id": reservation["id"], "items": [{"menu_item_id": dish["id"], "quantity": 2}]})
        path = f"/orders/{order['id']}"
        check = api.get(path).raise_for_status().json()
        total = Decimal(str(check["order_total"]))
        half = (total / 2).quantize(Decimal("0.01"))
        partial = {"amount": str(half), "method": "cash", "request_id": str(uuid4()), "close": True}
        failed = api.post(path + "/payments", json=partial)
        assert failed.status_code == 409 and not api.get(path).json()["payments"]
        print("Попытка закрыть счёт половиной суммы: HTTP 409. После отката в заказе 0 платежей.")
        post(path + "/payments", {**partial, "close": False})
        post(path + "/payments", {"amount": str(total-half), "method": "card", "close": True,
                                  "request_id": str(uuid4())})
        paid = api.get(path).raise_for_status().json()
        print(f"Заказ {paid['order_number']}, статус {paid['status']}, оплачено {paid['paid_total']} руб., "
              f"остаток {paid['outstanding']} руб. Карточка: {path}")


if __name__ == "__main__":
    main()
