-- KPI 10: use the approved exact full-row cleaning audit value.
SELECT 10 AS kpi_id,
       'Exact duplicate full rows removed' AS kpi_name,
       'overall' AS dimension,
       'raw orders' AS dimension_value,
       metric_value AS numerator,
       NULL AS denominator,
       CAST(metric_value AS REAL) AS result,
       'rows' AS unit,
       'approved exact full-row duplicate count from cleaning audit; repeated IDs alone are not duplicates' AS formula_or_definition
FROM approved_audit_metrics
WHERE metric_name = 'exact_full_row_duplicates_removed';
