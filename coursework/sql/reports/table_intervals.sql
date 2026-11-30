-- Источник: lab_03/analytics.sql
WITH order_sequence AS (
    SELECT o.id, o.table_id, o.order_number, o.opened_at,
           LAG(o.order_number) OVER table_orders AS previous_order_number,
           LAG(o.opened_at) OVER table_orders AS previous_opened_at
    FROM orders AS o
    WINDOW table_orders AS (PARTITION BY o.table_id ORDER BY o.opened_at, o.id)
)
SELECT t.table_number, seq.order_number, seq.opened_at,
       seq.previous_order_number, seq.previous_opened_at,
       seq.opened_at - seq.previous_opened_at AS time_since_previous
FROM order_sequence AS seq
JOIN dining_tables AS t ON t.id = seq.table_id
ORDER BY t.table_number, seq.opened_at, seq.id
