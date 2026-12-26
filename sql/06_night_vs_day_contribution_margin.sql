-- KPI 6: subtract all enabled store-night rows once from aggregate night margin.
WITH parameters AS (
    SELECT
        MAX(CASE WHEN parameter = 'gross_margin_on_goods' THEN value END) AS gross_margin,
        MAX(CASE WHEN parameter = 'packaging_cost_per_order' THEN value END) AS packaging_cost
    FROM cost_parameters
),
order_contribution AS (
    SELECT e.is_night_order,
           (p.gross_margin * (e.gmv - e.discount) + e.delivery_fee
            - e.rider_cost_per_order - p.packaging_cost) AS contribution
    FROM orders_delivered_enriched AS e
    CROSS JOIN parameters AS p
    WHERE e.status = 'DELIVERED' AND e.is_test = 0 AND e.is_since_launch = 1
),
period_totals AS (
    SELECT is_night_order, SUM(contribution) AS variable_contribution, COUNT(*) AS order_count
    FROM order_contribution
    GROUP BY is_night_order
),
fixed_cost AS (
    SELECT SUM(night_store_cost) AS total_cost FROM store_night_costs
)
SELECT 6 AS kpi_id,
       'Contribution margin per delivered order' AS kpi_name,
       'period_type' AS dimension,
       CASE WHEN p.is_night_order = 1 THEN 'night' ELSE 'day' END AS dimension_value,
       p.variable_contribution - CASE WHEN p.is_night_order = 1 THEN f.total_cost ELSE 0.0 END AS numerator,
       p.order_count AS denominator,
       (p.variable_contribution - CASE WHEN p.is_night_order = 1 THEN f.total_cost ELSE 0.0 END)
           / NULLIF(p.order_count, 0) AS result,
       'INR/order' AS unit,
       '[(0.22*(GMV-discount)+delivery_fee-rider_cost-INR 7) total minus all night store costs] / delivered order count' AS formula_or_definition
FROM period_totals AS p CROSS JOIN fixed_cost AS f;
