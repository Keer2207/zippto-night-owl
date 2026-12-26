-- KPI 2: refund transactions inherit the city of their delivered parent order.
WITH launched_orders AS (
    SELECT order_id, city_normalized, gmv
    FROM orders_delivered
    WHERE status = 'DELIVERED' AND is_test = 0 AND is_since_launch = 1
),
refunds_by_parent AS (
    SELECT parent_order_id, SUM(gmv) AS negative_refund_gmv
    FROM refund_transactions
    GROUP BY parent_order_id
)
SELECT 2 AS kpi_id,
       'Net GMV by city since launch' AS kpi_name,
       'city' AS dimension,
       o.city_normalized AS dimension_value,
       SUM(o.gmv) + SUM(COALESCE(r.negative_refund_gmv, 0.0)) AS numerator,
       NULL AS denominator,
       SUM(o.gmv) + SUM(COALESCE(r.negative_refund_gmv, 0.0)) AS result,
       'INR' AS unit,
       'delivered GMV plus associated negative refund GMV; refunds attributed by parent order city' AS formula_or_definition
FROM launched_orders AS o
LEFT JOIN refunds_by_parent AS r ON r.parent_order_id = o.order_id
GROUP BY o.city_normalized;
