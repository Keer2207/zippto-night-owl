-- KPI 1: count one canonical delivered business event per order ID.
SELECT 1 AS kpi_id,
       'Total canonical delivered orders' AS kpi_name,
       'overall' AS dimension,
       'all weeks' AS dimension_value,
       COUNT(DISTINCT order_id) AS numerator,
       NULL AS denominator,
       CAST(COUNT(DISTINCT order_id) AS REAL) AS result,
       'orders' AS unit,
       'count distinct canonical delivered order_id; exclude test/refund rows' AS formula_or_definition
FROM orders_delivered
WHERE status = 'DELIVERED' AND is_test = 0;
