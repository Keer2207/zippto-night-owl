-- KPI 11: count original raw source strings, not converted analysis timestamps.
SELECT 11 AS kpi_id,
       'Raw rows stamped in UTC' AS kpi_name,
       'overall' AS dimension,
       'raw orders' AS dimension_value,
       SUM(CASE WHEN trim(created_at) GLOB '*Z' THEN 1 ELSE 0 END) AS numerator,
       NULL AS denominator,
       CAST(SUM(CASE WHEN trim(created_at) GLOB '*Z' THEN 1 ELSE 0 END) AS REAL) AS result,
       'rows' AS unit,
       'count raw created_at values ending in Z; all must be legacy_pos' AS formula_or_definition
FROM raw_orders_audit;
