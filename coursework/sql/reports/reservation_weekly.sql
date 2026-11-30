WITH visits AS (
    SELECT date_trunc('week', r.starts_at AT TIME ZONE 'Europe/Moscow')::date AS week,
           r.id, r.status, o.id AS order_id, o.status AS order_status
    FROM reservations r LEFT JOIN orders o ON o.reservation_id = r.id
), receipts AS (
    SELECT order_id, sum(amount) AS paid FROM payments GROUP BY order_id
), weekly AS (
    SELECT week, count(*) AS bookings, count(*) FILTER (WHERE status IN ('seated','completed')) AS arrived,
           count(*) FILTER (WHERE status = 'no_show') AS no_shows,
           count(*) FILTER (WHERE order_status = 'closed') AS settled,
           round(avg(paid) FILTER (WHERE order_status = 'closed'), 2) AS average_check
    FROM visits LEFT JOIN receipts USING (order_id) GROUP BY week
)
SELECT *, round(100.0 * arrived / bookings, 2) AS arrival_percent FROM weekly ORDER BY week DESC
