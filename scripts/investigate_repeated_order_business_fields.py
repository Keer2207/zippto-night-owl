"""Audit repeated order IDs across business fields without removing any records."""

from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = ROOT / "data" / "processed"
REPORT_DIR = ROOT / "reports"
BUSINESS_FIELDS = [
    "customer_id", "store_id", "rider_id", "status", "gmv", "discount",
    "delivery_fee", "promo_code", "promised_minutes", "delivered_minutes",
    "is_test", "city_normalized", "created_at_ist",
]
BOOLEAN_VALUES = {
    "true": True,
    "false": False,
    "1": True,
    "0": False,
    "yes": True,
    "no": False,
}


def read_orders(file_name):
    """Load a cleaned orders dataset and verify the audit columns are present."""
    path = PROCESSED_DIR / file_name
    if not path.is_file():
        raise FileNotFoundError(f"Required cleaned dataset not found: {path}")
    try:
        frame = pd.read_csv(path)
    except Exception as error:
        raise RuntimeError(f"Could not read {file_name}: {error}") from error
    required = ["order_id", "is_refund", *BUSINESS_FIELDS]
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise ValueError(f"Required columns missing from {file_name}: {', '.join(missing)}")
    return frame


def parse_boolean_column(frame, column, file_name):
    """Parse actual booleans and common text/number spellings without guessing."""
    parsed = []
    for row_index, value in frame[column].items():
        if isinstance(value, bool):
            parsed.append(value)
            continue
        if pd.isna(value):
            raise ValueError(f"Unexpected missing {column} value in {file_name} at row {row_index}.")
        text = str(value).strip().casefold()
        if text not in BOOLEAN_VALUES:
            raise ValueError(
                f"Unexpected {column} value {value!r} in {file_name} at row {row_index}; "
                "expected True/False, 1/0, or yes/no."
            )
        parsed.append(BOOLEAN_VALUES[text])
    return pd.Series(parsed, index=frame.index, dtype="bool")


def prepare_boolean_columns(frame, file_name):
    """Validate boolean columns and parse them consistently in a memory copy."""
    prepared = frame.copy()
    for column in ["is_refund", "is_test", "repeated_order_id"]:
        prepared[column] = parse_boolean_column(prepared, column, file_name)
    return prepared


def different_fields(group):
    """Return business columns with more than one value in the order ID group."""
    return [column for column in BUSINESS_FIELDS if group[column].nunique(dropna=False) > 1]


def summarize_repeated_ids(frame, dataset_name):
    """Summarize every repeated ID group, keeping refund rows separately classified."""
    repeated_mask = frame["order_id"].duplicated(keep=False)
    repeated = frame.loc[repeated_mask].copy()
    grouped = list(repeated.groupby("order_id", sort=True, dropna=False))
    field_difference_counts = {field: 0 for field in BUSINESS_FIELDS}
    group_details = []

    for order_id, group in grouped:
        changed = different_fields(group)
        for column in changed:
            field_difference_counts[column] += 1
        statuses = set(group["status"].astype("string").str.upper())
        refund_group = bool(group["is_refund"].any()) or "REFUNDED" in statuses
        test_group = bool(group["is_test"].all())
        contains_test_orders = bool(group["is_test"].any())
        group_details.append({
            "order_id": order_id,
            "row_count": len(group),
            "different_fields": changed,
            "business_identical": not changed,
            "refund_group": refund_group,
            "statuses": sorted(statuses),
            "test_group": test_group,
            "contains_test_orders": contains_test_orders,
        })

    identical = sum(item["business_identical"] for item in group_details)
    mismatch = len(group_details) - identical
    refund_groups = sum(item["refund_group"] for item in group_details)
    non_refund_groups = len(group_details) - refund_groups
    return {
        "dataset": dataset_name,
        "total_rows": len(frame),
        "repeated_rows": len(repeated),
        "groups": len(group_details),
        "identical_groups": identical,
        "mismatch_groups": mismatch,
        "refund_groups": refund_groups,
        "non_refund_groups": non_refund_groups,
        "test_only_groups": sum(item["test_group"] for item in group_details),
        "groups_containing_test_orders": sum(item["contains_test_orders"] for item in group_details),
        "field_difference_counts": field_difference_counts,
        "group_details": group_details,
        "repeated_frame": repeated,
    }


def select_samples(all_summary, business_summary, limit_per_kind=12):
    """Select manageable examples of identical, mismatching, and refund groups."""
    selected = []
    all_details = all_summary["group_details"]
    mismatches = [item for item in all_details if not item["business_identical"] and not item["refund_group"]]
    identical_business = [item for item in all_details if item["business_identical"] and not item["refund_group"]]
    repeated_refunds = [item for item in all_details if item["refund_group"]]
    selected.extend((item["order_id"], "business-field mismatch") for item in mismatches[:limit_per_kind])
    selected.extend((item["order_id"], "refund rows kept separate") for item in repeated_refunds[:limit_per_kind])
    selected.extend((item["order_id"], "business fields identical") for item in identical_business[:limit_per_kind])
    if not selected:
        return pd.DataFrame()

    source = all_summary["repeated_frame"]
    selected_ids = {str(order_id): role for order_id, role in selected}
    result = source.loc[source["order_id"].astype(str).isin(selected_ids)].copy()
    result["audit_sample_role"] = result["order_id"].astype(str).map(selected_ids)
    identical_by_id = {str(item["order_id"]): item["business_identical"] for item in all_details}
    result["audit_business_fields_identical"] = result["order_id"].astype(str).map(identical_by_id)
    result["audit_differing_fields"] = result["order_id"].astype(str).map({
        str(item["order_id"]): ", ".join(item["different_fields"]) or "none"
        for item in all_details if str(item["order_id"]) in selected_ids
    })
    return result


def add_dataset_section(lines, summary):
    lines.extend([
        f"## {summary['dataset']}\n\n",
        f"- Rows: {summary['total_rows']:,}\n",
        f"- Repeated order ID groups: {summary['groups']:,}\n",
        f"- Rows in repeated groups: {summary['repeated_rows']:,}\n",
        f"- Groups identical across all listed business fields: {summary['identical_groups']:,}\n",
        f"- Groups with at least one business-field mismatch: {summary['mismatch_groups']:,}\n",
        f"- Repeated refund-ID groups: {summary['refund_groups']:,}\n",
        f"- Other repeated-ID groups: {summary['non_refund_groups']:,}\n\n",
        f"- Groups containing only test rows: {summary['test_only_groups']:,}\n",
        f"- Groups containing any test rows: {summary['groups_containing_test_orders']:,}\n\n",
        "Business fields differing within groups (group counts):\n\n",
    ])
    differing = [(column, count) for column, count in summary["field_difference_counts"].items() if count]
    if differing:
        lines.extend(f"- `{column}`: {count:,}\n" for column, count in differing)
    else:
        lines.append("- None.\n")
    lines.append("\n")


def main():
    business = prepare_boolean_columns(read_orders("orders_business_analysis.csv"), "orders_business_analysis.csv")
    all_orders = prepare_boolean_columns(read_orders("orders_all_deduplicated.csv"), "orders_all_deduplicated.csv")
    all_summary = summarize_repeated_ids(all_orders, "All retained orders, including tests")
    business_summary = summarize_repeated_ids(business, "Business-analysis orders, excluding tests")

    # The repeated-ID investigation output should correspond exactly to all-order repeated IDs.
    actual_repeated_mask = all_orders["order_id"].duplicated(keep=False)
    assert all_summary["groups"] == all_orders.loc[all_orders["repeated_order_id"], "order_id"].nunique()
    assert all_summary["repeated_rows"] == int(all_orders["repeated_order_id"].sum())
    assert all_orders["repeated_order_id"].equals(actual_repeated_mask), "repeated_order_id flags do not match repeated order IDs."
    assert all_summary["identical_groups"] + all_summary["mismatch_groups"] == all_summary["groups"]
    assert business_summary["identical_groups"] + business_summary["mismatch_groups"] == business_summary["groups"]

    samples = select_samples(all_summary, business_summary)
    sample_path = REPORT_DIR / "repeated_order_business_field_samples.csv"
    samples.to_csv(sample_path, index=False)

    lines = [
        "# Repeated order business-field audit\n\n",
        "This investigation reads the existing cleaned order outputs only. It does not remove or rewrite records. Repeated order IDs are compared across the specified business fields; source-system and raw city spelling differences are not treated as business-field differences because normalized city and event time are compared instead.\n\n",
        "## Fields checked\n\n",
        ", ".join(f"`{field}`" for field in BUSINESS_FIELDS) + ".\n\n",
    ]
    add_dataset_section(lines, all_summary)
    add_dataset_section(lines, business_summary)

    all_non_refund = [item for item in all_summary["group_details"] if not item["refund_group"]]
    all_refunds = [item for item in all_summary["group_details"] if item["refund_group"]]
    identical_non_refund = sum(item["business_identical"] for item in all_non_refund)
    mismatch_non_refund = len(all_non_refund) - identical_non_refund
    lines.extend([
        "## Event interpretation and recommendation\n\n",
        f"Among non-refund repeated-ID groups, {identical_non_refund:,} have identical values for every checked business field and {mismatch_non_refund:,} have differences. Identical customer, store, rider, status, financial fields, normalized city, and IST event time are evidence that repeated source rows describe the same business event. They are not separate orders merely because the source-system/raw city strings differ.\n\n",
        f"There are {len(all_refunds):,} repeated refund-ID groups. Refund rows are separate financial records. They must remain separate even when some fields match; this audit does not recommend collapsing or removing them.\n\n",
    ])
    if mismatch_non_refund:
        lines.append(
            "For non-refund groups with business-field mismatches, the records could reflect separate events, revisions, or conflicting data. No canonical row can be selected from these fields alone. Preserve those groups for review and require an explicit source-of-truth/event rule before KPI aggregation.\n\n"
        )
    else:
        lines.append(
            "All non-refund repeated-ID groups have identical business fields. For operational KPIs, use one canonical business record per non-refund `order_id` after a documented grouping step; this prevents the same event being counted multiple times. Preserve the original rows and provenance in the audit dataset. Do not apply this rule to refund rows.\n\n"
        )
    lines.append(
        "The sample CSV contains up to 12 groups per available category (business mismatch, repeated refund, identical business fields) and includes each selected original row plus audit annotations.\n"
    )
    (REPORT_DIR / "repeated_order_business_field_audit.md").write_text("".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT_DIR / 'repeated_order_business_field_audit.md'}")
    print(f"Wrote {sample_path}")
    print(f"All retained orders: {all_summary['groups']:,} groups; identical={all_summary['identical_groups']:,}; mismatched={all_summary['mismatch_groups']:,}")
    print(f"Business-analysis orders: {business_summary['groups']:,} groups; identical={business_summary['identical_groups']:,}; mismatched={business_summary['mismatch_groups']:,}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Repeated-order business-field audit failed: {error}", file=sys.stderr)
        raise SystemExit(1)
