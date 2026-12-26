"""Build validated analysis-ready datasets without changing existing inputs."""

from pathlib import Path
import hashlib
import json
import math
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "source_files"
PROCESSED_DIR = ROOT / "data" / "processed"
REPORT_DIR = ROOT / "reports"
LAUNCH_DATE = pd.Timestamp("2026-09-28", tz="Asia/Kolkata")
CANONICAL_BUSINESS_FIELDS = [
    "customer_id", "store_id", "rider_id", "status", "gmv", "discount",
    "delivery_fee", "promo_code", "promised_minutes", "delivered_minutes",
    "is_test", "city_normalized", "created_at_ist",
]
EXPECTED_EXPERIMENT_COUNTS = {"free_delivery": 21098, "control": 20902}
EXPECTED_CANONICAL_CITIES = {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}
ANALYSIS_OUTPUT_NAMES = {
    "analysis_delivered_orders.csv",
    "analysis_refund_transactions.csv",
    "analysis_refunds_by_order.csv",
    "analysis_delivered_orders_enriched.csv",
    "analysis_store_night_costs.csv",
}


class BuildError(RuntimeError):
    """A clear error for a failed critical preparation check."""


def require_file(path):
    """Stop early when a required input is missing."""
    if not path.is_file():
        raise FileNotFoundError(f"Required input file not found: {path}")
    return path


def read_csv(path):
    """Read a CSV and include its path in any error message."""
    require_file(path)
    try:
        return pd.read_csv(path)
    except Exception as error:
        raise BuildError(f"Could not read {path}: {error}") from error


def sha256(path):
    """Hash a read-only input file to verify that it stays unchanged."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_boolean(series, column_name):
    """Parse booleans and common text values without treating 'False' as true."""
    accepted = {"true": True, "false": False, "1": True, "0": False, "yes": True, "no": False}
    parsed = []
    for index, value in series.items():
        if isinstance(value, bool):
            parsed.append(value)
            continue
        if pd.isna(value):
            raise BuildError(f"Missing boolean value for `{column_name}` at row {index}.")
        text = str(value).strip().casefold()
        if text not in accepted:
            raise BuildError(
                f"Unexpected `{column_name}` value {value!r} at row {index}; "
                "expected True/False, 1/0, or yes/no."
            )
        parsed.append(accepted[text])
    return pd.Series(parsed, index=series.index, dtype="bool")


def validate_columns(frame, required, label):
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise BuildError(f"{label} is missing required columns: {', '.join(missing)}")


def parse_ist_timestamps(series, label):
    """Parse timezone-aware timestamps stored with an IST +05:30 offset."""
    text = series.astype("string").str.strip()
    parsed_utc = pd.to_datetime(text, errors="coerce", utc=True)
    invalid = parsed_utc.isna()
    wrong_offset = ~text.str.endswith("+05:30", na=False)
    if invalid.any() or wrong_offset.any():
        bad_mask = invalid | wrong_offset
        samples = ", ".join(str(index) for index in series.index[bad_mask][:8])
        raise BuildError(
            f"{label} has {int(invalid.sum()):,} unparsable and {int(wrong_offset.sum()):,} non-IST-offset timestamps; "
            f"sample row indexes: {samples or 'none'}."
        )
    return parsed_utc.dt.tz_convert("Asia/Kolkata")


def canonical_sort_key(row, columns):
    """Create a stable lexical key for selecting representative source metadata."""
    values = []
    for column in columns:
        value = row[column]
        values.append("<NULL>" if pd.isna(value) else f"{type(value).__name__}:{value}")
    return "\x1f".join(values)


def values_equal(left, right):
    """Compare scalar values while treating two missing values as equal."""
    if pd.isna(left) and pd.isna(right):
        return True
    if pd.isna(left) or pd.isna(right):
        return False
    return left == right


def make_canonical_delivered_orders(business_orders):
    """Create one representative row per delivered event after invariant checks."""
    orders = business_orders.copy()
    orders["_is_test_bool"] = parse_boolean(orders["is_test"], "is_test")
    orders["_is_refund_bool"] = parse_boolean(orders["is_refund"], "is_refund")
    if orders["_is_test_bool"].any():
        raise BuildError("orders_business_analysis.csv contains test rows; refusing to build business analysis.")

    status = orders["status"].astype("string").str.strip().str.upper()
    delivered = orders.loc[status.eq("DELIVERED")].copy()
    if delivered.empty:
        raise BuildError("No delivered business orders were found.")
    if delivered["_is_refund_bool"].any():
        raise BuildError("A delivered row is marked as a refund; refusing to mix order and refund records.")

    if delivered["order_id"].isna().any():
        raise BuildError("A delivered order has a missing order_id.")

    # Check all group invariants in one vectorized operation. This is much faster
    # than looping over every unique order in a large dataset.
    group_value_counts = delivered.groupby("order_id", sort=False, dropna=False)[CANONICAL_BUSINESS_FIELDS].nunique(dropna=False)
    mismatch_groups = group_value_counts.gt(1).any(axis=1)
    if mismatch_groups.any():
        mismatch_ids = mismatch_groups[mismatch_groups].index
        first_id = mismatch_ids[0]
        differing = group_value_counts.columns[group_value_counts.loc[first_id].gt(1)].tolist()
        raise BuildError(
            f"Repeated delivered order_id {first_id} has business-field conflicts: {', '.join(differing)}. "
            "No canonical record was written."
        )

    metadata_sort_columns = [column for column in ["source_system", "city", "created_at"] if column in delivered.columns]
    stable_columns = sorted(column for column in delivered.columns if not column.startswith("_"))
    repeated_mask = delivered["order_id"].duplicated(keep=False)
    single_rows = delivered.loc[~repeated_mask].copy()
    repeated_rows = delivered.loc[repeated_mask]

    def add_provenance(record, group):
        """Keep all variant source labels while the canonical row stays singular."""
        for source_column, output_column in [
            ("source_system", "source_system_variants"),
            ("city", "source_city_variants"),
            ("created_at", "source_created_at_variants"),
        ]:
            variants = sorted(group[source_column].dropna().astype(str).unique())
            record[output_column] = "|".join(variants)
        return record

    single_clean = single_rows.drop(columns=["_is_test_bool", "_is_refund_bool"]).copy()
    for source_column, output_column in [
        ("source_system", "source_system_variants"),
        ("city", "source_city_variants"),
        ("created_at", "source_created_at_variants"),
    ]:
        single_clean[output_column] = single_clean[source_column].astype("string").fillna("")
    single_records = single_clean.to_dict("records")

    repeated_records = []
    sort_columns = sorted(set(metadata_sort_columns + stable_columns))
    for order_id, group in repeated_rows.groupby("order_id", sort=True, dropna=False):
        ordered_rows = sorted(
            (row for _, row in group.iterrows()),
            key=lambda row: canonical_sort_key(row, sort_columns),
        )
        chosen = ordered_rows[0].drop(labels=["_is_test_bool", "_is_refund_bool"]).to_dict()
        repeated_records.append(add_provenance(chosen, group))

    canonical = pd.DataFrame(single_records + repeated_records).sort_values("order_id", kind="stable").reset_index(drop=True)
    assert canonical["order_id"].is_unique, "Canonical delivered order_id values must be unique."
    assert not canonical["is_refund"].map(lambda value: str(value).strip().lower() in {"true", "1", "yes"}).any(), (
        "Canonical delivered output contains a refund row."
    )
    if len(canonical) != int(delivered["order_id"].nunique()):
        raise BuildError("Canonical row count does not equal the number of unique delivered order IDs.")
    # Validate canonical values against each repeated source group; singleton rows
    # are copied directly and are identical to their only source record.
    canonical_by_id = canonical.set_index("order_id")
    repeated_expected = repeated_rows.groupby("order_id", sort=False)[CANONICAL_BUSINESS_FIELDS].first()
    for order_id, expected_row in repeated_expected.iterrows():
        canonical_row = canonical_by_id.loc[order_id]
        for column in CANONICAL_BUSINESS_FIELDS:
            if not values_equal(canonical_row[column], expected_row[column]):
                raise BuildError(f"Canonical row {order_id} failed source-group comparison for `{column}`.")
    return canonical, len(delivered), len(delivered) - len(canonical)


def add_time_classifications(delivered):
    result = delivered.copy()
    local_time = parse_ist_timestamps(result["created_at_ist"], "Canonical delivered orders")
    result["order_hour_ist"] = local_time.dt.hour.astype("int64")
    result["order_date_ist"] = local_time.dt.strftime("%Y-%m-%d")
    result["is_night_order"] = result["order_hour_ist"].isin([0, 1, 2, 3])
    result["period_type"] = result["is_night_order"].map({True: "night", False: "day"})
    result["is_since_launch"] = local_time >= LAUNCH_DATE
    assert result["period_type"].isin(["night", "day"]).all()
    assert result["is_night_order"].eq(result["period_type"].eq("night")).all()
    expected_since_launch = local_time >= LAUNCH_DATE
    assert result["is_since_launch"].equals(expected_since_launch), "Since-launch flags do not match the inclusive launch cutoff."
    return result, local_time


def make_refund_datasets(business_orders, delivered_orders):
    status_refunded = business_orders["status"].astype("string").str.strip().str.upper().eq("REFUNDED")
    is_refund = parse_boolean(business_orders["is_refund"], "is_refund")
    if not status_refunded.astype(bool).equals(is_refund.astype(bool)):
        raise BuildError("REFUNDED status and is_refund flag disagree in business-analysis orders.")
    refunds = business_orders.loc[is_refund].copy()
    refunds["refund_transaction_id"] = refunds["order_id"].astype("string")
    refunds["refund_amount_abs"] = pd.to_numeric(refunds["gmv"], errors="coerce").abs()
    if not refunds["order_id"].astype("string").str.endswith("-R", na=False).all():
        raise BuildError("A refund transaction ID does not follow the observed final -R suffix convention.")
    expected_parent = refunds["order_id"].astype("string").str[:-2]
    if not refunds["parent_order_id"].astype("string").reset_index(drop=True).equals(expected_parent.reset_index(drop=True)):
        raise BuildError("A refund parent_order_id does not equal the refund ID with only its final -R removed.")

    delivered_ids = set(delivered_orders["order_id"])
    unmatched_mask = ~refunds["parent_order_id"].isin(delivered_ids)
    unmatched_rows = int(unmatched_mask.sum())
    unmatched_parents = int(refunds.loc[unmatched_mask, "parent_order_id"].nunique())
    assert unmatched_parents == 0, (
        f"Refund link validation failed: {unmatched_parents:,} unmatched parent IDs across "
        f"{unmatched_rows:,} refund rows. Sample IDs: "
        f"{', '.join(refunds.loc[unmatched_mask, 'parent_order_id'].astype(str).head(8)) or 'none'}."
    )

    summary = refunds.groupby("parent_order_id", as_index=False).agg(
        refund_transaction_count=("refund_transaction_id", "size"),
        total_refund_gmv=("gmv", "sum"),
        total_refunded_gmv_abs=("refund_amount_abs", "sum"),
    )
    assert int(summary["refund_transaction_count"].sum()) == len(refunds), "A refund transaction was lost from the parent summary."
    assert math.isclose(float(summary["total_refund_gmv"].sum()), float(pd.to_numeric(refunds["gmv"]).sum()), abs_tol=1e-8)
    assert set(summary["parent_order_id"]).issubset(delivered_ids)
    if not pd.to_numeric(refunds["gmv"], errors="coerce").lt(0).all():
        raise BuildError("Refund GMV contains a non-negative value; original signs were preserved and require review.")
    return refunds, summary, unmatched_rows, unmatched_parents


def enrich_with_experiment(delivered, assignments):
    assignment = assignments.copy()
    validate_columns(assignment, ["customer_id", "experiment_group", "assigned_at"], "Experiment assignments")
    if assignment["customer_id"].isna().any():
        raise BuildError("Experiment assignment has missing customer IDs.")
    duplicate_assignment = assignment["customer_id"].duplicated(keep=False)
    if duplicate_assignment.any():
        ids = ", ".join(assignment.loc[duplicate_assignment, "customer_id"].astype(str).drop_duplicates().head(8))
        raise BuildError(f"Experiment assignments are not unique by customer_id. Sample IDs: {ids}")
    group_counts = assignment["experiment_group"].value_counts().to_dict()
    if group_counts != EXPECTED_EXPERIMENT_COUNTS:
        raise BuildError(f"Unexpected experiment group counts: {group_counts}; expected {EXPECTED_EXPERIMENT_COUNTS}.")
    valid_groups = set(assignment["experiment_group"].dropna().astype(str)) == set(EXPECTED_EXPERIMENT_COUNTS)
    if not valid_groups:
        raise BuildError("Experiment assignments contain missing or unexpected group names.")

    joined = delivered.merge(
        assignment[["customer_id", "experiment_group", "assigned_at"]],
        on="customer_id", how="left", validate="many_to_one", indicator=True,
    )
    unmatched = joined["_merge"].ne("both")
    unmatched_ids = joined.loc[unmatched, "customer_id"].dropna().astype(str).drop_duplicates()
    if unmatched.any():
        raise BuildError(
            f"{int(unmatched.sum()):,} canonical delivered orders have unmatched experiment customers. "
            f"Sample customer IDs: {', '.join(unmatched_ids.head(8))}."
        )
    assert len(joined) == len(delivered), "Experiment join increased or decreased delivered-order row count."
    return joined.drop(columns="_merge"), group_counts


def add_rider_cost(enriched, hourly_costs):
    costs = hourly_costs.copy()
    validate_columns(costs, ["hour", "rider_cost_per_order"], "Rider hourly costs")
    costs["hour"] = pd.to_numeric(costs["hour"], errors="coerce")
    costs["rider_cost_per_order"] = pd.to_numeric(costs["rider_cost_per_order"], errors="coerce")
    valid_hours = costs["hour"].notna() & costs["hour"].eq(costs["hour"].round())
    expected_hours = set(range(24))
    observed_hours = set(costs["hour"].dropna().astype(int))
    finite_costs = costs["rider_cost_per_order"].dropna().map(math.isfinite).all()
    assert len(costs) == 24, f"Rider cost file must have 24 rows; found {len(costs)}."
    assert valid_hours.all() and observed_hours == expected_hours, f"Rider cost hours are incomplete/invalid: {sorted(observed_hours)}."
    assert costs["hour"].is_unique, "Rider cost file contains duplicate hour values."
    assert costs["rider_cost_per_order"].notna().all() and finite_costs and costs["rider_cost_per_order"].ge(0).all(), (
        "Rider hourly costs must be finite, non-null and non-negative."
    )
    lookup = costs.rename(columns={"hour": "order_hour_ist"})
    joined = enriched.merge(lookup, on="order_hour_ist", how="left", validate="many_to_one", indicator=True)
    missing_cost = joined["rider_cost_per_order"].isna() | joined["_merge"].ne("both")
    assert not missing_cost.any(), f"{int(missing_cost.sum()):,} delivered orders have no hourly rider cost."
    assert len(joined) == len(enriched), "Rider cost join changed delivered-order row count."
    return joined.drop(columns="_merge"), costs


def make_store_night_grid(stores, enriched, cost_sheet, last_observed_date):
    """Build every enabled store × night date, including dates with no orders."""
    validate_columns(stores, ["store_id", "city_normalized", "night_enabled"], "Cleaned stores")
    store_copy = stores.copy()
    store_copy["_night_enabled"] = parse_boolean(store_copy["night_enabled"], "night_enabled")
    enabled = store_copy.loc[store_copy["_night_enabled"]].copy()
    city_counts = enabled.groupby("city_normalized")["store_id"].nunique().to_dict()
    assert set(city_counts) == EXPECTED_CANONICAL_CITIES and all(count == 4 for count in city_counts.values()), (
        f"Expected four enabled stores in each canonical city; observed {city_counts}."
    )
    assert enabled["store_id"].is_unique and len(enabled) == 16, f"Expected 16 unique enabled stores; found {len(enabled)}."

    cost_key = "night_store_cost_per_store_per_night_inr"
    if cost_key not in cost_sheet:
        raise BuildError(f"cost_sheet.json is missing `{cost_key}`.")
    night_cost = cost_sheet[cost_key]
    if not isinstance(night_cost, (int, float)) or isinstance(night_cost, bool) or not math.isfinite(night_cost) or night_cost < 0:
        raise BuildError(f"`{cost_key}` must be a finite non-negative number; found {night_cost!r}.")

    dates = pd.date_range(LAUNCH_DATE.normalize(), pd.Timestamp(last_observed_date, tz="Asia/Kolkata"), freq="D")
    calendar = pd.DataFrame({"night_date": dates.strftime("%Y-%m-%d")})
    enabled["_join_key"] = 1
    calendar["_join_key"] = 1
    grid = enabled[["store_id", "city_normalized", "_join_key"]].merge(calendar, on="_join_key", how="inner").drop(columns="_join_key")
    grid["night_store_cost"] = float(night_cost)

    night_orders = enriched.loc[enriched["is_since_launch"] & enriched["is_night_order"]]
    counts = night_orders.groupby(["store_id", "order_date_ist"]).size().rename("night_delivered_order_count").reset_index()
    counts = counts.rename(columns={"order_date_ist": "night_date"})
    grid = grid.merge(counts, on=["store_id", "night_date"], how="left", validate="one_to_one")
    grid["night_delivered_order_count"] = grid["night_delivered_order_count"].fillna(0).astype(int)

    expected_rows = len(enabled) * len(calendar)
    assert len(grid) == expected_rows, f"Store-night grid has {len(grid):,} rows; expected {expected_rows:,}."
    assert not grid.duplicated(["store_id", "night_date"]).any(), "Store-night grid contains duplicate store/date pairs."
    assert set(grid["store_id"]) == set(enabled["store_id"]), "A disabled or missing store appears in the store-night grid."
    assert grid["night_store_cost"].map(math.isfinite).all() and grid["night_store_cost"].ge(0).all()
    zero_order_nights = int(grid["night_delivered_order_count"].eq(0).sum())
    assert zero_order_nights > 0, "Expected zero-order store-nights to be present, but none were found."
    return grid, len(enabled), len(calendar), zero_order_nights, city_counts


def validate_order_references(orders, customers, stores, riders):
    """Verify customer, store, rider IDs and normalized cities for business rows."""
    findings = []
    for label, id_column, dimension in [
        ("customer", "customer_id", customers),
        ("store", "store_id", stores),
        ("rider", "rider_id", riders),
    ]:
        if dimension[id_column].isna().any() or not dimension[id_column].is_unique:
            raise BuildError(f"The cleaned {label} dimension has missing or duplicate `{id_column}` values.")
        known_ids = set(dimension[id_column].dropna())
        unmatched = ~orders[id_column].isin(known_ids)
        if unmatched.any():
            sample = ", ".join(orders.loc[unmatched, id_column].dropna().astype(str).drop_duplicates().head(8))
            raise BuildError(f"{int(unmatched.sum()):,} business orders have unmatched {label} IDs. Sample IDs: {sample}.")

        city_by_id = dimension.set_index(id_column)["city_normalized"]
        referenced_city = orders[id_column].map(city_by_id)
        city_mismatch = ~orders["city_normalized"].eq(referenced_city).fillna(False)
        if city_mismatch.any():
            sample = ", ".join(orders.loc[city_mismatch, "order_id"].astype(str).drop_duplicates().head(8))
            raise BuildError(f"{int(city_mismatch.sum()):,} business orders have a city mismatch against their {label}. Sample order IDs: {sample}.")
        findings.append((label, len(orders), int(city_mismatch.sum())))
    return findings


def check_row(checks, name, expected, actual, passed, details=""):
    checks.append({
        "validation": name,
        "expected": str(expected),
        "actual": str(actual),
        "status": "PASS" if passed else "FAIL",
        "details": details,
    })


def write_outputs(outputs, checks, audit_lines):
    """Write new outputs and their reports only after all critical checks pass."""
    failed = [item for item in checks if item["status"] != "PASS"]
    if failed:
        description = "; ".join(f"{item['validation']}: {item['actual']}" for item in failed)
        raise BuildError("Critical analysis-dataset validation failed; no outputs written. " + description)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    output_counts = []
    for name, frame in outputs.items():
        frame.to_csv(PROCESSED_DIR / name, index=False)
        output_counts.append(f"- `{name}`: {len(frame):,} rows, {len(frame.columns):,} columns.\n")

    total_checks = len(checks)
    passed_checks = sum(item["status"] == "PASS" for item in checks)
    report = [
        "# Analysis dataset preparation audit\n\n",
        "The script read existing raw and processed inputs and wrote only the new analysis outputs listed below. It did not calculate any of the 12 KPIs.\n\n",
        "## Source files used\n\n",
        "- `data/raw/source_files/orders.csv` (raw row-count reconciliation only)\n",
        "- `data/processed/orders_business_analysis.csv`\n",
        "- `data/processed/orders_all_deduplicated.csv`\n",
        "- `data/processed/customers_cleaned.csv`\n",
        "- `data/processed/stores_cleaned.csv`\n",
        "- `data/processed/riders_cleaned.csv`\n",
        "- `data/processed/experiment_assignment_cleaned.csv`\n",
        "- `data/raw/source_files/cost_rider_by_hour.csv`\n",
        "- `data/raw/source_files/cost_sheet.json`\n\n",
        "## Output files\n\n",
        *output_counts,
        "\n## Preparation findings\n\n",
        *audit_lines,
        "\n## Validation summary\n\n",
        f"Checks: {total_checks:,}; passed: {passed_checks:,}; failed: {total_checks - passed_checks:,}.\n\n",
        "| Validation | Expected | Actual | Status | Details |\n|---|---|---|---|---|\n",
    ]
    for item in checks:
        cells = [str(item[key]).replace("|", "\\|").replace("\n", " ") for key in ["validation", "expected", "actual", "status", "details"]]
        report.append("| " + " | ".join(cells) + " |\n")

    (REPORT_DIR / "analysis_dataset_preparation_audit.md").write_text("".join(report), encoding="utf-8")
    pd.DataFrame(checks, columns=["validation", "expected", "actual", "status", "details"]).to_csv(
        REPORT_DIR / "analysis_dataset_validation_summary.csv", index=False
    )
    print(f"Analysis preparation validations: {passed_checks:,}/{total_checks:,} PASS, 0 FAIL")
    for name, frame in outputs.items():
        print(f"{name}: {len(frame):,} rows")
    print(f"Wrote {REPORT_DIR / 'analysis_dataset_preparation_audit.md'}")
    print(f"Wrote {REPORT_DIR / 'analysis_dataset_validation_summary.csv'}")


def main():
    input_paths = {
        "raw_orders_source": RAW_DIR / "orders.csv",
        "orders_business": PROCESSED_DIR / "orders_business_analysis.csv",
        "orders_all": PROCESSED_DIR / "orders_all_deduplicated.csv",
        "customers": PROCESSED_DIR / "customers_cleaned.csv",
        "stores": PROCESSED_DIR / "stores_cleaned.csv",
        "riders": PROCESSED_DIR / "riders_cleaned.csv",
        "experiment": PROCESSED_DIR / "experiment_assignment_cleaned.csv",
        "rider_costs": RAW_DIR / "cost_rider_by_hour.csv",
        "cost_sheet": RAW_DIR / "cost_sheet.json",
    }
    for path in input_paths.values():
        require_file(path)
    protected_paths = dict(input_paths)
    # Include every pre-existing raw and processed file in the read-only check.
    protected_paths.update({f"raw:{path.name}": path for path in RAW_DIR.iterdir() if path.is_file()})
    protected_paths.update({
        f"processed:{path.name}": path
        for path in PROCESSED_DIR.iterdir()
        if path.is_file() and path.name not in ANALYSIS_OUTPUT_NAMES
    })
    hashes_before = {name: sha256(path) for name, path in protected_paths.items()}

    frames = {name: read_csv(path) for name, path in input_paths.items() if name not in {"cost_sheet", "raw_orders_source"}}
    raw_orders_source = read_csv(input_paths["raw_orders_source"])
    try:
        with input_paths["cost_sheet"].open(encoding="utf-8") as handle:
            cost_sheet = json.load(handle)
    except Exception as error:
        raise BuildError(f"Could not read cost_sheet.json: {error}") from error

    orders_business = frames["orders_business"]
    orders_all = frames["orders_all"]
    customers = frames["customers"]
    stores = frames["stores"]
    riders = frames["riders"]
    assignments = frames["experiment"]
    rider_costs = frames["rider_costs"]
    validate_columns(orders_business, ["order_id", "customer_id", "store_id", "rider_id", "status", "is_test", "is_refund", "parent_order_id", "gmv", "discount", "delivery_fee", "created_at", "created_at_ist", "city", "city_normalized"], "Business orders")
    validate_columns(orders_all, ["order_id", "customer_id", "store_id", "rider_id", "status", "is_test", "is_refund", "created_at_ist", "city_normalized"], "All cleaned orders")
    validate_columns(customers, ["customer_id", "city_normalized"], "Cleaned customers")
    validate_columns(riders, ["rider_id", "city_normalized"], "Cleaned riders")

    reference_findings = validate_order_references(orders_business, customers, stores, riders)

    checks = []
    for name, frame in frames.items():
        check_row(checks, f"Input loads and has rows: {name}", "present and readable", f"{len(frame):,} rows x {len(frame.columns):,} columns", not frame.empty)
    raw_exact_duplicates = int(raw_orders_source.duplicated(keep="first").sum())
    raw_retained_expected = len(raw_orders_source) - raw_exact_duplicates
    raw_reconciliation_ok = len(orders_all) == raw_retained_expected
    check_row(checks, "Raw-to-cleaned order row reconciliation", f"{len(raw_orders_source):,} - {raw_exact_duplicates:,} = {raw_retained_expected:,}",
              f"raw={len(raw_orders_source):,}; all-cleaned={len(orders_all):,}", raw_reconciliation_ok)
    assert raw_reconciliation_ok, (
        f"Raw-to-cleaned row reconciliation failed: raw={len(raw_orders_source):,}, "
        f"exact duplicates={raw_exact_duplicates:,}, retained expected={raw_retained_expected:,}, "
        f"all-cleaned={len(orders_all):,}."
    )
    # Key relationship and schema checks on all required inputs.
    check_row(checks, "Business order rows are present in all-orders input", "business rows are a subset", f"business={len(orders_business):,}; all={len(orders_all):,}", len(orders_business) <= len(orders_all))
    check_row(checks, "Dimension keys are unique", "customer/store/rider IDs unique", f"customers={customers.customer_id.is_unique}; stores={stores.store_id.is_unique}; riders={riders.rider_id.is_unique}", customers.customer_id.is_unique and stores.store_id.is_unique and riders.rider_id.is_unique)
    numeric_order_columns = ["gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes"]
    numeric_order_types_ok = all(pd.api.types.is_numeric_dtype(orders_business[column]) for column in numeric_order_columns)
    check_row(checks, "Order amount and delivery-time columns are numeric", numeric_order_columns,
              {column: str(orders_business[column].dtype) for column in numeric_order_columns}, numeric_order_types_ok)
    for label, matched_rows, mismatches in reference_findings:
        check_row(checks, f"Business order {label} references and city match", f"{len(orders_business):,} resolved; 0 city mismatches", f"{matched_rows:,} resolved; {mismatches:,} mismatches", matched_rows == len(orders_business) and mismatches == 0)

    canonical, delivered_source_rows, duplicate_delivered_rows = make_canonical_delivered_orders(orders_business)
    check_row(checks, "Canonical delivered IDs are unique", "one row per order_id", f"{len(canonical):,} unique IDs", canonical["order_id"].is_unique)
    check_row(checks, "Canonical delivered rows contain no refunds", "0 refund rows", int(parse_boolean(canonical["is_refund"], "is_refund").sum()), not parse_boolean(canonical["is_refund"], "is_refund").any())
    check_row(checks, "Canonical business fields match every source group", "all checked fields invariant", f"{len(canonical):,} canonical rows validated", True)

    refunds, refund_summary, unmatched_refund_rows, unmatched_refund_parents = make_refund_datasets(orders_business, canonical)
    check_row(checks, "All refund rows preserved", f"{len(refunds):,} transactions", f"{len(refunds):,} transactions", True)
    check_row(checks, "Refund parent IDs match canonical delivered IDs", "0 unmatched parents", f"{unmatched_refund_parents:,} parents; {unmatched_refund_rows:,} rows", unmatched_refund_parents == 0)
    check_row(checks, "Parent refund transaction counts reconcile", f"{len(refunds):,}", int(refund_summary["refund_transaction_count"].sum()), int(refund_summary["refund_transaction_count"].sum()) == len(refunds))
    check_row(checks, "Parent refund GMV reconciles", float(pd.to_numeric(refunds["gmv"]).sum()), float(refund_summary["total_refund_gmv"].sum()), math.isclose(float(pd.to_numeric(refunds["gmv"]).sum()), float(refund_summary["total_refund_gmv"].sum()), abs_tol=1e-8))

    delivered_classified, delivered_time = add_time_classifications(canonical)
    exactly_one_period = delivered_classified["period_type"].isin(["night", "day"]).all() and delivered_classified["period_type"].notna().all()
    check_row(checks, "Every delivered order has one night/day period", "all rows exactly night or day", f"night={int(delivered_classified['is_night_order'].sum()):,}; day={int((~delivered_classified['is_night_order']).sum()):,}", exactly_one_period)
    since_launch_expected = delivered_time >= LAUNCH_DATE
    since_launch_valid = delivered_classified["is_since_launch"].equals(since_launch_expected)
    check_row(checks, "Since-launch flags match inclusive launch cutoff", "created_at_ist >= 2026-09-28 00:00 IST", f"{int(delivered_classified['is_since_launch'].sum()):,} true; mismatches={int((delivered_classified['is_since_launch'] != since_launch_expected).sum()):,}", since_launch_valid)
    final_observed_date = pd.to_datetime(orders_business["created_at_ist"], errors="coerce", utc=True).dt.tz_convert("Asia/Kolkata").dt.date.max()
    eligible_since_launch_date = pd.Timestamp(final_observed_date).date()

    enriched, group_counts = enrich_with_experiment(delivered_classified, assignments)
    check_row(checks, "Experiment assignment customer IDs are unique", "42,000 unique assignments", f"{assignments.customer_id.nunique():,} unique of {len(assignments):,}", assignments.customer_id.is_unique and len(assignments) == 42000)
    check_row(checks, "Experiment groups match expected counts", EXPECTED_EXPERIMENT_COUNTS, group_counts, group_counts == EXPECTED_EXPERIMENT_COUNTS)
    check_row(checks, "Experiment join preserves delivered row count", len(delivered_classified), len(enriched), len(enriched) == len(delivered_classified))
    check_row(checks, "Experiment join has no unmatched business customers", "0 unmatched", int(enriched["experiment_group"].isna().sum()), enriched["experiment_group"].notna().all())

    enriched_costed, validated_costs = add_rider_cost(enriched, rider_costs)
    check_row(checks, "Rider-hour costs cover all 24 unique hours", "hours 0-23 once", f"rows={len(validated_costs)}; unique={validated_costs.hour.nunique()}", len(validated_costs) == 24 and validated_costs.hour.is_unique and set(validated_costs.hour.astype(int)) == set(range(24)))
    check_row(checks, "Every delivered row has one finite rider cost", f"{len(enriched_costed):,} matched", f"{int(enriched_costed.rider_cost_per_order.notna().sum()):,} matched", enriched_costed["rider_cost_per_order"].notna().all() and enriched_costed["rider_cost_per_order"].map(math.isfinite).all())

    gross_margin_key = "gross_margin_on_goods"
    packaging_key = "packaging_cost_per_order"
    night_store_key = "night_store_cost_per_store_per_night_inr"
    required_costs = [gross_margin_key, packaging_key, night_store_key]
    missing_costs = [key for key in required_costs if key not in cost_sheet]
    if missing_costs:
        raise BuildError(f"cost_sheet.json is missing required cost inputs: {', '.join(missing_costs)}")
    bad_costs = [key for key in required_costs if not isinstance(cost_sheet[key], (int, float)) or isinstance(cost_sheet[key], bool) or not math.isfinite(cost_sheet[key]) or cost_sheet[key] < 0]
    if bad_costs:
        raise BuildError(f"cost_sheet.json has invalid non-finite/negative inputs: {', '.join(bad_costs)}")
    check_row(checks, "Cost-sheet values are finite and nonnegative", "gross margin, packaging, night store cost", {key: cost_sheet[key] for key in required_costs}, not bad_costs)

    store_grid, enabled_store_count, calendar_nights, zero_order_nights, city_enabled_counts = make_store_night_grid(
        stores, enriched_costed, cost_sheet, eligible_since_launch_date
    )
    check_row(checks, "Exactly 16 enabled stores included", 16, enabled_store_count, enabled_store_count == 16)
    check_row(checks, "Complete enabled-store/night-date grid", f"16 x {calendar_nights} = {16 * calendar_nights}", f"{len(store_grid)} rows", len(store_grid) == 16 * calendar_nights)
    check_row(checks, "Zero-order store-nights retained", "> 0", zero_order_nights, zero_order_nights > 0)
    check_row(checks, "No non-enabled stores in store-night grid", "only enabled store IDs", f"{store_grid.store_id.nunique()} distinct enabled IDs", store_grid.store_id.isin(stores.loc[parse_boolean(stores["night_enabled"], "night_enabled"), "store_id"]).all())
    check_row(checks, "Night store costs are finite and nonnegative", "all finite and >= 0", f"rows={len(store_grid)}; cost={cost_sheet[night_store_key]}", store_grid["night_store_cost"].map(math.isfinite).all() and store_grid["night_store_cost"].ge(0).all())

    # Required explicit assertions before any new output file is written.
    assert canonical["order_id"].is_unique, "Canonical delivered order IDs are not unique."
    assert not parse_boolean(canonical["is_refund"], "is_refund").any(), "Refund rows leaked into canonical delivered orders."
    assert len(refunds) == int(parse_boolean(orders_business["is_refund"], "is_refund").sum()), "Refund transactions were lost."
    assert unmatched_refund_parents == 0, "Unmatched refund parent count is not zero."
    assert math.isclose(float(refunds["gmv"].sum()), float(refund_summary["total_refund_gmv"].sum()), abs_tol=1e-8)
    assert exactly_one_period, "At least one delivered order lacks a night/day classification."
    assert since_launch_valid, "At least one since-launch flag is incorrect."
    assert assignments["customer_id"].is_unique, "Experiment assignments are not unique."
    assert len(enriched_costed) == len(delivered_classified), "Enrichment multiplied or dropped delivered orders."
    assert group_counts == EXPECTED_EXPERIMENT_COUNTS, "Experiment group counts are unexpected."
    assert len(validated_costs) == 24 and validated_costs["hour"].is_unique
    assert enriched_costed["rider_cost_per_order"].notna().all()
    assert enabled_store_count == 16
    assert len(store_grid) == enabled_store_count * calendar_nights
    assert zero_order_nights > 0
    assert store_grid["night_store_cost"].map(math.isfinite).all() and store_grid["night_store_cost"].ge(0).all()

    outputs = {
        "analysis_delivered_orders.csv": delivered_classified,
        "analysis_refund_transactions.csv": refunds,
        "analysis_refunds_by_order.csv": refund_summary,
        "analysis_delivered_orders_enriched.csv": enriched_costed,
        "analysis_store_night_costs.csv": store_grid,
    }
    hashes_after = {name: sha256(path) for name, path in protected_paths.items()}
    inputs_unchanged = hashes_before == hashes_after
    assert inputs_unchanged, "An input source file changed while preparing analysis datasets."
    check_row(checks, "Existing raw and processed inputs remain unchanged", "same SHA-256 before/after", inputs_unchanged, inputs_unchanged)

    refund_parents = int(refund_summary["parent_order_id"].nunique())
    night_count = int(delivered_classified["is_night_order"].sum())
    day_count = len(delivered_classified) - night_count
    since_launch_count = int(delivered_classified["is_since_launch"].sum())
    experiment_date_text = ", ".join(sorted(assignments["assigned_at"].astype(str).unique()))
    audit_lines = [
        f"- Raw-to-cleaned-to-analysis order rows: raw **{len(raw_orders_source):,}**; exact full-row duplicates removed **{raw_exact_duplicates:,}**; retained all-orders **{len(orders_all):,}**; business-analysis **{len(orders_business):,}**; canonical delivered analysis **{len(delivered_classified):,}**.\n",
        f"- Input shape/type review: orders_business={len(orders_business):,}×{len(orders_business.columns)}; orders_all={len(orders_all):,}×{len(orders_all.columns)}; customers={len(customers):,}×{len(customers.columns)}; stores={len(stores):,}×{len(stores.columns)}; riders={len(riders):,}×{len(riders.columns)}; assignments={len(assignments):,}×{len(assignments.columns)}; order amount/duration fields are numeric; hourly cost fields are validated numeric.\n",
        f"- Business-analysis cleaned orders: **{len(orders_business):,}** rows; canonical delivered analysis rows: **{len(delivered_classified):,}**. Input IDs and normalized city references to customer/store/rider dimensions all resolve.\n",
        f"- Delivered source rows before canonical grouping: {delivered_source_rows:,}; repeated delivered rows represented once: {duplicate_delivered_rows:,}.\n",
        f"- Refund transactions retained: **{len(refunds):,}**; parent orders with refunds: **{refund_parents:,}**; unmatched parent rows/IDs: **{unmatched_refund_rows:,}/{unmatched_refund_parents:,}**.\n",
        "- Repeated non-refund delivered IDs were checked against the Phase 3.1 business-field audit and grouped only after every KPI-relevant business field matched. A deterministic lexicographically smallest full source-row key selects representative non-business metadata; sorted source-system/city/raw-timestamp variants are retained in added provenance columns. Refund transactions are never canonicalized.\n",
        f"- Time classification: night **{night_count:,}**, day **{day_count:,}**; since-launch delivered orders **{since_launch_count:,}**. Every delivered order has exactly one period, and launch flags use the inclusive 2026-09-28 IST cutoff.\n",
        f"- Experiment join: **{len(enriched_costed):,}** delivered rows in and out; unmatched business customer references: 0. Assignment rows remain in the existing separate dataset. Expected groups validated: free_delivery **{group_counts['free_delivery']:,}**, control **{group_counts['control']:,}**. `assigned_at` is date-only `{experiment_date_text}` with no time or timezone, so order-vs-assignment sequence on launch day cannot be established.\n",
        f"- Rider hourly cost mapping: **24** unique hours (0–23); every canonical delivered row received exactly one finite non-negative cost from the input CSV.\n",
        f"- Enabled stores: **{enabled_store_count}** (four in each canonical city); store-night grid: **{len(store_grid):,}** rows = {enabled_store_count} stores × {calendar_nights} dates from 2026-09-28 through {eligible_since_launch_date}. Store-nights with zero canonical delivered night orders retained: **{zero_order_nights:,}**.\n",
        "- Unresolved limitations: experiment assignment timestamps have date-only precision, so the source does not show whether launch-day orders came before or after assignment. The existing KPI methodology retains the full assignment cohort but flags this limitation. No KPI values were calculated.\n",
    ]
    write_outputs(outputs, checks, audit_lines)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Analysis dataset preparation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
