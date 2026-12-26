-- KPI 9: every transaction is attributed to its delivered parent order's period.
WITH eligible_parents AS (
    SELECT order_id, is_night_order, gmv
    FROM orders_delivered
    WHERE status = 'DELIVERED' AND is_test = 0 AND is_since_launch = 1
),
refunds_by_parent AS (
    SELECT parent_order_id, SUM(gmv) AS negative_refund_gmv
    FROM refund_transactions
    GROUP BY parent_order_id
)
SELECT 9 AS kpi_id,
       'Refund rate' AS kpi_name,
       'period_type' AS dimension,
       CASE WHEN p.is_night_order = 1 THEN 'night' ELSE 'day' END AS dimension_value,
       SUM(ABS(COALESCE(r.negative_refund_gmv, 0.0))) AS numerator,
       SUM(p.gmv) AS denominator,
       100.0 * SUM(ABS(COALESCE(r.negative_refund_gmv, 0.0))) / NULLIF(SUM(p.gmv), 0) AS result,
       '%' AS unit,
       'absolute associated refund GMV / eligible delivered-order GMV * 100; assigned by parent period' AS formula_or_definition
FROM eligible_parents AS p
LEFT JOIN refunds_by_parent AS r ON r.parent_order_id = p.order_id
GROUP BY p.is_night_order;
