-- Источник: lab_02/subqueries.sql
SELECT o.order_number, s.full_name, t.total AS unpaid_amount
FROM orders AS o
JOIN staff AS s ON s.id = o.staff_id
JOIN (
    SELECT order_id, SUM(quantity * unit_price) AS total
    FROM order_items
    GROUP BY order_id
) AS t ON t.order_id = o.id
WHERE o.status = 'closed'
  AND NOT EXISTS (SELECT 1 FROM payments AS p WHERE p.order_id = o.id)
ORDER BY o.opened_at, o.order_number
