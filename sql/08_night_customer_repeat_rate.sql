-- KPI 8: each customer and order ID is counted once in the night cohort.
WITH customer_orders AS (
    SELECT customer_id, COUNT(DISTINCT order_id) AS night_orders
    FROM orders_delivered
    WHERE status = 'DELIVERED' AND is_test = 0
      AND is_since_launch = 1 AND is_night_order = 1
    GROUP BY customer_id
)
SELECT 8 AS kpi_id,
       'Night repeat rate' AS kpi_name,
       'overall' AS dimension,
       'since launch' AS dimension_value,
       SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS numerator,
       COUNT(*) AS denominator,
       100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0) AS result,
       '%' AS unit,
       'eligible customers with >=2 distinct delivered night order IDs / eligible customers * 100' AS formula_or_definition
FROM customer_orders;
