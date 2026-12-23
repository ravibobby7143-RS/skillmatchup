WITH paid_jan AS (
SELECT id, customer_id FROM orders WHERE status = 'paid' AND day >= '2026-01-01' AND day < '2026-02-01'),
item_totals AS (SELECT order_id, SUM(qty * price_cents) AS gross_cents FROM items GROUP BY order_id),
refund_totals AS (SELECT order_id, SUM(cents) AS refund_cents FROM refunds GROUP BY order_id),
order_net AS (SELECT p.id, p.customer_id, COALESCE(i.gross_cents, 0) - COALESCE(r.refund_cents, 0) AS net_cents FROM paid_jan p LEFT JOIN item_totals i ON i.order_id = p.id LEFT JOIN refund_totals r ON r.order_id = p.id),
customer_totals AS (SELECT customer_id, COUNT(*) AS paid_orders, SUM(net_cents) AS net_cents FROM order_net GROUP BY customer_id)
SELECT c.id AS customer_id, c.name AS name, COALESCE(t.paid_orders, 0) AS paid_orders_jan_2026, COALESCE(t.net_cents, 0) AS net_cents FROM customers c LEFT JOIN customer_totals t ON t.customer_id = c.id ORDER BY net_cents DESC, c.name, c.id ;
