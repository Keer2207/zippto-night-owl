# Decision Recommendation: Night-Service Review

## Decision requested

**Recommendation — hold expansion and blanket shutdown decisions; continue with a controlled, city-aware review using the current footprint while validating all-in economics.** This balances the negative contribution evidence against repeat-customer and on-time-delivery signals. It is a proposed action, not an observed KPI result.

## Observed facts

- **KPI 6:** Night contribution margin is -₹22.78 per delivered order (-₹668,313.43 total over 29,343 since-launch night orders). Day contribution margin is +₹97.17 per order.
- **KPI 3:** Night is 16.89% of since-launch delivered orders.
- **KPI 4:** Night AOV is ₹475.08; day AOV is ₹575.30.
- **KPI 7:** City night contribution margin per order is Bengaluru -₹2.68, Mumbai -₹10.43, Gurugram -₹52.41, Hyderabad -₹53.96. All are below zero under the approved model.
- **KPI 8:** 85.72% of the 8,968 customers with at least one delivered night order placed at least two distinct night orders.
- **KPI 5:** Night on-time delivery is 80.31%; day is 66.58%.
- **KPI 9:** Night refund rate is 2.73%; day is 1.83%.
- **KPI 12:** Free-delivery assigned users recorded 0.746706 night orders per user; control recorded 0.650129; observed lift is 14.85%. All 42,000 assigned users remain in the denominator, including zero-order users.

## Interpretation and trade-offs

Night service loses contribution under the approved modeled inputs, while night repeat and on-time performance are favorable relative to their stated comparison populations. These signals support a measured review rather than assuming either that demand growth will solve the loss or that the service has no customer value.

City results support differentiated diagnosis, not an automatic closure rule. Bengaluru and Mumbai are closer to zero than Gurugram and Hyderabad, but all four city margins are negative. City KPI 7 allocates each city's full enabled-store-night costs, including zero-order nights; it does not prove how much cost would be avoided by changing the footprint.

The free-delivery result is an assigned-group association, not a causal estimate. `assigned_at` has date-only precision on 28 September 2026, so the sequence of an order and assignment within that day is unknown. The existing result also contains no uncertainty interval or significance test.

## Proposed actions

1. Keep the current footprint decision reversible and pause net expansion until the review is complete. Avoid a blanket shutdown based only on aggregate CM/order.
2. Build an all-in, parent-linked contribution view that includes refunds and confirms the full set of decision-relevant costs. KPI 6 currently reports refunds separately under KPI 9.
3. Examine store-night utilization and cost avoidability by city, beginning with Gurugram and Hyderabad. Compare any proposal with Bengaluru and Mumbai without assuming their current losses can be eliminated.
4. Run an instrumented free-delivery test with precise assignment timestamps and a documented assignment protocol. Evaluate incremental orders together with contribution after discounts, refunds, and service costs.
5. Before the next decision, pre-agree review dates and financial/customer-service thresholds. No thresholds or expected improvements are supplied by the current evidence.

## CFO monitoring set

- Contribution per night order and total night contribution, both before and after associated refunds.
- Night delivered orders and orders per enabled store-night, with zero-order nights retained.
- AOV, discounts, delivery fees, rider cost, packaging cost, and fixed store-night cost.
- Parent-linked refund rate and refund reason, by city and night/day period.
- On-time delivery and night repeat rate, with their denominators shown.
- Experiment orders per assigned user, group sizes, assignment timing, and contribution after offer costs.

## Limitations

The contribution result is not full-company net profit. The approved model uses a 22% gross margin, ₹7 packaging per delivered order, source-based rider costs, and ₹2,300 per enabled store-night. It assumes the available night-enabled flags apply across the full 28 September–23 November 2026 window because enablement history is unavailable. KPI 12's date-only assignments prevent launch-day sequencing and causal attribution. No forecasts, projected savings, or business improvements are asserted.
