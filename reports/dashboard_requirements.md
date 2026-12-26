# Zippto Night Owl Dashboard Requirements

**Status:** Phase 3.6 handoff specification. This document defines dashboard scope for a later phase; it does not create dashboard code, datasets, or new KPI results.

## Source-of-truth rules

- Approved KPI values must come from `data/processed/kpi_results.csv`, reconciled by `reports/sql_kpi_reconciliation.md` and `reports/sql_kpi_reconciliation_summary.csv`.
- The SQLite database is `data/processed/zippto_analytics.db`. Use only the approved analytical tables identified below; do not publish the database.
- Retain the approved KPI populations and period rules: non-test canonical delivered orders; since-launch cutoff inclusive from 2026-09-28; night = 00:00–04:00 IST; day = 04:00–24:00 IST.
- Display denominators and comparison periods where available. Label contribution margin as contribution margin, never as full-company net profit.
- KPI 6 excludes associated refunds under the approved formula. Show KPI 9 separately and label any refund-inclusive contribution view as additional analysis, not an existing metric.
- Do not expose customer-, order-, rider-, refund-transaction-, or store-level records. Dashboard values must be aggregate.

## Section A — Executive Overview

| Metric or visual | Approved source file/table | Required columns | Calculation / KPI | Chart type | Required filters | Known limitation |
|---|---|---|---|---|---|---|
| Total delivered orders | `kpi_results.csv`; `orders_delivered` | `order_id`, `status`, `is_test` | KPI 1: distinct canonical delivered order IDs | KPI card | Full observed period; test orders excluded | Full-period count, not since-launch only |
| Night order share | `kpi_results.csv`; `orders_delivered` | `order_id`, `created_at_ist`, `is_night_order`, `is_since_launch`, `is_test` | KPI 3: since-launch night delivered orders / all since-launch delivered orders | KPI card with numerator and denominator | Since launch; night 00:00–04:00 IST | Depends on the approved night window and launch cutoff |
| Night and day contribution margin per order | `kpi_results.csv`; `orders_delivered_enriched`, `store_night_costs`, `cost_parameters`, `rider_hour_costs` | `gmv`, `discount`, `delivery_fee`, `rider_cost_per_order`, period flags, `night_store_cost` | KPI 6 | Paired KPI cards or grouped bars | Since launch; night versus day | Contribution margin is not full-company net profit; refunds are separate |
| Night and day AOV | `kpi_results.csv`; `orders_delivered` | `gmv`, `order_id`, `is_night_order`, `is_since_launch`, `is_test` | KPI 4: delivered GMV / delivered order count | Paired KPI cards or grouped bars | Since launch; night versus day | Excludes refunds and discounts by approved definition |
| Main CFO decision message | `reports/decision_recommendation.md` | Narrative only | No new calculation | Text callout | No additional filter | Keep the approved recommendation distinct from observed KPI facts |

## Section B — Profitability Analysis

| Metric or visual | Approved source file/table | Required columns | Calculation / KPI | Chart type | Required filters | Known limitation |
|---|---|---|---|---|---|---|
| Night versus day contribution margin/order | `kpi_results.csv`; approved SQL query 06 | `gmv`, `discount`, `delivery_fee`, rider-cost lookup, packaging parameter, store-night costs, period flags | KPI 6: `(sum variable contribution − applicable fixed store-night cost) / delivered orders` | Paired bars with a zero reference line | Since launch; night versus day | Night includes all 912 enabled store-nights; day has no night-store charge |
| Total night contribution | `kpi_results.csv`; `orders_delivered_enriched`, `store_night_costs` | Per-order contribution inputs, period flags, `night_store_cost` | KPI 6 numerator; show the total contribution before dividing by night orders | KPI card or contribution bridge | Since launch, night | Not the company's complete net income; associated refunds are not deducted here |
| Fixed night-store cost | `store_night_costs`; `cost_parameters`; `kpi_calculation_audit.md` | `store_id`, `night_date`, `night_store_cost` | KPI 6/7 fixed-cost input: sum all enabled store-night costs | Cost card or component in a waterfall | Complete approved since-launch grid, including zero-order nights | Available enabled-store flag is assumed valid throughout the window; actual avoidability is unknown |
| Variable contribution components | `reports/kpi_calculation_audit.md`; underlying `orders_delivered_enriched`, `rider_hour_costs`, `cost_parameters` | `gmv`, `discount`, `delivery_fee`, `rider_cost_per_order`, approved packaging and gross-margin parameters | Audited KPI 6 breakdown: net revenue, rider cost, packaging, then fixed night-store cost | Waterfall or stacked contribution bridge | Since launch; separate night/day series | Components are in the audit, not a standalone validated dashboard table. Phase 4 must prepare and reconcile an aggregate source before display. Refunds remain separate. |
| Refund-inclusive economics availability | `kpi_methodology.md`; KPI 6 and KPI 9 sources | Parent order and refund linkage fields | Not an existing approved metric. Any refund-inclusive contribution calculation requires a separately defined and validated formula. | Limitation callout; no numeric chart until validated | Not applicable | Do not label KPI 6 as refund-inclusive or silently combine KPI 9 with it |

## Section C — City Performance

| Metric or visual | Approved source file/table | Required columns | Calculation / KPI | Chart type | Required filters | Known limitation |
|---|---|---|---|---|---|---|
| Four-city night contribution margin/order and order counts | `kpi_results.csv`; `orders_delivered_enriched`, `store_night_costs` | `city_normalized`, `order_id`, `gmv`, `discount`, `delivery_fee`, `rider_cost_per_order`, period flags, `night_store_cost` | KPI 7: city night contribution after that city's full enabled-store-night cost / city night delivered orders | Sorted horizontal bar with zero line; show night order count in labels or companion table | Since launch; night; canonical cities only | Allocated full costs do not necessarily equal avoidable costs. All four observed city margins are negative. Do not infer closure savings from allocation. |
| City night delivered orders | `kpi_results.csv`; `orders_delivered` | `city_normalized`, `order_id`, `is_night_order`, `is_since_launch`, `is_test` | KPI 7 denominator by city | Companion bars or data labels | Since launch; night | Counts describe volume, not incremental demand or profitability by themselves |

## Section D — Customer and Operations

| Metric or visual | Approved source file/table | Required columns | Calculation / KPI | Chart type | Required filters | Known limitation |
|---|---|---|---|---|---|---|
| Night repeat rate | `kpi_results.csv`; `orders_delivered` | `customer_id`, `order_id`, `is_night_order`, `is_since_launch`, `is_test` | KPI 8: customers with at least two distinct night orders / customers with at least one | KPI card with numerator and denominator | Since launch; night | Denominator is only customers with at least one night order; not all-customer retention. Never expose IDs. |
| Night versus day on-time delivery | `kpi_results.csv`; `orders_delivered` | `delivered_minutes`, `promised_minutes`, `is_night_order`, `is_since_launch`, `is_test` | KPI 5: delivered within/equal to promise / delivered orders | Paired bars | Since launch; night versus day | Descriptive rate; does not establish why delivery performance differs |
| Night versus day refund rate | `kpi_results.csv`; `orders_delivered`, `refund_transactions` or `refunds_by_order` | Parent `order_id`, refund `parent_order_id`, `gmv`, parent period and city | KPI 9: absolute associated negative refund GMV / delivered GMV | Paired bars with numerator and denominator | Since launch; parent order's night/day period | Rate is GMV-based, not the share of orders refunded; refund reason is not supplied |

## Section E — Experiment Analysis

| Metric or visual | Approved source file/table | Required columns | Calculation / KPI | Chart type | Required filters | Known limitation |
|---|---|---|---|---|---|---|
| Night orders per assigned user by group | `kpi_results.csv`; `experiment_assignments`, `orders_delivered_enriched` | Assignment `customer_id`, `experiment_group`; order `customer_id`, `order_id`, `is_night_order`, `is_since_launch`, `is_test` | KPI 12: qualifying night orders / all assigned users in that group; includes zero-order users | Two-group bars with group sizes and numerator/denominator | Since launch; night; free_delivery versus control | Assignment time is date-only 2026-09-28, so same-day order sequence is unknown. Observational comparison, not causal impact. |
| Observed relative lift | `kpi_results.csv`; same sources as above | Group orders/user rates | KPI 12: `(free_delivery rate / control rate − 1) × 100` | KPI card beside group bars | Same as above | Do not title or describe this as causal impact; no uncertainty interval is included |

## Section F — Store-night Utilization

| Metric or visual | Approved source file/table | Required columns | Calculation / KPI | Chart type | Required filters | Known limitation |
|---|---|---|---|---|---|---|
| Enabled-store-night coverage and zero-order nights | `store_night_costs`; `stores` | `store_id`, `night_date`, `night_delivered_order_count`, `night_enabled` | Validated coverage: 16 enabled stores × 57 dates = 912 rows; count rows with zero delivered night orders | Aggregate KPI cards; optional city-level aggregate coverage | Approved 2026-09-28 through 2026-11-23 grid | Do not display store IDs or store-level rows; enabled status is assumed constant over the grid |
| Total fixed night-store cost | `store_night_costs`; `cost_parameters` | `night_store_cost`, `store_id`, `night_date` | Sum the full grid, including zero-order store-nights; approved total ₹2,097,600 | KPI card or cost bridge | Full approved grid | Allocated cost is not necessarily avoidable cost |
| Orders per enabled store-night | `store_night_costs` | `night_delivered_order_count`, `store_id`, `night_date` | Proposed descriptive calculation: sum night delivered order counts / number of enabled-store-night rows | Aggregate KPI card or distribution | Full grid; aggregate only | Not one of the 12 approved KPI results. Phase 4 must add an independent reconciliation before displaying a value. Do not expose per-store values. |

## Public dashboard privacy specification

- Do not show customer IDs, order IDs, rider IDs, refund transaction IDs, or transaction-level records.
- Do not expose raw source datasets or the complete SQLite database.
- Publish only validated aggregate datasets with approved calculations and appropriate group sizes.
- Do not place credentials, API keys, database passwords, or other secrets in source control or dashboard configuration.
- Keep generated dashboard data separate from raw and approved analytical inputs. Review dataset redistribution rights before any public deployment.

## Phase 4 implementation gate

Before implementation, confirm source table names and columns against the delivered database, create only the aggregate dashboard datasets needed, add their validation checks, and reconcile each displayed approved KPI back to `kpi_results.csv`. Do not introduce additional measures without a documented source, formula, limitation, and validation.
