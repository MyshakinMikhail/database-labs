-- Источник: lab_02/aggregates.sql
SELECT s.full_name, COUNT(o.id) AS closed_count,
       SUM(COALESCE(t.total, 0)) AS closed_sales,
       ROUND(AVG(COALESCE(t.total, 0)), 2) AS average_check,
       MIN(COALESCE(t.total, 0)) AS min_check,
       MAX(COALESCE(t.total, 0)) AS max_check
FROM staff AS s
JOIN orders AS o ON o.staff_id = s.id
LEFT JOIN (
    SELECT order_id, SUM(quantity * unit_price) AS total
    FROM order_items
    GROUP BY order_id
) AS t ON t.order_id = o.id
WHERE o.status = 'closed'
GROUP BY s.id, s.full_name
HAVING SUM(COALESCE(t.total, 0)) >= 10000.00
ORDER BY closed_sales DESC, s.full_name
