"""Calculate Zippto Night Owl KPIs from the validated Phase 3.2 datasets."""

from pathlib import Path
import hashlib
import json
import math
import re
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "source_files"
PROCESSED_DIR = ROOT / "data" / "processed"
REPORT_DIR = ROOT / "reports"
LAUNCH = pd.Timestamp("2026-09-28 00:00:00", tz="Asia/Kolkata")

RESULT_PATH = PROCESSED_DIR / "kpi_results.csv"
AUDIT_PATH = REPORT_DIR / "kpi_calculation_audit.md"
VALIDATION_PATH = REPORT_DIR / "kpi_validation_summary.csv"
OUTPUT_NAMES = {RESULT_PATH.name}


class KPIError(RuntimeError):
    """A clear error for an invalid input or critical KPI validation failure."""


def require_file(path):
    if not path.is_file():
        raise FileNotFoundError(f"Required KPI input not found: {path}")
    return path


def read_csv(path):
    require_file(path)
    try:
        return pd.read_csv(path)
    except Exception as error:
        raise KPIError(f"Could not read {path}: {error}") from error


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def add_check(checks, name, expected, actual, passed, details=""):
    checks.append({
        "validation": name,
        "expected": str(expected),
        "actual": str(actual),
        "status": "PASS" if passed else "FAIL",
        "details": details,
    })


def require_columns(frame, columns, label):
    missing = sorted(set(columns) - set(frame.columns))
    if missing:
        raise KPIError(f"{label} is missing required columns: {', '.join(missing)}")


def numeric_values(frame, columns, label):
    """Return numeric copies and stop if a financial field is missing or invalid."""
    result = {}
    for column in columns:
        values = pd.to_numeric(frame[column], errors="coerce")
        invalid = values.isna() | ~values.map(lambda value: math.isfinite(value) if pd.notna(value) else False)
        if invalid.any():
            sample = ", ".join(frame.loc[invalid, "order_id"].astype(str).head(8)) if "order_id" in frame else "n/a"
            raise KPIError(f"{label}.{column} has {int(invalid.sum()):,} missing, invalid, or infinite values. Sample IDs: {sample}.")
        result[column] = values
    return result


def result_row(kpi_id, name, dimension, value, numerator, denominator, result, unit, formula):
    return {
        "kpi_id": kpi_id,
        "kpi_name": name,
        "dimension": dimension,
        "dimension_value": value,
        "numerator": numerator,
        "denominator": denominator,
        "result": result,
        "unit": unit,
        "formula_or_definition": formula,
    }


def safe_divide(numerator, denominator, label):
    if denominator == 0:
        return None
    value = numerator / denominator
    if not math.isfinite(value):
        raise KPIError(f"{label} produced a non-finite result.")
    return value


def format_number(value):
    """Format calculation components for the readable Markdown audit."""
    if value is None or pd.isna(value):
        return "not applicable"
    number = float(value)
    if number.is_integer():
        return f"{int(number):,}"
    return f"{number:,.4f}"


def format_result(value, unit):
    if value is None or pd.isna(value):
        return "undefined"
    number = float(value)
    if unit == "%":
        return f"{number:,.2f}%"
    if unit in {"INR", "INR/order"}:
        return f"₹{number:,.2f}"
    if unit == "orders/user":
        return f"{number:.6f}"
    return format_number(number)


def read_approved_duplicate_count():
    text = (REPORT_DIR / "cleaning_audit.md").read_text(encoding="utf-8")
    match = re.search(r"Exact full-row duplicates removed:\s*([\d,]+)", text)
    if not match:
        raise KPIError("Could not find the approved exact duplicate count in reports/cleaning_audit.md.")
    return int(match.group(1).replace(",", ""))


def parse_bool_values(series, label):
    """Read a boolean-like column without treating strings as truthy by default."""
    accepted = {"true": True, "false": False, "1": True, "0": False, "yes": True, "no": False}
    parsed = []
    for index, value in series.items():
        if isinstance(value, bool):
            parsed.append(value)
            continue
        if pd.isna(value) or str(value).strip().casefold() not in accepted:
            raise KPIError(f"Unexpected or missing boolean value in {label} at row {index}: {value!r}.")
        parsed.append(accepted[str(value).strip().casefold()])
    return pd.Series(parsed, index=series.index, dtype="bool")


def comparable_column(frame, column, label):
    """Return a consistently typed column for row-by-row dataset comparisons."""
    values = frame[column]
    if column in {"is_night_order", "is_since_launch"}:
        return parse_bool_values(values, f"{label}.{column}")
    if column in {"gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes", "order_hour_ist"}:
        numeric = pd.to_numeric(values, errors="coerce")
        if numeric.isna().any():
            raise KPIError(f"{label}.{column} has missing or invalid values during alignment validation.")
        return numeric
    if column == "created_at_ist":
        timestamps = pd.to_datetime(values, errors="coerce", utc=True)
        if timestamps.isna().any():
            raise KPIError(f"{label}.{column} has invalid timestamps during alignment validation.")
        return timestamps
    return values.astype("string").fillna("<MISSING>").str.strip()


def compare_order_fields(enriched, delivered, columns):
    """Count field-level mismatches while preserving the validated row sequence."""
    mismatch_count = 0
    mismatch_details = []
    mismatch_order_ids = set()
    for column in columns:
        if column not in enriched.columns or column not in delivered.columns:
            continue
        enriched_values = comparable_column(enriched, column, "enriched")
        delivered_values = comparable_column(delivered, column, "delivered")
        different = enriched_values.ne(delivered_values)
        count = int(different.sum())
        mismatch_count += count
        if count:
            mismatch_order_ids.update(enriched.loc[different, "order_id"].astype(str).tolist())
        mismatch_details.append(f"{column}={count}")
    return mismatch_count, len(mismatch_order_ids), "; ".join(mismatch_details), sorted(mismatch_order_ids)[:8]


def make_parent_financial_frame(delivered, refund_summary):
    """Join parent-level refunds to delivered parents without changing either input."""
    refund_lookup = refund_summary.rename(columns={"parent_order_id": "_refund_parent_id"})
    parent_financial = delivered.merge(
        refund_lookup[["_refund_parent_id", "refund_transaction_count", "total_refund_gmv", "total_refunded_gmv_abs"]],
        left_on="order_id", right_on="_refund_parent_id", how="left", validate="one_to_one", indicator=True,
    )
    has_refund = parent_financial["_merge"].eq("both")
    if parent_financial.loc[has_refund, ["refund_transaction_count", "total_refund_gmv", "total_refunded_gmv_abs"]].isna().any().any():
        raise KPIError("A matched refund parent has missing transaction count or refund amount.")
    # A missing summary row means the parent has no refund transaction. That
    # structural absence is explicitly converted to zero only after this check.
    parent_financial["refund_transaction_count"] = parent_financial["refund_transaction_count"].fillna(0).astype(int)
    parent_financial["total_refund_gmv"] = parent_financial["total_refund_gmv"].fillna(0.0)
    parent_financial["total_refunded_gmv_abs"] = parent_financial["total_refunded_gmv_abs"].fillna(0.0)
    return parent_financial.drop(columns=["_refund_parent_id", "_merge"])


def main():
    input_paths = {
        "delivered": PROCESSED_DIR / "analysis_delivered_orders.csv",
        "refund_transactions": PROCESSED_DIR / "analysis_refund_transactions.csv",
        "refund_summary": PROCESSED_DIR / "analysis_refunds_by_order.csv",
        "enriched": PROCESSED_DIR / "analysis_delivered_orders_enriched.csv",
        "store_nights": PROCESSED_DIR / "analysis_store_night_costs.csv",
        "assignments": PROCESSED_DIR / "experiment_assignment_cleaned.csv",
        "customers": PROCESSED_DIR / "customers_cleaned.csv",
        "stores": PROCESSED_DIR / "stores_cleaned.csv",
        "raw_orders": RAW_DIR / "orders.csv",
        "rider_costs": RAW_DIR / "cost_rider_by_hour.csv",
    }
    for path in input_paths.values():
        require_file(path)
    cost_sheet_path = require_file(RAW_DIR / "cost_sheet.json")
    cleaning_audit_path = require_file(REPORT_DIR / "cleaning_audit.md")

    # Protect every existing raw and processed file except the result written here.
    protected_paths = dict(input_paths)
    protected_paths["cost_sheet"] = cost_sheet_path
    protected_paths.update({f"raw:{p.name}": p for p in RAW_DIR.iterdir() if p.is_file()})
    protected_paths.update({f"processed:{p.name}": p for p in PROCESSED_DIR.iterdir() if p.is_file() and p.name not in OUTPUT_NAMES})
    hashes_before = {name: file_hash(path) for name, path in protected_paths.items()}

    delivered = read_csv(input_paths["delivered"])
    refunds = read_csv(input_paths["refund_transactions"])
    refund_summary = read_csv(input_paths["refund_summary"])
    enriched = read_csv(input_paths["enriched"])
    store_nights = read_csv(input_paths["store_nights"])
    assignments = read_csv(input_paths["assignments"])
    customers = read_csv(input_paths["customers"])
    stores = read_csv(input_paths["stores"])
    raw_orders = read_csv(input_paths["raw_orders"])
    rider_costs = read_csv(input_paths["rider_costs"])
    with cost_sheet_path.open(encoding="utf-8") as handle:
        cost_sheet = json.load(handle)

    checks = []
    required_delivered = ["order_id", "customer_id", "store_id", "status", "is_test", "gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes", "city_normalized", "created_at_ist", "order_hour_ist", "order_date_ist", "is_night_order", "period_type", "is_since_launch"]
    require_columns(delivered, required_delivered, "Canonical delivered orders")
    require_columns(enriched, required_delivered + ["experiment_group", "rider_cost_per_order"], "Enriched delivered orders")
    require_columns(refunds, ["refund_transaction_id", "order_id", "parent_order_id", "gmv", "refund_amount_abs"], "Refund transactions")
    require_columns(refund_summary, ["parent_order_id", "refund_transaction_count", "total_refund_gmv", "total_refunded_gmv_abs"], "Refund summary")
    require_columns(store_nights, ["store_id", "city_normalized", "night_date", "night_store_cost", "night_delivered_order_count"], "Store-night costs")
    require_columns(assignments, ["customer_id", "experiment_group", "assigned_at"], "Experiment assignments")

    for name, frame in [("delivered", delivered), ("refund transactions", refunds), ("refund summary", refund_summary), ("enriched delivered", enriched), ("store-night grid", store_nights), ("assignments", assignments)]:
        add_check(checks, f"Input readable: {name}", "readable dataset", f"{len(frame):,} rows x {len(frame.columns):,} columns", not frame.empty)

    is_test = parse_bool_values(delivered["is_test"], "delivered.is_test")
    status_delivered = delivered["status"].astype("string").str.strip().str.upper().eq("DELIVERED")
    if is_test.any() or not status_delivered.all():
        raise KPIError("Canonical delivered input contains test or non-delivered records.")
    if not delivered["order_id"].is_unique:
        raise KPIError("Canonical delivered dataset contains repeated order_id values.")
    add_check(checks, "Canonical delivered population", "unique non-test DELIVERED rows", f"{len(delivered):,} unique delivered orders", True)

    same_row_count = len(enriched) == len(delivered)
    same_index = enriched.index.equals(delivered.index)
    if same_row_count:
        different_order_ids = enriched["order_id"].astype("string").ne(delivered["order_id"].astype("string"))
        order_id_mismatches = int(different_order_ids.sum())
        sample_ids = enriched.loc[different_order_ids, "order_id"].astype(str).head(8).tolist()
    else:
        order_id_mismatches = abs(len(enriched) - len(delivered))
        sample_ids = []
    row_alignment_ok = same_row_count and same_index and order_id_mismatches == 0
    add_check(
        checks,
        "Enriched and canonical delivered row order alignment",
        "same row count, same index, and identical order_id at every row",
        f"row_count_equal={same_row_count}; index_equal={same_index}; order_id_mismatches={order_id_mismatches}",
        row_alignment_ok,
        f"sample enriched order IDs at mismatched rows={sample_ids}",
    )
    if not row_alignment_ok:
        raise KPIError(
            "Enriched and canonical delivered rows are not identically aligned. "
            f"Rows={len(enriched):,}/{len(delivered):,}; index_equal={same_index}; "
            f"order_id mismatches={order_id_mismatches:,}; sample enriched order IDs={sample_ids}."
        )

    aligned_fields = [
        "customer_id", "store_id", "city_normalized", "created_at_ist", "order_hour_ist",
        "order_date_ist", "is_night_order", "period_type", "is_since_launch", "gmv",
        "discount", "delivery_fee", "promised_minutes", "delivered_minutes",
    ]
    field_mismatch_count, mismatch_row_count, mismatch_detail, mismatch_order_ids = compare_order_fields(
        enriched, delivered, aligned_fields
    )
    add_check(
        checks,
        "Enriched and canonical delivered field alignment",
        "0 row-by-row mismatches across all shared KPI fields",
        f"field_mismatches={field_mismatch_count}; affected_rows={mismatch_row_count}; {mismatch_detail}",
        field_mismatch_count == 0,
        f"sample order IDs={mismatch_order_ids}",
    )
    if field_mismatch_count:
        raise KPIError(
            f"Enriched/canonical field alignment found {field_mismatch_count:,} mismatches "
            f"across {mismatch_row_count:,} rows. Per-field counts: {mismatch_detail}. "
            f"Sample order IDs: {mismatch_order_ids}."
        )

    assignment_group_values = set(enriched["experiment_group"].dropna().astype(str))
    missing_enriched_groups = int(enriched["experiment_group"].isna().sum())
    if missing_enriched_groups or assignment_group_values != {"free_delivery", "control"}:
        raise KPIError(f"Enriched experiment group is missing or unexpected: missing={missing_enriched_groups:,}; groups={assignment_group_values}.")
    assignment_ids_unique = assignments["customer_id"].notna().all() and assignments["customer_id"].is_unique
    assignment_group_values = set(assignments["experiment_group"].dropna().astype(str))
    assignment_groups_valid = assignment_group_values == {"free_delivery", "control"} and assignments["experiment_group"].notna().all()
    if not assignment_ids_unique or not assignment_groups_valid:
        raise KPIError(
            "Experiment assignments cannot support a one-to-one group check: "
            f"unique_nonmissing_customer_ids={assignment_ids_unique}; "
            f"valid_nonmissing_groups={assignment_groups_valid}; groups={assignment_group_values}."
        )
    assignment_group_by_customer = assignments.set_index("customer_id")["experiment_group"]
    expected_enriched_groups = enriched["customer_id"].map(assignment_group_by_customer)
    group_mismatches = expected_enriched_groups.isna() | enriched["experiment_group"].astype("string").ne(expected_enriched_groups.astype("string"))
    group_mismatch_count = int(group_mismatches.sum())
    group_mismatch_samples = enriched.loc[group_mismatches, ["order_id", "customer_id", "experiment_group"]].copy()
    group_mismatch_samples["assigned_experiment_group"] = expected_enriched_groups.loc[group_mismatches]
    sample_group_rows = group_mismatch_samples.head(8).to_dict("records")
    add_check(
        checks,
        "Enriched experiment groups match customer assignments",
        "0 mismatches; every delivered customer maps to exactly one assignment",
        f"mismatches={group_mismatch_count}; assignment_customer_ids_unique={assignment_ids_unique}",
        group_mismatch_count == 0,
        f"sample order/customer/group rows={sample_group_rows}",
    )
    if group_mismatch_count:
        raise KPIError(
            f"Experiment group mapping has {group_mismatch_count:,} mismatches. "
            f"Sample order/customer/group rows: {sample_group_rows}."
        )
    customer_ids = set(customers["customer_id"].dropna())
    unmatched_delivered_customers = ~delivered["customer_id"].isin(customer_ids)
    unmatched_assignment_customers = ~assignments["customer_id"].isin(customer_ids)
    if unmatched_delivered_customers.any() or unmatched_assignment_customers.any():
        raise KPIError(
            f"Customer references do not resolve: delivered rows={int(unmatched_delivered_customers.sum()):,}; "
            f"assignment rows={int(unmatched_assignment_customers.sum()):,}."
        )
    add_check(checks, "Experiment and delivered customer references resolve", "0 unmatched customer IDs", f"delivered={int(unmatched_delivered_customers.sum()):,}; assignments={int(unmatched_assignment_customers.sum()):,}", True)

    # Refunded parents must all be canonical delivered IDs; do not infer links from transaction time.
    delivered_ids = set(delivered["order_id"])
    refund_parent_ids = set(refunds["parent_order_id"])
    unmatched_refund_ids = refund_parent_ids - delivered_ids
    assert not unmatched_refund_ids, f"Unmatched refund parent IDs: {sorted(unmatched_refund_ids)[:8]}"
    assert len(refunds) == int(pd.to_numeric(refund_summary["refund_transaction_count"]).sum()), "Refund transaction count does not reconcile."
    transaction_gmv = pd.to_numeric(refunds["gmv"], errors="coerce")
    summary_gmv = pd.to_numeric(refund_summary["total_refund_gmv"], errors="coerce")
    if transaction_gmv.isna().any() or summary_gmv.isna().any() or not transaction_gmv.map(math.isfinite).all() or not summary_gmv.map(math.isfinite).all():
        raise KPIError("Refund GMV contains missing, invalid, or non-finite values.")
    refund_totals_reconcile = math.isclose(float(transaction_gmv.sum()), float(summary_gmv.sum()), rel_tol=0, abs_tol=1e-7)
    if not refund_totals_reconcile:
        raise KPIError("Transaction-level and parent-level refund GMV totals do not reconcile.")
    add_check(checks, "Refund parent links and totals reconcile", "0 unmatched; transaction counts and GMV totals equal", f"refund rows={len(refunds):,}; parents={refund_summary.parent_order_id.nunique():,}; GMV={transaction_gmv.sum():.2f}; unmatched=0", True)

    if not refunds["refund_transaction_id"].is_unique:
        # Repeated refund IDs are distinct transaction rows in this dataset; the source
        # identifier may repeat, so preservation is validated by row/count reconciliation.
        repeated_refund_ids = int(refunds["refund_transaction_id"].duplicated(keep=False).sum())
    else:
        repeated_refund_ids = 0
    refund_gmv = pd.to_numeric(refunds["gmv"], errors="coerce")
    if not refund_gmv.lt(0).all():
        raise KPIError("Refund transactions contain non-negative GMV; methodology requires negative refund rows.")
    add_check(checks, "Refund transaction rows and signs", "all rows retained; all GMV negative", f"rows={len(refunds):,}; repeated transaction IDs={repeated_refund_ids:,}; negative rows={int(refund_gmv.lt(0).sum()):,}", len(refunds) == 10086 and refund_gmv.lt(0).all())

    rider_hour = pd.to_numeric(rider_costs["hour"], errors="coerce")
    rider_hour_cost = pd.to_numeric(rider_costs["rider_cost_per_order"], errors="coerce")
    expected_hour_set = set(range(24))
    if len(rider_costs) != 24 or rider_hour.isna().any() or not rider_hour.eq(rider_hour.round()).all() or set(rider_hour.astype(int)) != expected_hour_set or not rider_hour.is_unique:
        raise KPIError("Rider hourly source must contain each numeric integer hour 0-23 exactly once.")
    if rider_hour_cost.isna().any() or not rider_hour_cost.map(math.isfinite).all() or rider_hour_cost.lt(0).any():
        raise KPIError("Rider hourly source has missing, non-finite, or negative cost values.")
    rider_cost_map = dict(zip(rider_hour.astype(int), rider_hour_cost))

    # Validate numeric inputs before any financial aggregation.
    delivered_numbers = numeric_values(delivered, ["gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes"], "delivered")
    enriched_numbers = numeric_values(enriched, ["gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes", "rider_cost_per_order"], "enriched")
    refund_numbers = numeric_values(refunds, ["gmv", "refund_amount_abs"], "refunds")
    refund_summary_numbers = numeric_values(refund_summary, ["total_refund_gmv", "total_refunded_gmv_abs"], "refund summary")
    store_cost_values = pd.to_numeric(store_nights["night_store_cost"], errors="coerce")
    if store_cost_values.isna().any() or not store_cost_values.map(math.isfinite).all() or store_cost_values.lt(0).any():
        raise KPIError("Store-night costs contain missing, invalid, infinite, or negative values.")
    add_check(checks, "Financial and duration values are finite", "no null, invalid, or infinite values", f"orders={len(delivered):,}; refunds={len(refunds):,}; store nights={len(store_nights):,}", True)

    # Recalculate time classifications from timezone-aware IST timestamps.
    timestamps_utc = pd.to_datetime(delivered["created_at_ist"], errors="coerce", utc=True)
    if timestamps_utc.isna().any():
        raise KPIError(f"{int(timestamps_utc.isna().sum()):,} canonical delivered timestamps are invalid.")
    timestamps_ist = timestamps_utc.dt.tz_convert("Asia/Kolkata")
    calculated_night = timestamps_ist.dt.hour.isin([0, 1, 2, 3])
    calculated_since_launch = timestamps_ist >= LAUNCH
    stored_night_flags = parse_bool_values(delivered["is_night_order"], "delivered.is_night_order")
    stored_since_flags = parse_bool_values(delivered["is_since_launch"], "delivered.is_since_launch")
    time_flags_valid = (
        stored_night_flags.equals(calculated_night)
        and delivered["period_type"].equals(calculated_night.map({True: "night", False: "day"}))
        and stored_since_flags.equals(calculated_since_launch)
        and delivered["order_hour_ist"].astype(int).equals(timestamps_ist.dt.hour.astype(int))
    )
    if not time_flags_valid:
        raise KPIError("Stored night/day or since-launch classifications disagree with created_at_ist.")
    add_check(checks, "Inclusive since-launch and IST night/day rules", "cutoff >= 2026-09-28 00:00 IST; night hours 0-3; day hours 4-23", f"since-launch={int(calculated_since_launch.sum()):,}; night={int(calculated_night.sum()):,}; day={int((~calculated_night).sum()):,}; flags match", time_flags_valid)

    # Check the enriched copy against the independent IST-derived classification too.
    enriched_night_flags = parse_bool_values(enriched["is_night_order"], "enriched.is_night_order")
    enriched_since_flags = parse_bool_values(enriched["is_since_launch"], "enriched.is_since_launch")
    enriched_order_hours = pd.to_numeric(enriched["order_hour_ist"], errors="coerce")
    expected_order_dates = timestamps_ist.dt.strftime("%Y-%m-%d")
    enriched_order_dates = enriched["order_date_ist"].astype("string").str[:10]
    enriched_time_fields_match = (
        enriched_night_flags.equals(calculated_night)
        and enriched_since_flags.equals(calculated_since_launch)
        and enriched_order_hours.notna().all()
        and enriched_order_hours.astype(int).equals(timestamps_ist.dt.hour.astype(int))
        and enriched_order_dates.equals(expected_order_dates.astype("string"))
        and enriched["period_type"].astype("string").equals(calculated_night.map({True: "night", False: "day"}).astype("string"))
    )
    critical_field_mismatch_count, critical_affected_rows, critical_details, critical_order_ids = compare_order_fields(
        enriched,
        delivered,
        ["store_id", "city_normalized", "created_at_ist", "order_hour_ist", "order_date_ist", "is_night_order", "period_type", "is_since_launch"],
    )
    time_store_alignment_ok = enriched_time_fields_match and critical_field_mismatch_count == 0
    add_check(
        checks,
        "Enriched IST time and store-field alignment",
        "0 classification mismatches against recalculated IST and 0 canonical store/city/time field mismatches",
        f"calculated_time_match={enriched_time_fields_match}; field_mismatches={critical_field_mismatch_count}; affected_rows={critical_affected_rows}; {critical_details}",
        time_store_alignment_ok,
        f"sample order IDs={critical_order_ids}",
    )
    if not time_store_alignment_ok:
        raise KPIError(
            "Enriched IST time/store alignment failed. "
            f"calculated_time_match={enriched_time_fields_match}; field_mismatches={critical_field_mismatch_count}; "
            f"per-field counts={critical_details}; sample order IDs={critical_order_ids}."
        )

    order_ids = set(delivered["order_id"])
    delivered_id_refunds = refund_summary["parent_order_id"].isin(order_ids).all()
    if not delivered_id_refunds:
        raise KPIError("At least one parent-level refund does not match a canonical delivered order.")
    parent_financial = make_parent_financial_frame(delivered, refund_summary)
    launched = parent_financial.loc[calculated_since_launch].copy()
    launched["_gmv"] = delivered_numbers["gmv"].loc[launched.index]
    launched["_refund_gmv"] = pd.to_numeric(launched["total_refund_gmv"], errors="coerce")
    launched["_refund_abs"] = pd.to_numeric(launched["total_refunded_gmv_abs"], errors="coerce")
    if launched[["_gmv", "_refund_gmv", "_refund_abs"]].isna().any().any():
        raise KPIError("A launched delivered parent has a missing GMV or refund amount after the explicit no-refund zero rule.")

    # Preflight the entire fixed-cost grid and enabled-store coverage before KPI 6/7.
    enabled_flags = parse_bool_values(stores["night_enabled"], "stores.night_enabled")
    enabled_stores = stores.loc[enabled_flags]
    city_enabled_counts = enabled_stores.groupby("city_normalized")["store_id"].nunique().to_dict()
    if len(enabled_stores) != 16 or set(city_enabled_counts) != {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"} or any(value != 4 for value in city_enabled_counts.values()):
        raise KPIError(f"Expected 16 enabled stores, four per canonical city; observed {city_enabled_counts}.")
    store_ids = set(enabled_stores["store_id"])
    grid_dates = pd.to_datetime(store_nights["night_date"], errors="coerce")
    if len(store_nights) != 912 or store_nights[["store_id", "night_date"]].duplicated().any():
        raise KPIError(f"Contribution-margin calculation requires 912 unique store-night rows; found {len(store_nights):,}.")
    if store_nights["store_id"].nunique() != 16 or set(store_nights["store_id"]) != store_ids:
        raise KPIError("Store-night grid does not contain exactly the 16 night-enabled store IDs.")
    if grid_dates.isna().any() or grid_dates.nunique() != 57 or grid_dates.min() != pd.Timestamp("2026-09-28") or grid_dates.max() != pd.Timestamp("2026-11-23"):
        raise KPIError("Store-night grid date coverage is not the expected complete 2026-09-28 through 2026-11-23 range.")
    if not store_nights.groupby("store_id")["night_date"].nunique().eq(57).all():
        raise KPIError("At least one enabled store does not have all 57 applicable store-night rows.")
    fixed_cost_total = float(store_cost_values.sum())
    night_store_cost_input = float(cost_sheet["night_store_cost_per_store_per_night_inr"])
    if not store_cost_values.eq(night_store_cost_input).all() or not math.isclose(fixed_cost_total, 912 * night_store_cost_input, abs_tol=1e-7):
        raise KPIError("Fixed store-night costs do not reconcile to all 912 grid rows.")
    zero_order_store_nights = int(pd.to_numeric(store_nights["night_delivered_order_count"], errors="coerce").eq(0).sum())
    if zero_order_store_nights != 16:
        raise KPIError(f"Expected 16 zero-order store-nights from the validated preparation grid; found {zero_order_store_nights}.")
    add_check(checks, "Full store-night grid preflight", "16 enabled stores x 57 nights = 912 rows", f"{len(store_nights)} rows; fixed cost={fixed_cost_total:.2f}; zero-order nights={zero_order_store_nights}", True)

    results = []
    # KPI 1: all canonical delivered orders, across the full data period.
    kpi1_count = int(delivered["order_id"].nunique())
    results.append(result_row(1, "Total canonical delivered orders", "overall", "all weeks", kpi1_count, None, kpi1_count, "orders", "count distinct canonical delivered order_id; exclude test/refund rows"))

    # KPI 2: city net GMV uses negative refund amounts linked to each eligible parent.
    city_rows = []
    for city, group in launched.groupby("city_normalized", sort=True):
        delivered_gmv = float(group["_gmv"].sum())
        refund_gmv_sum = float(group["_refund_gmv"].sum())
        net_gmv = delivered_gmv + refund_gmv_sum
        city_rows.append({"city": city, "delivered_gmv": delivered_gmv, "refund_gmv": refund_gmv_sum, "net_gmv": net_gmv, "orders": len(group)})
    city_rows.sort(key=lambda row: row["net_gmv"], reverse=True)
    for rank, row in enumerate(city_rows, start=1):
        results.append(result_row(2, "Net GMV by city since launch", "city", row["city"], row["delivered_gmv"] + row["refund_gmv"], None, row["net_gmv"], "INR", f"rank={rank}; delivered GMV + associated negative refund GMV; delivered GMV={row['delivered_gmv']:.2f}; refunds={row['refund_gmv']:.2f}"))

    launched_night = launched[calculated_night.loc[launched.index]]
    launched_day = launched[~calculated_night.loc[launched.index]]
    all_since_count = len(launched)
    night_since_count = len(launched_night)
    day_since_count = len(launched_day)
    assert night_since_count + day_since_count == all_since_count
    results.append(result_row(3, "Night delivered-order share", "overall", "since launch", night_since_count, all_since_count, safe_divide(night_since_count * 100, all_since_count, "KPI 3"), "%", "night delivered orders / all delivered orders since launch * 100"))

    # KPIs 4 and 5: period-specific GMV and service levels.
    on_time_counts = {}
    for period, group in [("night", launched_night), ("day", launched_day)]:
        ids = group.index
        gmv_sum = float(delivered_numbers["gmv"].loc[ids].sum())
        order_count = len(group)
        results.append(result_row(4, "Average order value", "period_type", period, gmv_sum, order_count, safe_divide(gmv_sum, order_count, f"KPI 4 {period}"), "INR/order", "delivered GMV / canonical delivered-order count"))
        promised = enriched_numbers["promised_minutes"].loc[ids]
        actual = enriched_numbers["delivered_minutes"].loc[ids]
        if promised.isna().any() or actual.isna().any():
            raise KPIError(f"KPI 5 {period} population has missing delivery-minute values.")
        on_time = int(actual.le(promised).sum())
        on_time_counts[period] = (on_time, order_count)
        results.append(result_row(5, "On-time delivery percentage", "period_type", period, on_time, order_count, safe_divide(on_time * 100, order_count, f"KPI 5 {period}"), "%", "delivered_minutes <= promised_minutes; on-time / all delivered orders * 100"))

    # KPI 6 and 7: variable order contribution plus every fixed enabled store-night.
    gross_margin = float(cost_sheet["gross_margin_on_goods"])
    packaging_cost = float(cost_sheet["packaging_cost_per_order"])
    night_store_cost = float(cost_sheet["night_store_cost_per_store_per_night_inr"])
    if not math.isclose(gross_margin, 0.22, abs_tol=1e-12) or not math.isclose(packaging_cost, 7.0, abs_tol=1e-12) or not math.isclose(night_store_cost, 2300.0, abs_tol=1e-12):
        raise KPIError("Cost-sheet inputs do not match the approved methodology values 22%, ₹7, and ₹2,300.")
    expected_rider_cost = enriched["order_hour_ist"].astype(int).map(rider_cost_map)
    observed_rider_cost = pd.to_numeric(enriched["rider_cost_per_order"], errors="coerce")
    rider_mapping_matches = expected_rider_cost.notna().all() and observed_rider_cost.notna().all() and expected_rider_cost.equals(observed_rider_cost)
    if not rider_mapping_matches:
        mismatch_mask = expected_rider_cost.ne(observed_rider_cost)
        sample_ids = ", ".join(enriched.loc[mismatch_mask, "order_id"].astype(str).head(8))
        raise KPIError(f"Enriched rider cost does not match the 24-hour source mapping for {int(mismatch_mask.sum()):,} rows. Sample IDs: {sample_ids}.")
    add_check(checks, "Rider cost values match source hour mapping", "every row matches source hour cost", f"{len(enriched):,}/{len(enriched):,}", rider_mapping_matches)
    enriched_since_flags = parse_bool_values(enriched["is_since_launch"], "enriched.is_since_launch")
    enriched_night_flags = parse_bool_values(enriched["is_night_order"], "enriched.is_night_order")
    enriched_since = enriched.loc[enriched_since_flags].copy()
    enriched_since_night = enriched_since.loc[enriched_night_flags.loc[enriched_since.index]].copy()
    enriched_since_day = enriched_since.loc[~enriched_night_flags.loc[enriched_since.index]].copy()
    night_non_enabled = enriched_since_night.loc[~enriched_since_night["store_id"].isin(store_ids)]
    non_enabled_store_ids = sorted(night_non_enabled["store_id"].dropna().astype(str).unique())
    # Keep non-enabled-store night orders in variable contribution; assign no fixed cost to them.
    add_check(checks, "Night orders at non-enabled stores", "all rows retained; no invented fixed cost", f"orders={len(night_non_enabled):,}; stores={non_enabled_store_ids or 'none'}", True,
              "All enabled-store fixed costs still come from the complete 912-row grid.")

    enriched_since["_net_revenue"] = gross_margin * (enriched_numbers["gmv"].loc[enriched_since.index] - enriched_numbers["discount"].loc[enriched_since.index]) + enriched_numbers["delivery_fee"].loc[enriched_since.index]
    enriched_since["_order_contribution_before_store"] = enriched_since["_net_revenue"] - enriched_numbers["rider_cost_per_order"].loc[enriched_since.index] - packaging_cost
    enriched_since_night = enriched_since.loc[enriched_since_flags.loc[enriched_since.index] & enriched_night_flags.loc[enriched_since.index]].copy()
    enriched_since_day = enriched_since.loc[enriched_since_flags.loc[enriched_since.index] & ~enriched_night_flags.loc[enriched_since.index]].copy()
    day_order_contribution = float(enriched_since_day["_order_contribution_before_store"].sum())
    night_order_contribution = float(enriched_since_night["_order_contribution_before_store"].sum())
    night_total_contribution = night_order_contribution - fixed_cost_total
    kpi6_rows = []
    for period, contribution, order_count, fixed in [
        ("night", night_total_contribution, len(enriched_since_night), fixed_cost_total),
        ("day", day_order_contribution, len(enriched_since_day), 0.0),
    ]:
        result = safe_divide(contribution, order_count, f"KPI 6 {period}")
        kpi6_rows.append({"period": period, "numerator": contribution, "denominator": order_count, "result": result, "fixed_cost": fixed})
        results.append(result_row(6, "Contribution margin per delivered order", "period_type", period, contribution, order_count, result, "INR/order", "[0.22*(GMV-discount)+delivery_fee-rider_cost-₹7] total minus applicable night store costs, divided by delivered order count"))

    store_cost_by_city = store_nights.groupby("city_normalized")["night_store_cost"].sum().to_dict()
    city_cm_rows = []
    for city in sorted(set(enriched_since_night["city_normalized"])):
        group = enriched_since_night.loc[enriched_since_night["city_normalized"].eq(city)]
        variable_contribution = float(group["_order_contribution_before_store"].sum())
        fixed_city_cost = float(store_cost_by_city.get(city, 0.0))
        total_contribution = variable_contribution - fixed_city_cost
        count = len(group)
        cm_per_order = safe_divide(total_contribution, count, f"KPI 7 {city}")
        city_cm_rows.append({"city": city, "variable_contribution": variable_contribution, "fixed_cost": fixed_city_cost, "total_contribution": total_contribution, "orders": count, "cm_per_order": cm_per_order})
    ranked_city_cm = sorted(city_cm_rows, key=lambda row: (math.inf if row["cm_per_order"] is None else row["cm_per_order"]))
    for rank, row in enumerate(ranked_city_cm, start=1):
        results.append(result_row(7, "City night contribution margin per order", "city", row["city"], row["total_contribution"], row["orders"], row["cm_per_order"], "INR/order", f"rank={rank}; city order contribution {row['variable_contribution']:.2f} minus all enabled store-night costs {row['fixed_cost']:.2f}, divided by city night delivered orders"))
    lowest_city = ranked_city_cm[0]
    results.append(result_row(7, "City with most negative night contribution margin", "most_negative_city", lowest_city["city"], lowest_city["total_contribution"], lowest_city["orders"], lowest_city["cm_per_order"], "INR/order", "city with lowest unrounded KPI 7 contribution margin per night order"))

    # KPI 8: repeat customers are counted over distinct canonical order IDs.
    customer_order_counts = launched_night.groupby("customer_id")["order_id"].nunique()
    eligible_customers = int(customer_order_counts.size)
    repeat_customers = int(customer_order_counts.ge(2).sum())
    results.append(result_row(8, "Night repeat rate", "overall", "since launch", repeat_customers, eligible_customers, safe_divide(repeat_customers * 100, eligible_customers, "KPI 8"), "%", "eligible customers with >=2 distinct delivered night order IDs / eligible customers * 100"))

    # KPI 9: refund GMV is grouped to the parent's period, never the refund timestamp.
    refund_rate_rows = []
    for period, group in [("night", launched_night), ("day", launched_day)]:
        refund_abs = float(group["_refund_abs"].sum())
        eligible_gmv = float(group["_gmv"].sum())
        value = safe_divide(refund_abs * 100, eligible_gmv, f"KPI 9 {period}")
        refund_rate_rows.append({"period": period, "refund_abs": refund_abs, "gmv": eligible_gmv, "rate": value})
        results.append(result_row(9, "Refund rate", "period_type", period, refund_abs, eligible_gmv, value, "%", "absolute associated refund GMV / eligible delivered-order GMV * 100; assigned by parent period"))

    # KPI 10 and 11: raw/source data-quality counts (not operational order KPIs).
    duplicate_count = int(raw_orders.duplicated(keep="first").sum())
    approved_duplicate_count = read_approved_duplicate_count()
    if duplicate_count != approved_duplicate_count or duplicate_count != 1133:
        raise KPIError(f"Exact duplicate count mismatch: raw={duplicate_count:,}, cleaning audit={approved_duplicate_count:,}, approved=1,133.")
    results.append(result_row(10, "Exact duplicate full rows removed", "overall", "raw orders", duplicate_count, None, duplicate_count, "rows", "count exact full-row duplicates removed; repeated IDs alone are not duplicates"))

    raw_timestamp_text = raw_orders["created_at"].astype("string").str.strip()
    utc_count = int(raw_timestamp_text.str.endswith("Z", na=False).sum())
    if utc_count != 102224:
        raise KPIError(f"Raw UTC timestamp count mismatch: observed {utc_count:,}; approved investigation count is 102,224.")
    legacy_utc_count = int((raw_timestamp_text.str.endswith("Z", na=False) & raw_orders["source_system"].astype("string").str.strip().str.lower().eq("legacy_pos")).sum())
    if legacy_utc_count != utc_count:
        raise KPIError(f"{utc_count - legacy_utc_count:,} Z-stamped rows are not labeled legacy_pos.")
    results.append(result_row(11, "Raw rows stamped in UTC", "overall", "raw orders", utc_count, None, utc_count, "rows", "count raw created_at values ending in Z; all must be legacy_pos"))

    # KPI 12: assigned users, including those with zero qualifying orders, are denominators.
    assignment_dates = pd.to_datetime(assignments["assigned_at"], errors="coerce")
    if assignment_dates.isna().any() or not assignment_dates.dt.normalize().eq(pd.Timestamp("2026-09-28")).all():
        raise KPIError("Experiment assignment dates are missing/invalid or do not match the audited inclusive launch date 2026-09-28.")
    add_check(checks, "Experiment assignment date evidence", "42,000 valid date-only assignments on 2026-09-28", f"rows={len(assignments):,}; invalid={int(assignment_dates.isna().sum()):,}; dates={sorted(assignments['assigned_at'].astype(str).unique())}", len(assignments) == 42000 and assignment_dates.notna().all())
    assignment_counts = assignments["experiment_group"].value_counts().to_dict()
    expected_groups = {"free_delivery": 21098, "control": 20902}
    if assignments["customer_id"].isna().any() or not assignments["customer_id"].is_unique or assignment_counts != expected_groups:
        raise KPIError(f"Experiment assignment integrity failed: counts={assignment_counts}; expected={expected_groups}; unique IDs required.")
    experiment_rows = []
    group_rates = {}
    for group_name in ["free_delivery", "control"]:
        assigned_users = int(assignment_counts[group_name])
        order_count = int(enriched_since_night.loc[enriched_since_night["experiment_group"].eq(group_name), "order_id"].nunique())
        rate = safe_divide(order_count, assigned_users, f"KPI 12 {group_name}")
        group_rates[group_name] = rate
        experiment_rows.append((group_name, order_count, assigned_users, rate))
        results.append(result_row(12, "Night delivered orders per assigned user", "experiment_group", group_name, order_count, assigned_users, rate, "orders/user", "canonical since-launch night delivered orders / all assigned customers in group"))
    lift = safe_divide((group_rates["free_delivery"] - group_rates["control"]) * 100, group_rates["control"], "KPI 12 lift")
    results.append(result_row(12, "Night orders per assigned user percent lift", "experiment_comparison", "free_delivery vs control", group_rates["free_delivery"], group_rates["control"], lift, "%", "(free_delivery rate / control rate - 1) * 100; all assigned users are group denominators"))

    # Critical definition checks and reconciliation checks.
    add_check(checks, "KPI 1 distinct delivered ID count", len(delivered), kpi1_count, kpi1_count == len(delivered))
    add_check(checks, "KPI 3 night plus day reconciles", all_since_count, night_since_count + day_since_count, night_since_count + day_since_count == all_since_count)
    add_check(checks, "KPI 4 AOV denominators reconcile", f"night={night_since_count}; day={day_since_count}", f"night={len(launched_night)}; day={len(launched_day)}", len(launched_night) == night_since_count and len(launched_day) == day_since_count)
    add_check(checks, "KPI 5 on-time numerators/denominators", "within-period delivered counts", {period: values for period, values in on_time_counts.items()}, True)
    add_check(checks, "KPI 8 distinct customer/order denominators", "distinct canonical order IDs", f"eligible customers={eligible_customers}; repeat customers={repeat_customers}", repeat_customers <= eligible_customers)
    add_check(checks, "KPI 9 refund rate uses absolute associated GMV", "refund GMV magnitude / eligible delivered GMV", {row["period"]: (row["refund_abs"], row["gmv"]) for row in refund_rate_rows}, all(row["refund_abs"] >= 0 and row["gmv"] > 0 for row in refund_rate_rows))
    add_check(checks, "KPI 10 approved duplicate count", 1133, duplicate_count, duplicate_count == 1133)
    add_check(checks, "KPI 11 approved raw UTC timestamp count", 102224, utc_count, utc_count == 102224)
    assignment_date_values = sorted(assignments["assigned_at"].astype(str).unique())
    add_check(checks, "KPI 12 denominator includes all assigned users", 42000, sum(assignment_counts.values()), sum(assignment_counts.values()) == 42000,
              f"assigned_at is date-only {assignment_date_values}; launch-day order/assignment sequence is not available")

    # Contribution breakdown values are placed in the audit for transparent tracing.
    contribution_breakdown = {
        "night": {
            "net_revenue": float((gross_margin * (enriched_since_night["gmv"] - enriched_since_night["discount"]) + enriched_since_night["delivery_fee"]).sum()),
            "rider_cost": float(enriched_since_night["rider_cost_per_order"].sum()),
            "packaging_cost": packaging_cost * len(enriched_since_night),
            "night_store_fixed_cost": fixed_cost_total,
            "order_contribution_before_store": night_order_contribution,
            "total_contribution": night_total_contribution,
            "orders": len(enriched_since_night),
        },
        "day": {
            "net_revenue": float((gross_margin * (enriched_since_day["gmv"] - enriched_since_day["discount"]) + enriched_since_day["delivery_fee"]).sum()),
            "rider_cost": float(enriched_since_day["rider_cost_per_order"].sum()),
            "packaging_cost": packaging_cost * len(enriched_since_day),
            "night_store_fixed_cost": 0.0,
            "order_contribution_before_store": day_order_contribution,
            "total_contribution": day_order_contribution,
            "orders": len(enriched_since_day),
        },
    }
    # City CM breakdown and full fixed store-night cost reconciliation.
    city_fixed_costs = store_nights.groupby("city_normalized")["night_store_cost"].sum().to_dict()
    grid_rows_expected = 912
    store_grid_ok = len(store_nights) == grid_rows_expected and store_nights[["store_id", "night_date"]].duplicated().sum() == 0
    if not store_grid_ok:
        raise KPIError(f"KPI 6/7 require the complete 912-row store-night grid; found {len(store_nights):,} rows.")
    if not math.isclose(fixed_cost_total, grid_rows_expected * night_store_cost, abs_tol=1e-7):
        raise KPIError(f"Night store fixed-cost total {fixed_cost_total:.2f} does not equal 912 × {night_store_cost:.2f}.")
    add_check(checks, "Full 912-row enabled-store-night cost used", "all rows, including zero-order nights", f"rows={len(store_nights)}; total fixed cost={fixed_cost_total:.2f}; zero-order nights={int(store_nights['night_delivered_order_count'].eq(0).sum())}", True)

    # Protect inputs after calculations and before writing any output.
    hashes_after = {name: file_hash(path) for name, path in protected_paths.items()}
    inputs_unchanged = hashes_before == hashes_after
    add_check(checks, "Raw and existing processed inputs unchanged", "SHA-256 hashes unchanged", inputs_unchanged, inputs_unchanged)

    failed = [check for check in checks if check["status"] != "PASS"]
    if failed:
        details = "; ".join(f"{item['validation']}: {item['actual']}" for item in failed)
        raise KPIError("Critical KPI validation failed; outputs not written. " + details)

    results_frame = pd.DataFrame(results, columns=[
        "kpi_id", "kpi_name", "dimension", "dimension_value", "numerator", "denominator", "result", "unit", "formula_or_definition",
    ])
    # Build an audit of facts, calculations, components, and disclosed limitations.
    city_lines = []
    for rank, row in enumerate(city_rows, start=1):
        city_lines.append(f"| {rank} | {row['city']} | {row['delivered_gmv']:,.2f} | {row['refund_gmv']:,.2f} | {row['net_gmv']:,.2f} | {row['orders']:,} |\n")
    cm_city_lines = []
    for rank, row in enumerate(ranked_city_cm, start=1):
        cm_city_lines.append(f"| {rank} | {row['city']} | {row['variable_contribution']:,.2f} | {row['fixed_cost']:,.2f} | {row['total_contribution']:,.2f} | {row['orders']:,} | {row['cm_per_order']:,.4f} |\n")
    kpi_summary_lines = []
    for kpi_id in sorted(results_frame["kpi_id"].unique()):
        kpi_rows = results_frame.loc[results_frame["kpi_id"].eq(kpi_id)]
        kpi_summary_lines.append(f"### KPI {kpi_id}: {kpi_rows.iloc[0]['kpi_name']}\n\n")
        for _, row in kpi_rows.iterrows():
            numerator_text = format_number(row["numerator"])
            denominator_text = format_number(row["denominator"])
            result_text = format_result(row["result"], row["unit"])
            unit_text = "" if row["unit"] in {"%", "INR", "INR/order"} else f" {row['unit']}"
            kpi_summary_lines.append(f"- {row['dimension']} = **{row['dimension_value']}**; numerator={numerator_text}; denominator={denominator_text}; result={result_text}{unit_text}.\n")
        kpi_summary_lines.append("\n")

    validation_count = len(checks)
    report = [
        "# KPI calculation audit\n\n",
        "This report contains calculated business facts from the approved methodology. Interpretations and data limitations are labeled separately.\n\n",
        "## Inputs used\n\n",
        "- `data/processed/analysis_delivered_orders.csv`\n- `data/processed/analysis_refund_transactions.csv`\n- `data/processed/analysis_refunds_by_order.csv`\n- `data/processed/analysis_delivered_orders_enriched.csv`\n- `data/processed/analysis_store_night_costs.csv`\n- `data/processed/experiment_assignment_cleaned.csv`\n- `data/processed/customers_cleaned.csv` and `data/processed/stores_cleaned.csv`\n- `data/raw/source_files/orders.csv`, `data/raw/source_files/cost_rider_by_hour.csv`, and `data/raw/source_files/cost_sheet.json`\n- `reports/cleaning_audit.md` for the approved exact duplicate count\n\n",
        "## Results\n\n",
        *kpi_summary_lines,
        "## City net GMV ranking\n\n",
        "| Rank | City | Delivered GMV | Associated refunds (negative) | Net GMV | Delivered orders |\n|---:|---|---:|---:|---:|---:|\n",
        *city_lines,
        "\n## Contribution margin components\n\n",
        "Net revenue is 0.22 × (GMV − discount) + delivery fee. Per-order contribution subtracts the file-mapped rider cost and ₹7 packaging. Day contribution has no night-store fixed charge. Night contribution subtracts all 912 enabled-store nights, including zero-order nights, once from aggregate night contribution.\n\n",
        "| Period | Net revenue | Rider cost | Packaging | Fixed night-store cost | Order contribution before store cost | Total contribution numerator | Delivered orders | CM/order |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|\n",
    ]
    for period in ["night", "day"]:
        component = contribution_breakdown[period]
        cm_result = next(row for row in kpi6_rows if row["period"] == period)
        report.append(f"| {period} | {component['net_revenue']:,.2f} | {component['rider_cost']:,.2f} | {component['packaging_cost']:,.2f} | {component['night_store_fixed_cost']:,.2f} | {component['order_contribution_before_store']:,.2f} | {component['total_contribution']:,.2f} | {component['orders']:,} | {cm_result['result']:,.4f} |\n")
    report.extend([
        "\n## City night contribution margin ranking\n\n",
        "| Rank (lowest first) | City | Order contribution before fixed cost | Enabled store-night costs | Total contribution | Night delivered orders | CM/night order |\n|---:|---|---:|---:|---:|---:|---:|\n",
        *cm_city_lines,
        f"\nThe lowest unrounded city CM/night order is **{lowest_city['city']}** ({lowest_city['cm_per_order']:,.4f} INR/order).\n\n",
        "## Refund reconciliation\n\n",
        f"Refund transactions: {len(refunds):,}; parents with refunds: {refund_summary.parent_order_id.nunique():,}; unmatched parents: 0. Transaction GMV sum and parent-summary GMV sum both equal {transaction_gmv.sum():,.2f} INR. Refunds were assigned to parent city, period, and launch eligibility; transaction timestamps were not used for parent classification. Missing parent summary rows were treated as zero refund only after confirming no associated transaction exists.\n\n",
        "## Experiment comparison\n\n",
        f"All assigned users are denominators, including zero-order users: free_delivery={assignment_counts['free_delivery']:,}; control={assignment_counts['control']:,}. Assignment date is date-only 2026-09-28 without time/timezone; order-before-assignment sequencing on launch day is unknowable.\n\n",
        "## Additional store validation\n\n",
        f"Since-launch night delivered orders at non-night-enabled stores: {len(night_non_enabled):,}; store IDs: {', '.join(non_enabled_store_ids) if non_enabled_store_ids else 'none'}. No such order rows were dropped. All 912 fixed enabled-store nights were included.\n\n",
        "## Facts and interpretations\n\n",
        "Calculated facts are the numeric values, counts, ranks, and reconciliation totals above and in `data/processed/kpi_results.csv`. The lowest-city result is a ranking of calculated city CM/order values. The assignment timing caveat limits causal interpretation of launch-day experiment orders; the KPI still follows the approved date-based denominator methodology.\n\n",
        "## Validation status\n\n",
        f"{validation_count:,} validations passed; 0 failed. Input SHA-256 hashes were unchanged before and after calculation.\n",
    ])

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    results_frame.to_csv(RESULT_PATH, index=False)
    (REPORT_DIR / "kpi_calculation_audit.md").write_text("".join(report), encoding="utf-8")
    pd.DataFrame(checks, columns=["validation", "expected", "actual", "status", "details"]).to_csv(VALIDATION_PATH, index=False)
    print(f"KPI validations: {sum(item['status'] == 'PASS' for item in checks):,} PASS; {sum(item['status'] == 'FAIL' for item in checks):,} FAIL")
    print(f"Wrote {RESULT_PATH}")
    print(f"Wrote {AUDIT_PATH}")
    print(f"Wrote {VALIDATION_PATH}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"KPI calculation stopped: {error}", file=sys.stderr)
        raise SystemExit(1)
