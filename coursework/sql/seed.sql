CREATE TEMP TABLE seed_visits ON COMMIT DROP AS
WITH visit_numbers AS (
    SELECT visit_number, visit_number - 1 AS visit_index
    FROM generate_series(1, current_setting('coursework.volume')::integer) AS series(visit_number)
)
SELECT
    visit_number,
    'D-' || visit_number AS order_number,
    101 + visit_index % 30 AS table_number,
    '+7980' || lpad((1 + visit_index % 500)::text, 7, '0') AS phone,
    timestamptz '2019-01-01 11:00:00+03'
        + (visit_index / 120) * interval '1 day'
        + (visit_index / 30 % 4) * interval '2 hours' AS starts_at
FROM visit_numbers;

INSERT INTO dining_tables (table_number, seats)
SELECT table_number, 2 + 2 * (table_number % 4)
FROM generate_series(101, 130) AS series(table_number);

INSERT INTO guests (full_name, phone)
SELECT 'Гость ' || min(visit_number), phone
FROM seed_visits
GROUP BY phone
ORDER BY min(visit_number);

CREATE TEMP TABLE seed_bookings ON COMMIT DROP AS
SELECT
    visit.visit_number,
    visit.order_number,
    guest.id AS guest_id,
    dining_table.id AS table_id,
    visit.starts_at,
    visit.starts_at + interval '90 minutes' AS ends_at,
    least(dining_table.seats, 1 + visit.visit_number % 5) AS party_size,
    CASE
        WHEN visit.visit_number % 11 = 0 THEN 'cancelled'
        WHEN visit.visit_number % 13 = 0 THEN 'no_show'
        ELSE 'completed'
    END AS status
FROM seed_visits AS visit
JOIN guests AS guest USING (phone)
JOIN dining_tables AS dining_table USING (table_number);

INSERT INTO reservations (guest_id, table_id, starts_at, ends_at, party_size, status)
SELECT guest_id, table_id, starts_at, ends_at, party_size, status
FROM seed_bookings;

INSERT INTO orders (order_number, reservation_id, table_id, staff_id, opened_at)
SELECT booking.order_number, reservation.id, booking.table_id, employee.id, booking.starts_at
FROM seed_bookings AS booking
JOIN reservations AS reservation
    ON reservation.table_id = booking.table_id
    AND reservation.starts_at = booking.starts_at
JOIN staff AS employee ON employee.email = CASE
    WHEN booking.visit_number % 2 = 0 THEN 'anna.ivanova@restaurant.example'
    ELSE 'boris.petrov@restaurant.example'
END
WHERE booking.status = 'completed';

INSERT INTO order_items (order_id, menu_item_id, quantity, unit_price)
SELECT ticket.id, dish.id, booking.party_size, dish.price
FROM seed_bookings AS booking
JOIN orders AS ticket USING (order_number)
JOIN menu_items AS dish ON dish.name = CASE booking.visit_number % 3
    WHEN 0 THEN 'Паста'
    WHEN 1 THEN 'Стейк'
    ELSE 'Чай'
END
JOIN menu_categories AS category ON category.id = dish.category_id
    AND category.name = CASE
        WHEN booking.visit_number % 3 = 2 THEN 'Напитки'
        ELSE 'Основные блюда'
    END;

INSERT INTO payments (order_id, amount, method, paid_at)
SELECT
    ticket.id,
    item.quantity * item.unit_price,
    CASE WHEN booking.visit_number % 3 = 0 THEN 'cash' ELSE 'card' END,
    booking.starts_at + interval '1 hour'
FROM seed_bookings AS booking
JOIN orders AS ticket USING (order_number)
JOIN order_items AS item ON item.order_id = ticket.id;

UPDATE orders AS ticket
SET status = 'closed'
FROM seed_bookings AS booking
WHERE ticket.order_number = booking.order_number;

REFRESH MATERIALIZED VIEW mv_monthly_category_sales;
