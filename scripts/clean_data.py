"""Create reproducible cleaned datasets while preserving original source files."""

from pathlib import Path
import hashlib
import json
import re
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "data" / "raw" / "source_files"
PROCESSED_DIR = ROOT / "data" / "processed"
REPORT_DIR = ROOT / "reports"

ORDER_COLUMNS = [
    "order_id", "customer_id", "store_id", "rider_id", "city", "created_at",
    "source_system", "status", "gmv", "discount", "delivery_fee", "promo_code",
    "promised_minutes", "delivered_minutes", "is_test",
]


def source_path(name):
    """Return a required source path or stop with a clear message."""
    path = SOURCE_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"Required source file not found: {path}")
    return path


def file_hash(path):
    """Calculate a file hash so the run can verify source files stayed unchanged."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(name):
    """Load a source CSV without writing to it."""
    try:
        return pd.read_csv(source_path(name))
    except Exception as error:
        raise RuntimeError(f"Could not read {name}: {error}") from error


def normalize_city(value):
    """Map investigated city spellings to the approved canonical names."""
    if pd.isna(value):
        return pd.NA
    cleaned = str(value).strip().casefold()
    aliases = {
        "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
        "mumbai": "Mumbai", "bombay": "Mumbai",
        "gurugram": "Gurugram", "gurgaon": "Gurugram",
        "hyderabad": "Hyderabad", "hyd": "Hyderabad",
    }
    return aliases.get(cleaned, pd.NA)


def parse_test_flags(series):
    """Convert the known true/false spellings and reject ambiguous values."""
    normalized = series.astype("string").str.strip().str.lower()
    result = pd.Series(pd.NA, index=series.index, dtype="boolean")
    result.loc[normalized.isin(["true", "1", "yes", "y", "test"])] = True
    result.loc[normalized.isin(["false", "0", "no", "n"])] = False
    invalid = result.isna()
    if invalid.any():
        examples = series.loc[invalid].astype(str).unique()[:5]
        raise ValueError(f"Found {int(invalid.sum())} missing or unrecognized is_test values: {list(examples)}")
    return result


def normalize_timestamps(orders):
    """Convert app local timestamps and legacy POS UTC timestamps into IST."""
    source = orders["source_system"].astype("string").str.strip().str.lower()
    raw = orders["created_at"].astype("string").str.strip()
    normalized = pd.Series(pd.NaT, index=orders.index, dtype="datetime64[ns, Asia/Kolkata]")
    valid_format = pd.Series(False, index=orders.index)

    app_rows = source.eq("app").fillna(False)
    # App timestamps are local IST and must not carry a timezone suffix.
    app_has_zone = raw.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", case=False, regex=True, na=False)
    app_naive_rows = app_rows & ~app_has_zone
    app_parsed = pd.to_datetime(raw.loc[app_naive_rows], errors="coerce")
    normalized.loc[app_naive_rows] = app_parsed.dt.tz_localize(
        "Asia/Kolkata", ambiguous="NaT", nonexistent="NaT"
    )
    valid_format.loc[app_naive_rows] = True

    legacy_rows = source.eq("legacy_pos").fillna(False)
    # Only explicit Z values qualify as legacy POS UTC timestamps.
    legacy_has_z = raw.str.endswith("Z", na=False)
    legacy_z_rows = legacy_rows & legacy_has_z
    legacy_text = raw.loc[legacy_z_rows].str[:-1] + "+00:00"
    legacy_parsed = pd.to_datetime(legacy_text, errors="coerce", utc=True)
    normalized.loc[legacy_z_rows] = legacy_parsed.dt.tz_convert("Asia/Kolkata")
    valid_format.loc[legacy_z_rows] = True

    timestamp_valid = normalized.notna() & valid_format
    invalid_count = int((~timestamp_valid).sum())
    return normalized, timestamp_valid, invalid_count


def add_city_columns(frame):
    """Add canonical city and an explicit flag for unknown or missing city values."""
    result = frame.copy()
    result["city_normalized"] = result["city"].map(normalize_city)
    result["city_mapping_valid"] = result["city_normalized"].notna()
    return result


def prepare_dimensions():
    """Read and city-normalize the three dimension datasets."""
    dimensions = {}
    for name in ["customers.csv", "stores.csv", "riders.csv"]:
        dimensions[name] = add_city_columns(read_csv(name))
    return dimensions


def prepare_orders(raw_orders):
    """Add normalized fields, remove exact rows only, and flag repeated IDs."""
    missing = [column for column in ORDER_COLUMNS if column not in raw_orders.columns]
    if missing:
        raise ValueError(f"Required orders columns are missing: {', '.join(missing)}")

    raw_row_count = len(raw_orders)
    raw_test_count = int(parse_test_flags(raw_orders["is_test"]).sum())
    exact_duplicate_mask = raw_orders.duplicated(keep="first")
    exact_duplicates_removed = int(exact_duplicate_mask.sum())
    orders = raw_orders.loc[~exact_duplicate_mask].copy()
    rows_after_exact_dedup = len(orders)

    orders["created_at_ist"], orders["timestamp_valid"], invalid_timestamps = normalize_timestamps(orders)
    orders = add_city_columns(orders)
    orders["_test_flag"] = parse_test_flags(orders["is_test"])

    # The investigated refund convention is an -R suffix. Keep source order_id intact.
    refund_mask = orders["status"].astype("string").str.strip().str.upper().eq("REFUNDED").fillna(False)
    has_refund_suffix = orders["order_id"].astype("string").str.endswith("-R", na=False)
    unexpected_refund_ids = int((refund_mask & ~has_refund_suffix).sum())
    orders["parent_order_id"] = orders["order_id"].astype("string")
    orders.loc[refund_mask & has_refund_suffix, "parent_order_id"] = (
        orders.loc[refund_mask & has_refund_suffix, "order_id"].astype("string").str[:-2]
    )
    orders["is_refund"] = refund_mask

    # Count repeated IDs after removing exact full-row duplicates. Keep every row.
    order_id_counts = orders["order_id"].value_counts(dropna=False)
    repeated_ids = set(order_id_counts[order_id_counts > 1].index)
    orders["repeated_order_id"] = orders["order_id"].isin(repeated_ids)

    delivered_ids = set(
        orders.loc[
            orders["status"].astype("string").str.strip().str.upper().eq("DELIVERED"),
            "order_id",
        ].dropna()
    )
    orders["refund_parent_unmatched"] = orders["is_refund"] & ~orders["parent_order_id"].isin(delivered_ids)

    test_mask = orders["_test_flag"].fillna(False)
    orders_all = orders.drop(columns=["_test_flag"])
    business = orders.loc[~test_mask].drop(columns=["_test_flag"])
    test_rows = orders.loc[test_mask].drop(columns=["_test_flag"])
    repeated_rows = orders.loc[orders["repeated_order_id"]].drop(columns=["_test_flag"])

    # Important assertions protect the no-loss and no-arbitrary-ID-dedup rules.
    assert raw_row_count - exact_duplicates_removed == rows_after_exact_dedup
    assert len(orders_all) == rows_after_exact_dedup
    assert len(business) + len(test_rows) == len(orders_all)
    assert len(repeated_rows) == int(orders_all["repeated_order_id"].sum())
    assert not orders_all.duplicated().any()

    return {
        "orders_all": orders_all,
        "business": business,
        "test": test_rows,
        "repeated": repeated_rows,
        "raw_rows": raw_row_count,
        "exact_duplicates_removed": exact_duplicates_removed,
        "rows_after_exact_dedup": rows_after_exact_dedup,
        "test_excluded": int(test_mask.sum()),
        "raw_test_rows": raw_test_count,
        "exact_duplicate_test_rows_removed": raw_test_count - int(test_mask.sum()),
        "business_rows": len(business),
        "repeated_order_id_count": len(repeated_ids),
        "repeated_order_id_rows": len(repeated_rows),
        "refund_rows": int(orders_all["is_refund"].sum()),
        "unmatched_refund_parent_ids": int(orders_all.loc[orders_all["refund_parent_unmatched"], "parent_order_id"].nunique()),
        "invalid_timestamps": invalid_timestamps,
        "unknown_order_cities": int((~orders_all["city_mapping_valid"]).sum()),
        "unexpected_refund_ids": unexpected_refund_ids,
    }


def write_summary(metrics, dimensions):
    """Write a compact metric/value CSV for repeatable run review."""
    # Keep report data to scalar metrics, not the in-memory DataFrames.
    rows = [
        {"metric": name, "value": value}
        for name, value in metrics.items()
        if isinstance(value, (int, float, bool, str))
    ]
    for file_name, frame in dimensions.items():
        rows.append({"metric": f"{file_name}_rows", "value": len(frame)})
        rows.append({"metric": f"{file_name}_unknown_cities", "value": int((~frame["city_mapping_valid"]).sum())})
    pd.DataFrame(rows).to_csv(REPORT_DIR / "cleaning_summary.csv", index=False)


def write_audit(metrics, source_unchanged, cost_sheet, cost_by_hour, dimensions):
    """Write a readable account of the cleaning choices and validation results."""
    dimension_unknowns = {
        name: int((~frame["city_mapping_valid"]).sum())
        for name, frame in dimensions.items()
    }
    lines = [
        "# Cleaning audit\n\n",
        "Generated by `scripts/clean_data.py`. Raw source files were read only. Exact full-row duplicates were removed from the order outputs; repeated order IDs were preserved.\n\n",
        "## Order counts\n\n",
        f"- Raw order rows: {metrics['raw_rows']:,}\n",
        f"- Exact full-row duplicates removed: {metrics['exact_duplicates_removed']:,}\n",
        f"- Rows remaining after exact duplicate removal: {metrics['rows_after_exact_dedup']:,}\n",
        f"- Test rows retained in the all-orders and test audit outputs: {metrics['test_excluded']:,}\n",
        f"- Test rows in raw source before exact duplicate removal: {metrics['raw_test_rows']:,}\n",
        f"- Exact duplicate test rows removed: {metrics['exact_duplicate_test_rows_removed']:,}\n",
        f"- Test rows excluded from business analysis: {metrics['test_excluded']:,}\n",
        f"- Business-analysis rows: {metrics['business_rows']:,}\n",
        f"- Distinct repeated order IDs preserved: {metrics['repeated_order_id_count']:,}\n",
        f"- Rows in repeated order ID investigation output: {metrics['repeated_order_id_rows']:,}\n",
        f"- Refund rows retained separately: {metrics['refund_rows']:,}\n",
        f"- Unmatched refund parent IDs: {metrics['unmatched_refund_parent_ids']:,}\n\n",
        "## Normalization and flags\n\n",
        "- `created_at` is preserved. `created_at_ist` applies the documented source-specific timezone rules: app values are localized as IST; legacy POS values ending in Z are parsed as UTC and converted to IST.\n",
        f"- Invalid or unsupported timestamps flagged with `timestamp_valid=False`: {metrics['invalid_timestamps']:,}. Invalid rows remain in the outputs.\n",
        "- `city` is preserved. `city_normalized` applies the approved mapping after trimming whitespace and ignoring capitalization. `city_mapping_valid` flags missing or unknown values; rows remain in the outputs.\n",
        f"- Unknown or missing order cities: {metrics['unknown_order_cities']:,}.\n",
    ]
    for name, count in dimension_unknowns.items():
        lines.append(f"- Unknown or missing cities in `{name}`: {count:,}.\n")
    lines.extend([
        f"- REFUNDED rows use the observed `-R` suffix; `parent_order_id` removes only that final suffix. Rows with a REFUNDED status but without `-R`: {metrics['unexpected_refund_ids']:,}.\n",
        "- Refunds remain separate records. `refund_parent_unmatched` flags refund rows without a delivered parent order. Multiple refunds are preserved.\n\n",
        "## Preserved supporting inputs\n\n",
        f"- `cost_sheet.json` loaded as a {type(cost_sheet).__name__} with {len(cost_sheet) if hasattr(cost_sheet, '__len__') else 1} top-level item(s).\n",
        f"- `cost_rider_by_hour.csv` loaded with {len(cost_by_hour):,} rows and {len(cost_by_hour.columns):,} columns. These inputs are not transformed into order outputs.\n\n",
        "## Validation\n\n",
        "Assertions passed: row counts reconcile after exact-row removal; business and test outputs partition the retained order rows; repeated-ID output contains every retained repeated-ID row; and the all-orders output has no remaining exact duplicate rows.\n",
        f"All seven source inputs remained unchanged by SHA-256 comparison before and after the run: **{'yes' if source_unchanged else 'no'}**.\n",
    ])
    (REPORT_DIR / "cleaning_audit.md").write_text("".join(lines), encoding="utf-8")


def main():
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    input_names = [
        "orders.csv", "customers.csv", "stores.csv", "riders.csv",
        "experiment_assignment.csv", "cost_sheet.json", "cost_rider_by_hour.csv",
    ]
    paths = {name: source_path(name) for name in input_names}
    hashes_before = {name: file_hash(path) for name, path in paths.items()}

    raw_orders = read_csv("orders.csv")
    dimensions = prepare_dimensions()
    experiment = read_csv("experiment_assignment.csv")
    try:
        with paths["cost_sheet.json"].open(encoding="utf-8") as handle:
            cost_sheet = json.load(handle)
    except Exception as error:
        raise RuntimeError(f"Could not read cost_sheet.json: {error}") from error
    cost_by_hour = read_csv("cost_rider_by_hour.csv")

    cleaned = prepare_orders(raw_orders)
    outputs = {
        "orders_all_deduplicated.csv": cleaned["orders_all"],
        "orders_business_analysis.csv": cleaned["business"],
        "test_orders_excluded.csv": cleaned["test"],
        "repeated_order_ids.csv": cleaned["repeated"],
        "customers_cleaned.csv": dimensions["customers.csv"],
        "stores_cleaned.csv": dimensions["stores.csv"],
        "riders_cleaned.csv": dimensions["riders.csv"],
        "experiment_assignment_cleaned.csv": experiment,
    }
    for name, frame in outputs.items():
        frame.to_csv(PROCESSED_DIR / name, index=False)

    hashes_after = {name: file_hash(path) for name, path in paths.items()}
    source_unchanged = hashes_before == hashes_after
    assert source_unchanged, "At least one source input changed during cleaning."
    write_summary(cleaned, dimensions)
    write_audit(cleaned, source_unchanged, cost_sheet, cost_by_hour, dimensions)
    print("Created cleaned datasets and audit reports.")
    for name, value in cleaned.items():
        if isinstance(value, (int, float)):
            print(f"{name}: {value:,}")
    print(f"Source files unchanged: {source_unchanged}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Cleaning failed: {error}", file=sys.stderr)
        raise SystemExit(1)
