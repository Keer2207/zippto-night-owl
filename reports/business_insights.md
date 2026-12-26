# Zippto Night Owl: Business Insights

## Executive readout

**Observed:** Under the approved cost model, since-launch night orders have a negative contribution margin of **₹22.78 per delivered order**. Day orders have a positive contribution margin of **₹97.17 per delivered order**. Night orders account for **16.89%** of since-launch delivered orders.

**Interpretation:** The current evidence does not support an unconditional night-service expansion. It also does not, by itself, support a blanket shutdown: the night cohort has an **85.72% repeat rate among customers who ordered at night**, and night on-time delivery is **80.31%**, above the daytime **66.58%** result. Those customer and service signals should be considered alongside the negative unit economics.

**Decision boundary:** KPI 6 is contribution margin under specified inputs, not full-company net profit. It uses 22% gross margin on goods, delivery fees, hourly rider cost, ₹7 packaging per order, and the complete enabled-store-night cost grid. Associated refunds are reported separately under KPI 9 and are not deducted in the KPI 6 formula. A final CFO decision should use a reconciled all-in view before changing the footprint.

## Findings by business theme

### 1. Overall night-service economics — KPI 6

**Observed result:** Night contribution margin is **-₹22.78 per delivered order**. The total night contribution numerator is **-₹668,313.43** across **29,343** since-launch night delivered orders.

**Comparison:** Day contribution margin is **+₹97.17 per delivered order** across **144,383** since-launch day delivered orders.

**Interpretation:** At the approved rates and costs, night orders do not cover their modeled variable costs and the full night-store cost allocation. The model charges **₹2,300 per enabled store-night** for all **912** enabled store-nights, including **16** with zero night orders. The fixed night-store charge totals **₹2,097,600** in the audited window.

**What this cannot prove:** This is not a complete P&L. It does not establish total company profit or loss, and the approved KPI 6 formula does not net associated refunds into contribution margin. It also assumes the current `night_enabled` status applied throughout the full launch window because store enablement history is unavailable.

### 2. Night versus day order economics — KPIs 3, 4, and 6

**Observed results:** Night orders are **16.89%** of since-launch delivered orders. Night AOV is **₹475.08**, compared with **₹575.30** during the day. Night contribution margin is **-₹22.78 per order**, compared with **+₹97.17** during the day.

**Interpretation:** Night is a smaller part of delivered volume and has lower average GMV per order as well as negative modeled contribution. Daytime economics are materially stronger under the same approved framework.

**What this cannot prove:** These comparisons do not isolate why night economics differ. The results do not establish whether the difference is driven by basket composition, customer mix, discounts, store utilization, rider costs, or another factor. They are descriptive comparisons, not causal estimates.

### 3. City-level night economics — KPI 7

| City | Night contribution margin per delivered order | Night delivered orders |
|---|---:|---:|
| Bengaluru | -₹2.68 | 10,070 |
| Mumbai | -₹10.43 | 8,973 |
| Gurugram | -₹52.41 | 5,239 |
| Hyderabad | -₹53.96 | 5,061 |

**Observed:** All four city-level night margins are negative after allocating that city's full enabled-store-night costs. Bengaluru is closest to zero; Hyderabad is lowest per order. The city cost allocation is ₹524,400 per city for the audited period.

**Interpretation:** A uniform network decision could obscure meaningful city differences. Bengaluru and Mumbai warrant a different diagnostic priority from Gurugram and Hyderabad, while none currently has positive KPI 7 margin.

**What this cannot prove:** These city figures do not show that closing or expanding a city would improve company results. They use allocated fixed costs and do not identify local causes or what costs would actually be avoidable after a footprint change. The city result ranks contribution per night order; total city contribution amounts are not the ranking measure.

### 4. Night customer repeat behavior — KPI 8

**Observed result:** Night repeat rate is **85.72%**: **7,687** repeat customers among **8,968** customers with at least one delivered night order since launch.

**Interpretation:** Many customers who entered the observed night-order population placed at least two distinct night orders. Repeat behavior is a positive engagement signal to weigh against the negative margin.

**What this cannot prove:** This is conditional on a customer already having at least one qualifying night order. It is not a retention rate for all assigned users, does not show why customers repeated, and does not show that repeat customers are profitable.

### 5. Night delivery performance — KPI 5

**Observed results:** Night on-time delivery is **80.31%** (**23,566 / 29,343**). Day on-time delivery is **66.58%** (**96,136 / 144,383**).

**Interpretation:** Night deliveries met or beat the promised minutes more often than daytime deliveries in this dataset. Night service is not showing a worse on-time result against this benchmark.

**What this cannot prove:** The comparison does not identify the operating reason for the difference, account for unobserved service-quality measures, or show that night operations caused better on-time performance.

### 6. Night refund behavior — KPI 9

**Observed results:** Night refund rate is **2.73%**, compared with **1.83%** during the day. The approved measure is absolute associated negative refund GMV divided by delivered-order GMV; each refund is assigned to its delivered parent's period, and multiple refund transactions are included.

**Interpretation:** Refund exposure is higher as a share of GMV for night orders. This deserves investigation alongside the contribution result, especially because the KPI 6 contribution formula reports refunds separately.

**What this cannot prove:** The rate does not explain why refunds occurred, whether they were preventable, or how refund causes differ by city or service issue. It is not a count of refunded orders.

### 7. Free-delivery experiment comparison — KPI 12

**Observed results:** Free-delivery assignments averaged **0.746706** since-launch night delivered orders per assigned user; control assignments averaged **0.650129**. The observed relative lift is **14.85%**. Denominators include all **21,098** free-delivery and **20,902** control assignees, including users with zero qualifying orders.

**Interpretation:** The free-delivery group had a higher observed night-order rate per assigned customer in this dataset.

**What this cannot prove:** Do not treat the difference as causal impact. All `assigned_at` values are date-only **2026-09-28**, with no time or timezone. The data cannot establish whether each order placed that day occurred after assignment. The reported lift also does not state whether the difference is statistically distinguishable from chance; no uncertainty estimate is part of the approved KPI result.

## Business and analytical limits

- The night definition is 00:00–04:00 IST; day is 04:00–24:00 IST. These findings do not describe every possible meaning of “late night.”
- The since-launch window represented in the analysis runs from 28 September through 23 November 2026, covering 57 calendar nights for the enabled-store cost grid.
- The contribution calculation applies the approved 22% gross margin, ₹7 packaging cost, source-mapped rider costs for all 24 hours, and ₹2,300 per enabled store-night. Other company costs are outside this KPI.
- KPI 6 does not incorporate associated refunds; KPI 9 shows refund rates separately. The CFO should request a refund-inclusive contribution view before treating KPI 6 as all-in economics.
- Store enablement history is unavailable. The methodology assumes the available enabled-store flag applies over the full grid.
- The experiment assignment data has date-only timing. No causal claim is supported by KPI 12.
- The reported KPIs are aggregate or city-level summaries. They do not provide a reason-coded refund analysis, store-level causal explanation, or forecast.

## Evidence references

The numeric results above are taken from `data/processed/kpi_results.csv` and the approved detail in `reports/kpi_calculation_audit.md`. SQL reconciled to the approved Python result rows in `reports/sql_kpi_reconciliation.md`. Definitions and caveats follow `reports/kpi_methodology.md`, `reports/analysis_dataset_preparation_audit.md`, and `reports/experiment_assignment_timing_audit.md`.
