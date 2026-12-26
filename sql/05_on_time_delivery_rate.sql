-- KPI 5: equality with the promise counts as on time.
SELECT 5 AS kpi_id,
       'On-time delivery percentage' AS kpi_name,
       'period_type' AS dimension,
       CASE WHEN is_night_order = 1 THEN 'night' ELSE 'day' END AS dimension_value,
       SUM(CASE WHEN delivered_minutes <= promised_minutes THEN 1 ELSE 0 END) AS numerator,
       COUNT(*) AS denominator,
       100.0 * SUM(CASE WHEN delivered_minutes <= promised_minutes THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0) AS result,
       '%' AS unit,
       'delivered_minutes <= promised_minutes; on-time / all delivered orders * 100' AS formula_or_definition
FROM orders_delivered
WHERE status = 'DELIVERED' AND is_test = 0 AND is_since_launch = 1
GROUP BY is_night_order;
