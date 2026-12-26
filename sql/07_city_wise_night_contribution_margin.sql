-- KPI 7: each city's complete enabled-store/night grid cost is allocated to that city.
WITH parameters AS (
    SELECT
        MAX(CASE WHEN parameter = 'gross_margin_on_goods' THEN value END) AS gross_margin,
        MAX(CASE WHEN parameter = 'packaging_cost_per_order' THEN value END) AS packaging_cost
    FROM cost_parameters
),
city_orders AS (
    SELECT e.city_normalized,
           SUM(p.gross_margin * (e.gmv - e.discount) + e.delivery_fee
               - e.rider_cost_per_order - p.packaging_cost) AS variable_contribution,
           COUNT(*) AS order_count
    FROM orders_delivered_enriched AS e CROSS JOIN parameters AS p
    WHERE e.status = 'DELIVERED' AND e.is_test = 0
      AND e.is_since_launch = 1 AND e.is_night_order = 1
    GROUP BY e.city_normalized
),
city_costs AS (
    SELECT city_normalized, SUM(night_store_cost) AS fixed_cost
    FROM store_night_costs
    GROUP BY city_normalized
),
city_results AS (
    SELECT c.city_normalized,
           c.variable_contribution - COALESCE(f.fixed_cost, 0.0) AS total_contribution,
           c.order_count,
           (c.variable_contribution - COALESCE(f.fixed_cost, 0.0)) / NULLIF(c.order_count, 0) AS cm_per_order
    FROM city_orders AS c LEFT JOIN city_costs AS f ON f.city_normalized = c.city_normalized
),
ranked AS (
    SELECT *, ROW_NUMBER() OVER (ORDER BY cm_per_order ASC, city_normalized ASC) AS city_rank
    FROM city_results
)
SELECT 7 AS kpi_id,
       'City night contribution margin per order' AS kpi_name,
       'city' AS dimension,
       city_normalized AS dimension_value,
       total_contribution AS numerator,
       order_count AS denominator,
       cm_per_order AS result,
       'INR/order' AS unit,
       'rank=' || city_rank || '; city variable contribution less all city enabled store-night costs, divided by night orders' AS formula_or_definition
FROM ranked
UNION ALL
SELECT 7,
       'City with most negative night contribution margin',
       'most_negative_city',
       city_normalized,
       total_contribution,
       order_count,
       cm_per_order,
       'INR/order',
       'city with lowest unrounded KPI 7 contribution margin per night order'
FROM ranked
WHERE city_rank = 1;
