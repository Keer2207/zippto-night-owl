-- KPI 12: LEFT JOIN keeps assigned users with zero qualifying orders in denominators.
WITH group_totals AS (
    SELECT a.experiment_group,
           COUNT(DISTINCT a.customer_id) AS assigned_users,
           COUNT(DISTINCT o.order_id) AS qualifying_night_orders
    FROM experiment_assignments AS a
    LEFT JOIN orders_delivered_enriched AS o
      ON o.customer_id = a.customer_id
     AND o.status = 'DELIVERED'
     AND o.is_test = 0
     AND o.is_since_launch = 1
     AND o.is_night_order = 1
    GROUP BY a.experiment_group
),
rates AS (
    SELECT experiment_group, assigned_users, qualifying_night_orders,
           1.0 * qualifying_night_orders / NULLIF(assigned_users, 0) AS orders_per_user
    FROM group_totals
)
SELECT 12 AS kpi_id,
       'Night delivered orders per assigned user' AS kpi_name,
       'experiment_group' AS dimension,
       experiment_group AS dimension_value,
       qualifying_night_orders AS numerator,
       assigned_users AS denominator,
       orders_per_user AS result,
       'orders/user' AS unit,
       'canonical since-launch night delivered orders / all assigned customers in group' AS formula_or_definition
FROM rates
UNION ALL
SELECT 12,
       'Night orders per assigned user percent lift',
       'experiment_comparison',
       'free_delivery vs control',
       free.orders_per_user,
       control.orders_per_user,
       100.0 * (free.orders_per_user / NULLIF(control.orders_per_user, 0) - 1.0),
       '%',
       '(free_delivery rate / control rate - 1) * 100; all assigned users are group denominators'
FROM rates AS free
CROSS JOIN rates AS control
WHERE free.experiment_group = 'free_delivery'
  AND control.experiment_group = 'control';
