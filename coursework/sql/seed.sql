-- The caller sets the transaction-local coursework.volume. One visit per table and time slot.
CREATE TEMP TABLE visits ON COMMIT DROP AS
SELECT n, 'D-' || n AS number, 101 + (n - 1) % 30 AS table_number,
       '+7980' || lpad((1 + (n - 1) % 500)::text, 7, '0') AS phone,
       timestamptz '2019-01-01 11:00:00+03'
           + ((n-1)/120) * interval '1 day' + (((n-1)/30)%4) * interval '2 hours' AS arrival
FROM generate_series(1, current_setting('coursework.volume')::integer) n;

INSERT INTO dining_tables(table_number, seats)
SELECT n, 2 + 2 * (n % 4) FROM generate_series(101,130) n;
INSERT INTO guests(full_name, phone)
SELECT 'Гость ' || min(n), phone FROM visits GROUP BY phone ORDER BY min(n);
CREATE TEMP TABLE sample ON COMMIT DROP AS
SELECT v.*, g.id AS guest_id, t.id AS table_id, least(t.seats, 1 + n % 5) AS party_size,
       CASE WHEN n % 11 = 0 THEN 'cancelled' WHEN n % 13 = 0 THEN 'no_show'
            ELSE 'completed' END AS status
FROM visits v JOIN guests g USING(phone) JOIN dining_tables t USING(table_number);
INSERT INTO reservations(guest_id, table_id, starts_at, ends_at, party_size, status)
SELECT guest_id, table_id, arrival, arrival + interval '90 minutes', party_size, status FROM sample;
INSERT INTO orders(order_number, reservation_id, table_id, staff_id, opened_at)
SELECT s.number, r.id, s.table_id, staff.id, s.arrival
FROM sample s JOIN reservations r ON r.table_id = s.table_id AND r.starts_at = s.arrival
JOIN staff ON staff.email = CASE WHEN s.n % 2 = 0 THEN 'anna.ivanova@restaurant.example'
                                 ELSE 'boris.petrov@restaurant.example' END
WHERE s.status = 'completed';
INSERT INTO order_items(order_id, menu_item_id, quantity, unit_price)
SELECT o.id, mi.id, s.party_size, mi.price FROM sample s JOIN orders o ON o.order_number = s.number
JOIN menu_items mi ON mi.name = CASE s.n % 3 WHEN 0 THEN 'Паста' WHEN 1 THEN 'Стейк' ELSE 'Чай' END
JOIN menu_categories mc ON mc.id=mi.category_id AND mc.name =
    CASE WHEN s.n % 3 = 2 THEN 'Напитки' ELSE 'Основные блюда' END;
INSERT INTO payments(order_id, amount, method, paid_at)
SELECT o.id, i.quantity * i.unit_price, CASE WHEN s.n % 3 = 0 THEN 'cash' ELSE 'card' END,
       s.arrival + interval '1 hour'
FROM sample s JOIN orders o ON o.order_number=s.number JOIN order_items i ON i.order_id=o.id;
UPDATE orders o SET status = 'closed' FROM sample s WHERE o.order_number = s.number;
REFRESH MATERIALIZED VIEW mv_monthly_category_sales;
