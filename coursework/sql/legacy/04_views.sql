-- Источник: lab_03/views.sql
CREATE OR REPLACE VIEW v_order_overview AS
WITH item_totals AS (
    SELECT order_id, SUM(quantity * unit_price) AS order_total
    FROM order_items
    GROUP BY order_id
),
payment_totals AS (
    SELECT order_id, SUM(amount) AS paid_total
    FROM payments
    GROUP BY order_id
)
SELECT o.id AS order_id, o.order_number, t.table_number,
       s.full_name AS staff_name, o.opened_at, o.status,
       COALESCE(i.order_total, 0) AS order_total,
       COALESCE(p.paid_total, 0) AS paid_total,
       CASE WHEN o.status = 'cancelled' THEN 0
            ELSE GREATEST(COALESCE(i.order_total, 0) - COALESCE(p.paid_total, 0), 0)
       END AS outstanding
FROM orders AS o
JOIN dining_tables AS t ON t.id = o.table_id
JOIN staff AS s ON s.id = o.staff_id
LEFT JOIN item_totals AS i ON i.order_id = o.id
LEFT JOIN payment_totals AS p ON p.order_id = o.id;

CREATE OR REPLACE VIEW v_payment_contributions AS
SELECT o.id AS order_id, o.order_number, p.id AS payment_id,
       p.paid_at, p.method, p.amount AS payment_amount,
       COUNT(*) OVER order_payments AS payment_count,
       SUM(p.amount) OVER order_payments AS order_paid_total,
       ROUND(100 * p.amount / NULLIF(SUM(p.amount) OVER order_payments, 0), 2)
           AS payment_share_percent
FROM payments AS p
JOIN orders AS o ON o.id = p.order_id
WHERE o.status = 'closed'
WINDOW order_payments AS (PARTITION BY p.order_id);

CREATE OR REPLACE VIEW v_available_menu_items AS
SELECT id, category_id, name, price, is_available
FROM menu_items
WHERE is_available
WITH CHECK OPTION;

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_monthly_category_sales AS
SELECT date_trunc('month', o.opened_at AT TIME ZONE 'Europe/Moscow')::DATE
           AS month_start,
       c.id AS category_id, c.name AS category_name,
       COUNT(DISTINCT o.id) AS orders_count,
       SUM(oi.quantity) AS portions_sold,
       SUM(oi.quantity * oi.unit_price) AS sales_amount
FROM orders AS o
JOIN order_items AS oi ON oi.order_id = o.id
JOIN menu_items AS mi ON mi.id = oi.menu_item_id
JOIN menu_categories AS c ON c.id = mi.category_id
WHERE o.status = 'closed'
GROUP BY month_start, c.id, c.name
WITH NO DATA;

REFRESH MATERIALIZED VIEW mv_monthly_category_sales;
