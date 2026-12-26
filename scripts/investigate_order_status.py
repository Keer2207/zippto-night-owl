"""Investigate test orders, statuses, and refund links without cleaning data."""

from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
ORDERS_PATH = ROOT / "data" / "raw" / "source_files" / "orders.csv"
REPORT_DIR = ROOT / "reports"
REPORT_PATH = REPORT_DIR / "order_status_investigation.md"
SAMPLE_PATH = REPORT_DIR / "refund_investigation_samples.csv"


def read_orders():
    """Read the source orders and check the columns used below."""
    if not ORDERS_PATH.is_file():
        raise FileNotFoundError(f"Orders source file was not found: {ORDERS_PATH}")
    try:
        orders = pd.read_csv(ORDERS_PATH)
    except Exception as error:
        raise RuntimeError(f"Could not read {ORDERS_PATH.name}: {error}") from error
    required = [
        "order_id", "is_test", "status", "source_system", "city", "gmv",
        "discount", "delivery_fee", "delivered_minutes",
    ]
    missing = [column for column in required if column not in orders.columns]
    if missing:
        raise ValueError(f"Required columns are missing: {', '.join(missing)}")
    return orders


def parse_test_flag(series):
    """Convert common true/false spellings into a nullable Boolean series."""
    normalized = series.astype("string").str.strip().str.lower()
    result = pd.Series(pd.NA, index=series.index, dtype="boolean")
    result.loc[normalized.isin(["true", "1", "yes", "y", "test"])] = True
    result.loc[normalized.isin(["false", "0", "no", "n", "false "])] = False
    return result


def value_counts_text(series):
    counts = series.fillna("<missing>").astype(str).value_counts(dropna=False)
    return "".join(f"- {value}: {count:,}\n" for value, count in counts.items())


def main():
    orders = read_orders()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    orders = orders.copy()
    # Keep source order IDs unchanged and derive a separate key for the observed -R link.
    orders["_refund_link_id"] = orders["order_id"].astype("string").str.replace(r"-R$", "", regex=True)
    orders["_test_flag"] = parse_test_flag(orders["is_test"])
    orders["_gmv_numeric"] = pd.to_numeric(orders["gmv"], errors="coerce")
    orders["_discount_numeric"] = pd.to_numeric(orders["discount"], errors="coerce")
    orders["_delivery_fee_numeric"] = pd.to_numeric(orders["delivery_fee"], errors="coerce")
    test_mask = orders["_test_flag"].eq(True).fillna(False)
    non_test_mask = orders["_test_flag"].eq(False).fillna(False)
    test_orders = orders.loc[test_mask]

    status_counts = orders["status"].value_counts(dropna=False)
    status_summary = orders.groupby("status", dropna=False).agg(
        record_count=("order_id", "size"),
        gmv_sum=("_gmv_numeric", "sum"),
        average_gmv=("_gmv_numeric", "mean"),
        missing_delivered_minutes=("delivered_minutes", lambda values: int(values.isna().sum())),
        negative_gmv_records=("_gmv_numeric", lambda values: int((values < 0).sum())),
        distinct_order_ids=("order_id", "nunique"),
    )

    refund_mask = orders["status"].astype("string").str.strip().str.upper().eq("REFUNDED").fillna(False)
    delivered_mask = orders["status"].astype("string").str.strip().str.upper().eq("DELIVERED").fillna(False)
    refunds = orders.loc[refund_mask].copy()
    delivered_ids = set(orders.loc[delivered_mask, "order_id"].dropna())
    refund_counts = refunds.groupby("_refund_link_id", dropna=False).size()
    refund_ids = set(refunds["order_id"].dropna())
    refund_parent_ids = set(refunds["_refund_link_id"].dropna())
    exact_matched_ids = refund_ids & delivered_ids
    matched_ids = refund_parent_ids & delivered_ids
    unmatched_ids = refund_parent_ids - delivered_ids
    refund_ids_with_multiple_rows = set(refund_counts[refund_counts > 1].index.dropna())
    refund_ids_marked_delivered = matched_ids

    # Select representative refund IDs, prioritizing matched, unmatched, repeated,
    # and unusual positive-valued refund examples when present.
    chosen_ids = []
    for id_set in [matched_ids, unmatched_ids, refund_ids_with_multiple_rows]:
        chosen_ids.extend(sorted(id_set, key=str)[:8])
    unusual_positive_ids = set(refunds.loc[
        (refunds["_gmv_numeric"] > 0)
        | (pd.to_numeric(refunds["discount"], errors="coerce") > 0)
        | (pd.to_numeric(refunds["delivery_fee"], errors="coerce") > 0), "order_id"
    ].dropna())
    chosen_ids.extend(sorted(unusual_positive_ids, key=str)[:8])
    chosen_ids = list(dict.fromkeys(chosen_ids))[:24]
    chosen_parent_ids = {str(order_id).removesuffix("-R") for order_id in chosen_ids}
    sample = orders.loc[orders["_refund_link_id"].isin(chosen_parent_ids)].copy()
    sample["refund_has_delivered_match"] = sample["_refund_link_id"].isin(delivered_ids)
    sample["refund_rows_for_order_id"] = sample["_refund_link_id"].map(refund_counts).fillna(0).astype(int)
    sample["sample_role"] = sample["order_id"].map(
        lambda order_id: "refund row" if str(order_id).endswith("-R") else "linked delivered row"
    )
    sample.drop(columns=["_test_flag", "_gmv_numeric", "_discount_numeric", "_delivery_fee_numeric", "_refund_link_id"]).to_csv(SAMPLE_PATH, index=False)

    numeric_refunds = {
        column: pd.to_numeric(refunds[column], errors="coerce")
        for column in ["gmv", "discount", "delivery_fee"]
    }
    refund_value_lines = []
    for column, values in numeric_refunds.items():
        refund_value_lines.append(
            f"- `{column}`: negative={int((values < 0).sum()):,}, zero={int((values == 0).sum()):,}, "
            f"positive={int((values > 0).sum()):,}, missing/non-numeric={int(values.isna().sum()):,}, sum={values.sum():,.2f}\n"
        )

    report = [
        "# Test order and order status investigation\n\n",
        "Investigation only: the original CSV was read without edits, and no records were removed, merged, or reclassified. Row counts below count records, not necessarily unique orders.\n\n",
        "## Test orders\n\n",
        f"- Total raw rows: {len(orders):,}\n",
        f"- Test orders: {int(test_mask.sum()):,}\n",
        f"- Non-test orders: {int(non_test_mask.sum()):,}\n",
        f"- Missing or unrecognized test flags: {int((~test_mask & ~non_test_mask).sum()):,}\n",
        f"- Test rows with negative GMV: {int((test_orders['_gmv_numeric'] < 0).sum()):,}\n",
        f"- Distinct test order IDs: {test_orders['order_id'].nunique(dropna=True):,}\n",
        f"- Test rows with an order ID appearing more than once in the raw file: {int(test_orders['order_id'].isin(orders['order_id'].value_counts().loc[lambda counts: counts > 1].index).sum()):,}\n\n",
        "Test orders by status:\n\n", value_counts_text(test_orders["status"]), "\n",
        "Test orders by source system:\n\n", value_counts_text(test_orders["source_system"]), "\n",
        "Test orders by city (raw spellings):\n\n", value_counts_text(test_orders["city"]), "\n",
        "## All order statuses\n\n",
        "The GMV and averages below are calculated over rows; they are not deduplicated order totals.\n\n",
        "| Status | Records | GMV sum | Average GMV | Missing delivered minutes | Negative GMV records | Distinct order IDs |\n",
        "|---|---:|---:|---:|---:|---:|---:|\n",
    ]
    for status, row in status_summary.iterrows():
        status_label = "<missing>" if pd.isna(status) else str(status)
        report.append(
            f"| {status_label} | {int(row['record_count']):,} | {row['gmv_sum']:,.2f} | {row['average_gmv']:,.2f} | "
            f"{int(row['missing_delivered_minutes']):,} | {int(row['negative_gmv_records']):,} | {int(row['distinct_order_ids']):,} |\n"
        )

    report.extend([
        "\n## Refund investigation\n\n",
        f"- REFUNDED rows: {len(refunds):,}\n",
        f"- Sum of GMV in REFUNDED rows (including sign): {refunds['_gmv_numeric'].sum():,.2f}\n",
        f"- Unique order IDs with refund records: {len(refund_ids):,}\n",
        f"- REFUNDED IDs with a literal same-order_id DELIVERED match: {len(exact_matched_ids):,}\n",
        f"- REFUNDED IDs linked to DELIVERED rows after removing observed `-R` suffix: {len(matched_ids):,}\n",
        f"- Refund IDs without a matching DELIVERED row: {len(unmatched_ids):,}\n",
        f"- IDs with multiple REFUNDED rows: {len(refund_ids_with_multiple_rows):,}\n",
        f"- Refund IDs also marked DELIVERED in another record: {len(refund_ids_marked_delivered):,}\n\n",
        "Refund row value signs and sums:\n\n",
        *refund_value_lines,
        "\nRepresentative examples, including linked delivered rows and refund rows, are in `reports/refund_investigation_samples.csv`. The source refund IDs use an `-R` suffix; the sample keeps those original IDs and shows parent records alongside them.\n\n",
        "## Interpretation and future handling\n\n",
        "The source README describes refunds as negative rows, and `questions.md` says they are separate rows linked by `order_id`. In the actual file, refund rows use a distinct order_id with an `-R` suffix, so a literal ID join finds no matches; removing that suffix for an investigation-only link finds delivered parent rows. This inferred link convention does not rewrite source IDs. Repeated order IDs mean status counts cannot be treated as unique-order counts.\n\n",
        "For a future cleaning pipeline, retain refund records as separate financial events and link them to delivered records by order_id. Keep unmatched refunds and multiple refunds visible for review. Do not merge or drop them automatically; first establish expected sign conventions and handle exceptions explicitly.\n",
    ])
    REPORT_PATH.write_text("".join(report), encoding="utf-8")
    print(f"Wrote {REPORT_PATH}")
    print(f"Wrote {SAMPLE_PATH}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Order status investigation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
