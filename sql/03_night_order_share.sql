-- KPI 3: use the validated IST night flag for since-launch delivered orders.
SELECT 3 AS kpi_id,
       'Night delivered-order share' AS kpi_name,
       'overall' AS dimension,
       'since launch' AS dimension_value,
       SUM(CASE WHEN is_night_order = 1 THEN 1 ELSE 0 END) AS numerator,
       COUNT(*) AS denominator,
       100.0 * SUM(CASE WHEN is_night_order = 1 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0) AS result,
       '%' AS unit,
       'night delivered orders / all delivered orders since launch * 100' AS formula_or_definition
FROM orders_delivered
WHERE status = 'DELIVERED' AND is_test = 0 AND is_since_launch = 1;
