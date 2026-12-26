# Zippto Night Owl KPI definitions and calculation methodology

This document defines how the 12 business questions will be answered in a later analysis phase. It does **not** calculate KPI results.

## Common rules

- **Analysis timezone:** `Asia/Kolkata` (IST). Use the cleaned timezone-aware `created_at_ist` field.
- **Night:** local IST time from 00:00 inclusive to 04:00 exclusive (hours 0, 1, 2, and 3).
- **Day:** local IST time from 04:00 inclusive to the next midnight exclusive.
- **Launch date:** 28 September 2026, inclusive.
- **Since launch:** `created_at_ist >= 2026-09-28 00:00:00+05:30`.
- **Test orders:** Exclude test orders from business KPIs.
- **Operational population:** Delivered business orders, except KPI 10 and KPI 11, which explicitly describe data-quality/source rows.
- **Repeated IDs:** The Phase 3.1 investigation compared all 2,569 repeated IDs across customer, store, rider, status, financial fields, normalized city, and normalized IST timestamp. All groups matched on those business fields. For operational KPIs, count one canonical business event per non-refund `order_id`; keep source rows/provenance available for audit. Do not collapse refunds by ID.
- **Refunds:** Refunds are separate negative financial rows. Their source IDs end in `-R`; `parent_order_id` links them to a delivered order. Aggregate all refund rows for a parent when calculating financial measures, but never count refund rows as delivered orders.
- **Numerical and undefined cases:** Percentages use 100 times numerator divided by denominator. If a denominator is zero, report the KPI as undefined rather than infinity or zero. City rankings use unrounded values and display rounded values only after ranking.

## KPI 1 — Total delivered orders after cleaning

- **Business question:** How many delivered orders are there after cleaning across all 16 weeks?
- **Population and filters:** Non-test records with status `DELIVERED`, across the full available data period. Resolve repeated non-refund IDs to one canonical business event as described above.
- **Numerator:** Not applicable.
- **Denominator:** Not applicable.
- **Formula:** Count distinct canonical `order_id` values among delivered business orders.
- **Required columns:** `order_id`, `status`, `is_test` (or the pre-filtered business dataset), and the repeated-ID audit decision.
- **Assumptions and edge cases:** Refund rows are not delivered orders. Repeated delivered records with identical checked business values describe one business event and contribute one order.

## KPI 2 — Net GMV by city since launch

- **Business question:** What is net GMV by city since launch, ranked from highest to lowest?
- **Population and filters:** Canonical, non-test delivered parent orders with `created_at_ist` at or after launch. Associate refund rows by `parent_order_id` and assign them to the parent order’s normalized city and time period.
- **Numerator:** Not applicable.
- **Denominator:** Not applicable.
- **Formula:** By canonical city, sum delivered-order `gmv` minus the sum of associated refund GMV magnitudes. Equivalently, when refund GMV is stored negative, `sum(delivered GMV) + sum(negative refund GMV)`.
- **Required columns:** `order_id`, `parent_order_id`, `status`, `gmv`, `city_normalized`, `created_at_ist`, `is_test`.
- **Assumptions and edge cases:** Do not subtract `discount`; the question defines net GMV as GMV minus refunds. Aggregate multiple refunds per parent, do not discard them, and do not count a refund as an order.

## KPI 3 — Night order share since launch

- **Business question:** What share of delivered orders since launch were placed at night?
- **Population and filters:** Canonical non-test delivered orders created since launch.
- **Numerator:** Count of delivered orders with IST creation hour 0–3.
- **Denominator:** Count of all delivered orders since launch.
- **Formula:** `night delivered orders / all delivered orders since launch * 100`.
- **Required columns:** `order_id`, `status`, `is_test`, `created_at_ist`.
- **Assumptions and edge cases:** Classify by order creation time in IST. Each canonical order appears once.

## KPI 4 — Average order value

- **Business question:** What is average GMV per delivered order for night and day since launch?
- **Population and filters:** Canonical non-test delivered orders created since launch, calculated separately for night and day.
- **Numerator:** Sum of delivered-order `gmv` in the period.
- **Denominator:** Count of canonical delivered orders in that period.
- **Formula:** `sum(delivered-order GMV) / delivered-order count`.
- **Required columns:** `order_id`, `status`, `is_test`, `created_at_ist`, `gmv`.
- **Assumptions and edge cases:** Refund rows and discounts are excluded from AOV as defined. Report undefined when a period has no delivered orders.

## KPI 5 — On-time delivery percentage

- **Business question:** What percentage of night and day delivered orders met the promise since launch?
- **Population and filters:** Canonical non-test delivered orders created since launch, separately by IST day/night period.
- **Numerator:** Orders where `delivered_minutes <= promised_minutes`.
- **Denominator:** All delivered orders in that period.
- **Formula:** `on-time delivered orders / all delivered orders in period * 100`.
- **Required columns:** `order_id`, `status`, `is_test`, `created_at_ist`, `delivered_minutes`, `promised_minutes`.
- **Assumptions and edge cases:** Missing or invalid delivery minutes must be reported and not silently counted as on-time. Phase 2.5 validation found no delivered rows with missing or invalid delivery-minute values.

## KPI 6 — Contribution margin per order

- **Business question:** What is contribution margin per delivered order for night and day since launch?
- **Population and filters:** Canonical non-test delivered orders created since launch. Compute night and day separately.
- **Numerator:** Total contribution margin for the period.
- **Denominator:** Canonical delivered-order count in that period.
- **Formula:**

  `net revenue per order = 0.22 * (GMV - discount) + delivery_fee`

  `order contribution before fixed night-store cost = net revenue - rider cost - packaging cost`

  `CM per order = (sum(order contribution) - applicable night-store operating costs) / delivered-order count`

- **Required columns and inputs:** `order_id`, `status`, `is_test`, `created_at_ist`, `store_id`, `city_normalized`, `gmv`, `discount`, `delivery_fee`, all 24 `hour`/`rider_cost_per_order` entries from `data/raw/source_files/cost_rider_by_hour.csv`, and `gross_margin_on_goods`, `packaging_cost_per_order`, and `night_store_cost_per_store_per_night_inr` from `data/raw/source_files/cost_sheet.json`.
- **Assumptions and edge cases:** Use the cost-sheet gross margin of **22%**: net revenue is `0.22 * (GMV - discount) + delivery_fee`. Packaging is **₹7** for every delivered order. Night-store expense is **₹2,300 per enabled store per calendar night** and is charged to night contribution, not day contribution. Use all 24 hourly entries in `cost_rider_by_hour.csv`: 00–03 ₹58, 04–05 ₹42, 06–21 ₹34, and 22–23 ₹42. Do not replace the file-based lookup with a partial-hour mapping.

  There are 16 enabled stores (four in each of four cities). Include every enabled store-night from 28 September 2026 through the last observed date in the eligible since-launch data, even if no orders occurred. Build the complete enabled-store × calendar-night grid first, then attach night orders; empty store-nights still incur ₹2,300. Divide total night margin, after all such costs, by all night delivered orders. This makes the fixed-cost numerator include zero-order store-nights rather than allocating costs only across active nights. Assume the available `night_enabled` flag applies throughout this launch window because no store enablement history is supplied.

## KPI 7 — City with the most negative night contribution margin per order

- **Business question:** Which city has the lowest (most negative) night contribution margin per delivered order?
- **Population and filters:** Canonical non-test night delivered orders since launch, grouped by `city_normalized`.
- **Numerator:** City night contribution total: each city’s order revenue less rider and packaging costs, less ₹2,300 for every enabled store-night in that city, including zero-order nights.
- **Denominator:** That city’s canonical night delivered-order count.
- **Formula:** `city night contribution total / city night delivered-order count`; select the lowest unrounded value.
- **Required columns:** KPI 6 columns plus `city_normalized` and store-level `night_enabled`.
- **Assumptions and edge cases:** Apply the full enabled-store × calendar-night grid per city over the KPI 6 date window. A city with zero night orders has an undefined per-order margin and cannot be ranked as a numeric value; report it separately.

## KPI 8 — Night repeat rate

- **Business question:** Of customers with at least one delivered night order since launch, what percentage placed two or more?
- **Population and filters:** Non-test customers with at least one canonical delivered night order since launch.
- **Numerator:** Eligible customers with at least two distinct canonical delivered night `order_id` values.
- **Denominator:** All eligible customers with at least one such order.
- **Formula:** `repeat customers / eligible customers * 100`.
- **Required columns:** `customer_id`, `order_id`, `status`, `is_test`, `created_at_ist`.
- **Assumptions and edge cases:** Repeated rows for the same canonical order count once. Refund rows do not count as orders. A customer with exactly one qualifying order is eligible but not a repeat customer.

## KPI 9 — Refund rate

- **Business question:** What is refunded GMV as a percentage of GMV for night and day since launch?
- **Population and filters:** Canonical non-test delivered parent orders created since launch, separately classified by the parent order’s IST time period. Include refund rows associated to those parents, including refunds recorded after launch when they belong to an eligible parent.
- **Numerator:** Absolute magnitude of all negative refund GMV associated with parents in the period (sum the negative-valued rows, then take the absolute value).
- **Denominator:** Sum of delivered-order GMV for canonical parent orders in that period.
- **Formula:** `absolute associated refunded GMV / delivered-order GMV * 100`.
- **Required columns:** Delivered `order_id`, refund `parent_order_id`, `status`, `gmv`, `is_test`, and parent `created_at_ist`.
- **Assumptions and edge cases:** The source stores refunds as negative GMV. Use the parent order’s day/night period, not the refund row timestamp. Aggregate every refund for each parent, preserve multiple refund records, and do not count refunds in the denominator as orders. This rate uses GMV before discounts.

## KPI 10 — Duplicate order rows removed

- **Business question:** How many duplicate order rows were removed during cleaning?
- **Population and filters:** Raw `orders.csv`, all weeks and all source rows.
- **Numerator:** Not applicable.
- **Denominator:** Not applicable.
- **Formula:** Count exact full-row duplicates removed from raw orders. This is `raw row count - rows remaining after exact full-row deduplication`.
- **Required columns:** All original columns in `orders.csv`, plus the Phase 2.4 cleaning audit counts.
- **Assumptions and edge cases:** This counts only exact full-row duplicates. Repeated `order_id` values with distinct source metadata were preserved and are not included as removed rows. Refund rows are not removed by parent linkage.

## KPI 11 — Raw rows stamped in UTC

- **Business question:** How many raw rows have timestamps stamped in UTC?
- **Population and filters:** All rows in original `orders.csv`.
- **Numerator:** Not applicable.
- **Denominator:** Not applicable.
- **Formula:** Count raw `created_at` values ending in `Z`; cross-check that these are the legacy POS UTC records.
- **Required columns:** Raw `created_at`, `source_system`.
- **Assumptions and edge cases:** Count source rows, not distinct orders, so exact duplicates remain in this raw-data count. Do not count converted `created_at_ist` timestamps as UTC.

## KPI 12 — Experiment night orders per assigned user

- **Business question:** Since launch, how many night orders per assigned user did the free-delivery and control groups place, and what was the percent lift?
- **Population and filters:** Non-test canonical delivered night orders since launch, linked to each customer’s validated experiment assignment. Include every assigned customer in the denominator, including customers with zero qualifying orders. The timing audit found 42,000 unique assignments, all recorded on 2026-09-28, the inclusive launch date.
- **Numerator:** For each group, count canonical qualifying night orders belonging to assigned customers.
- **Denominator:** Distinct customers assigned to that group, including zero-order users: `free_delivery` has 21,098 assigned customers and `control` has 20,902. The timing audit found no missing or invalid dates, duplicate customer assignments, or assignments on later calendar dates.
- **Formula:**

  `night orders per assigned user = qualifying night orders / assigned users`

  `% lift = (free_delivery orders per assigned user / control orders per assigned user - 1) * 100`

- **Required columns:** `order_id`, `customer_id`, `status`, `is_test`, `created_at_ist`, `experiment_group`, and assignment customer ID.
- **Assumptions and edge cases:** The Phase 2.5 validation checks assignment uniqueness and customer references. `assigned_at` is date-only (`2026-09-28`) with no time-of-day or timezone, so the data cannot establish whether a particular launch-day order occurred before or after assignment. Retain all 42,000 customers for the stated date-based cohort denominator because the launch date is inclusive, and flag this limitation; do not invent assignment times or silently exclude users. If causal attribution within 28 September is required, obtain precise assignment timestamps or approve a separate sensitivity rule. Do not divide by only customers who placed an order. If the control rate is zero, report lift as undefined. Refund rows do not count as night orders. See `reports/experiment_assignment_timing_audit.md` for the evidence.

## Repeated-ID and refund safeguards

The Phase 3.1 repeated-field audit is a methodology check, not a KPI calculation. It found identical checked business fields across repeated groups, supporting one canonical event per non-refund ID for operational counting. It also found repeated refund IDs; those are explicitly excluded from that canonicalization rule. Financial KPIs aggregate refund rows by parent order without deleting or merging the source refund records.
