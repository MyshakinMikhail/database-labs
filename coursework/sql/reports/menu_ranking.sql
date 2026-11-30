-- Источник: lab_03/analytics.sql
WITH sales AS (
    SELECT oi.menu_item_id, SUM(oi.quantity) AS portions_sold
    FROM order_items AS oi
    JOIN orders AS o ON o.id = oi.order_id
    WHERE o.status = 'closed'
    GROUP BY oi.menu_item_id
)
SELECT c.name AS category_name, mi.name AS item_name, s.portions_sold,
       CASE WHEN s.portions_sold IS NOT NULL THEN
           DENSE_RANK() OVER (PARTITION BY c.id ORDER BY s.portions_sold DESC NULLS LAST)
       END AS category_rank
FROM menu_items AS mi
JOIN menu_categories AS c ON c.id = mi.category_id
LEFT JOIN sales AS s ON s.menu_item_id = mi.id
ORDER BY c.name, category_rank NULLS LAST, mi.name
