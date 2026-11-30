-- Источник: lab_03/analytics.sql
SELECT order_number, payment_id, paid_at, method, payment_amount,
       payment_count, order_paid_total, payment_share_percent
FROM v_payment_contributions
ORDER BY order_number, paid_at, payment_id
