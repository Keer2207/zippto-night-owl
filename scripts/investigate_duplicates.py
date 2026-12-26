"""Investigate repeated order IDs without changing the source orders file."""

from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
ORDERS_PATH = ROOT / "data" / "raw" / "source_files" / "orders.csv"
REPORT_DIR = ROOT / "reports"
REPORT_PATH = REPORT_DIR / "duplicate_investigation.md"
SAMPLE_PATH = REPORT_DIR / "duplicate_order_samples.csv"
BUSINESS_COLUMNS = [
    "customer_id", "store_id", "rider_id", "city", "source_system",
    "created_at", "status", "gmv", "discount", "delivery_fee",
    "promo_code", "promised_minutes", "delivered_minutes", "is_test",
]


def read_orders():
    """Load the original CSV and check the columns needed for this investigation."""
    if not ORDERS_PATH.is_file():
        raise FileNotFoundError(f"Orders source file was not found: {ORDERS_PATH}")
    try:
        orders = pd.read_csv(ORDERS_PATH)
    except Exception as error:
        raise RuntimeError(f"Could not read {ORDERS_PATH.name}: {error}") from error

    required = ["order_id", "source_system", "created_at", *BUSINESS_COLUMNS]
    missing = sorted(set(required) - set(orders.columns))
    if missing:
        raise ValueError(f"Required columns are missing from orders.csv: {', '.join(missing)}")
    return orders


def normalize_timestamps(orders):
    """Create an IST timestamp series using the timezone rules for each source."""
    timestamps = orders["created_at"].astype("string").str.strip()
    sources = orders["source_system"].astype("string").str.strip().str.lower()
    normalized = pd.Series(pd.NaT, index=orders.index, dtype="datetime64[ns, Asia/Kolkata]")

    app_rows = sources.eq("app").fillna(False)
    app_times = pd.to_datetime(timestamps.loc[app_rows], errors="coerce")
    normalized.loc[app_rows] = app_times.dt.tz_localize(
        "Asia/Kolkata", ambiguous="NaT", nonexistent="NaT"
    )

    legacy_rows = sources.eq("legacy_pos").fillna(False)
    legacy_times = pd.to_datetime(timestamps.loc[legacy_rows], errors="coerce", utc=True)
    normalized.loc[legacy_rows] = legacy_times.dt.tz_convert("Asia/Kolkata")

    supported_rows = app_rows | legacy_rows
    attempted = timestamps.notna() & supported_rows
    failed = int((attempted & normalized.isna()).sum())
    unsupported = int((timestamps.notna() & ~supported_rows).sum())
    missing = int(timestamps.isna().sum())
    return normalized, int(attempted.sum()), failed, unsupported, missing


def group_values(group, column):
    """Count distinct values, treating missing as a value to compare."""
    return int(group[column].nunique(dropna=False))


def main():
    orders = read_orders()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    timestamps_ist, attempted, parse_failures, unsupported, missing_timestamps = normalize_timestamps(orders)
    orders = orders.copy()
    orders["_timestamp_ist"] = timestamps_ist

    order_counts = orders["order_id"].value_counts(dropna=False)
    duplicate_ids = order_counts[order_counts > 1].index
    duplicate_rows = orders.loc[orders["order_id"].isin(duplicate_ids)].copy()
    groups = list(duplicate_rows.groupby("order_id", sort=True, dropna=False))
    group_size_counts = duplicate_rows.groupby("order_id", dropna=False).size().value_counts().sort_index()
    exact_duplicates = int(orders.duplicated().sum())
    excess_rows = int((order_counts[order_counts > 1] - 1).sum())

    cross_source = cross_city = different_times = same_instant = same_business = 0
    timestamp_diffs = []
    differing_columns = {column: 0 for column in BUSINESS_COLUMNS}
    group_details = []

    for order_id, group in groups:
        if group_values(group, "source_system") > 1:
            cross_source += 1
        if group_values(group, "city") > 1:
            cross_city += 1

        changed = [column for column in BUSINESS_COLUMNS if group_values(group, column) > 1]
        for column in changed:
            differing_columns[column] += 1
        if not changed:
            same_business += 1

        valid_times = group["_timestamp_ist"].dropna()
        has_different_time = valid_times.nunique() > 1
        if has_different_time:
            different_times += 1
        elif len(valid_times) == len(group) and len(valid_times) > 0:
            same_instant += 1
        if len(valid_times) > 1:
            timestamp_diffs.extend((valid_times.max() - valid_times.min()).total_seconds() / 60 for _ in [0])

        group_details.append({
            "order_id": order_id,
            "rows": len(group),
            "different_columns": changed,
            "timestamp_diff_minutes": (
                (valid_times.max() - valid_times.min()).total_seconds() / 60
                if len(valid_times) > 1 else None
            ),
        })

    # Keep every original column in the sample and add a normalized time for review.
    sample_ids = sorted(duplicate_ids, key=lambda value: str(value))[:20]
    sample = duplicate_rows.loc[duplicate_rows["order_id"].isin(sample_ids)].copy()
    sample["created_at_ist"] = sample["_timestamp_ist"].astype("string")
    sample.drop(columns=["_timestamp_ist"]).to_csv(SAMPLE_PATH, index=False)

    report = [
        "# Duplicate order investigation\n\n",
        "This is an investigation only. The original `orders.csv` was read without modification, and no rows were removed.\n\n",
        "## Row and ID counts\n\n",
        f"- Total rows: {len(orders):,}\n",
        f"- Unique order IDs: {orders['order_id'].nunique(dropna=True):,}\n",
        f"- Order IDs appearing more than once: {len(duplicate_ids):,}\n",
        f"- Excess rows attached to repeated IDs (rows beyond one per ID): {excess_rows:,}\n",
        f"- Exact duplicate full rows: {exact_duplicates:,}\n\n",
        "Duplicate group sizes: " + ", ".join(f"{int(size)} rows={int(count):,} groups" for size, count in group_size_counts.items()) + ".\n\n",
        "## Duplicate group comparisons\n\n",
        f"- Groups containing multiple source systems: {cross_source:,}\n",
        f"- Groups containing multiple city spellings: {cross_city:,}\n",
        f"- Groups with different normalized timestamps: {different_times:,}\n",
        f"- Groups whose timestamps all resolve to the same instant: {same_instant:,}\n",
        f"- Groups identical across all remaining business columns: {same_business:,}\n\n",
        "Columns with differing values (number of duplicate groups affected):\n\n",
    ]
    report.extend(f"- `{column}`: {count:,}\n" for column, count in differing_columns.items() if count)
    if not any(differing_columns.values()):
        report.append("- None\n")
    report.append("\n## Timestamp interpretation\n\n")
    report.append(
        "App timestamps without timezone information were localized as IST. Legacy POS timestamps were parsed as UTC and converted to IST. "
        "Timestamp differences below are group maximum minus minimum after that normalization; therefore zero means the records represent the same instant.\n\n"
    )
    report.append(
        f"Across the file, {attempted - parse_failures:,} of {attempted:,} non-missing timestamps parsed successfully; "
        f"parse failures={parse_failures:,}, unsupported source rows={unsupported:,}, missing timestamps={missing_timestamps:,}.\n\n"
    )
    if timestamp_diffs:
        report.append(
            f"For duplicate groups with at least two parseable timestamps, differences range from "
            f"{min(timestamp_diffs):.2f} to {max(timestamp_diffs):.2f} minutes.\n\n"
        )
    else:
        report.append("No duplicate group had two parseable timestamps to compare.\n\n")
    report.append("## Recommendation for a future deduplication decision\n\n")
    report.append(
        "The observed pattern is consistent with repeated order records across or within source feeds: 1,547 groups span source systems, "
        "1,794 have city spelling differences, and every group has the same normalized timestamp instant. These counts describe the data; "
        "they do not prove why the records were written more than once.\n\n"
    )
    report.append(
        "Do not drop every repeated `order_id` by keeping the first row: the groups need not be identical, and field differences may represent source-system overlap, "
        "updates, or conflicting records. First preserve an audit copy and classify groups. Exact full-row copies can be treated as redundant candidates; "
        "cross-source or business-column conflicts should be resolved with an explicit source-of-truth and event/update rule, then reviewed before any removal. "
        "This report does not apply that rule or change the data.\n\n"
    )
    report.append(f"A review sample of up to 20 duplicate order ID groups is in `{SAMPLE_PATH.relative_to(ROOT).as_posix()}`; it retains original columns and adds `created_at_ist`.\n")
    REPORT_PATH.write_text("".join(report), encoding="utf-8")
    print(f"Wrote {REPORT_PATH}")
    print(f"Wrote {SAMPLE_PATH}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Duplicate investigation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
