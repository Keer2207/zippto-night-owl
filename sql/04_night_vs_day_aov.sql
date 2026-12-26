-- KPI 4: AOV uses delivered GMV, without discounts or refunds.
SELECT 4 AS kpi_id,
       'Average order value' AS kpi_name,
       'period_type' AS dimension,
       CASE WHEN is_night_order = 1 THEN 'night' ELSE 'day' END AS dimension_value,
       SUM(gmv) AS numerator,
       COUNT(*) AS denominator,
       SUM(gmv) / NULLIF(COUNT(*), 0) AS result,
       'INR/order' AS unit,
       'delivered GMV / canonical delivered-order count' AS formula_or_definition
FROM orders_delivered
WHERE status = 'DELIVERED' AND is_test = 0 AND is_since_launch = 1
GROUP BY is_night_order;
