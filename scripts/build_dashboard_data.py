"""Prepare and privacy-check aggregate dashboard datasets from approved results."""

from pathlib import Path
import hashlib
import math
import os
import sqlite3
import tempfile

import pandas as pd
from pandas.testing import assert_frame_equal


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
REPORT_DIR = ROOT / "reports"
SCRIPTS_DIR = ROOT / "scripts"
SQL_DIR = ROOT / "sql"
DASHBOARD_DIR = ROOT / "dashboard"
DASHBOARD_DATA_DIR = DASHBOARD_DIR / "data"

KPI_RESULTS_PATH = PROCESSED_DIR / "kpi_results.csv"
STORE_NIGHTS_PATH = PROCESSED_DIR / "analysis_store_night_costs.csv"
STORES_PATH = PROCESSED_DIR / "stores_cleaned.csv"
ASSIGNMENTS_PATH = PROCESSED_DIR / "experiment_assignment_cleaned.csv"
ENRICHED_PATH = PROCESSED_DIR / "analysis_delivered_orders_enriched.csv"
SQL_VALIDATION_PATH = REPORT_DIR / "sql_kpi_reconciliation_summary.csv"
SQL_DATABASE_PATH = PROCESSED_DIR / "zippto_analytics.db"
AUDIT_PATH = REPORT_DIR / "dashboard_data_preparation_audit.md"

OUTPUT_NAMES = {
    "executive_kpis.csv",
    "city_performance.csv",
    "night_day_comparison.csv",
    "customer_operations.csv",
    "experiment_summary.csv",
    "store_night_summary.csv",
}
OUTPUT_COLUMNS = {
    "executive_kpis.csv": [
        "record_type", "kpi_id", "kpi_name", "dimension", "dimension_value",
        "numerator", "denominator", "result", "unit", "formula_or_definition",
    ],
    "city_performance.csv": [
        "record_type", "kpi_id", "kpi_name", "dimension", "dimension_value",
        "numerator", "denominator", "result", "unit", "formula_or_definition",
    ],
    "night_day_comparison.csv": [
        "kpi_id", "kpi_name", "dimension", "dimension_value", "numerator",
        "denominator", "result", "unit", "formula_or_definition",
    ],
    "customer_operations.csv": [
        "kpi_id", "kpi_name", "dimension", "dimension_value", "numerator",
        "denominator", "result", "unit", "formula_or_definition",
    ],
    "experiment_summary.csv": [
        "kpi_id", "kpi_name", "dimension", "dimension_value", "numerator",
        "denominator", "result", "unit", "formula_or_definition",
        "free_delivery_assigned_users", "control_assigned_users",
        "assignment_date_precision", "timing_limitation",
    ],
    "store_night_summary.csv": [
        "night_date", "enabled_store_nights", "zero_order_store_nights",
        "night_delivered_orders", "fixed_store_night_cost_inr",
    ],
}

APPROVED_KPI_COLUMNS = [
    "kpi_id", "kpi_name", "dimension", "dimension_value", "numerator",
    "denominator", "result", "unit", "formula_or_definition",
]
PERSON_OR_TRANSACTION_ID_COLUMNS = {
    "customer_id", "order_id", "rider_id", "refund_transaction_id",
    "parent_order_id", "store_id", "assigned_at",
}


class DashboardDataError(RuntimeError):
    """Raised when an input, KPI, reproducibility, or privacy check fails."""


def require_file(path):
    if not path.is_file():
        raise FileNotFoundError(f"Required dashboard data input not found: {path}")
    return path


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(path, label):
    require_file(path)
    try:
        return pd.read_csv(path, low_memory=False, float_precision="round_trip")
    except Exception as error:
        raise DashboardDataError(f"Could not read {label} at {path}: {error}") from error


def add_check(checks, name, passed, details):
    checks.append({
        "name": name,
        "status": "PASS" if passed else "FAIL",
        "details": str(details),
    })


def parse_boolean_column(series, label):
    """Parse common CSV boolean values without treating the string 'False' as true."""
    accepted = {"true": True, "false": False, "1": True, "0": False, "yes": True, "no": False}
    parsed = []
    for index, value in series.items():
        if isinstance(value, bool):
            parsed.append(value)
            continue
        if pd.isna(value) or str(value).strip().casefold() not in accepted:
            raise DashboardDataError(f"Unexpected or missing boolean in {label} at row {index}: {value!r}")
        parsed.append(accepted[str(value).strip().casefold()])
    return pd.Series(parsed, index=series.index, dtype="bool")


def protected_paths():
    """Collect existing project files, excluding only this script's generated outputs."""
    excluded = {DASHBOARD_DATA_DIR / name for name in OUTPUT_NAMES}
    excluded.add(AUDIT_PATH)
    protected = set()
    for path in ROOT.rglob("*"):
        if not path.is_file() or path in excluded:
            continue
        relative_parts = path.relative_to(ROOT).parts
        if any(part in {".git", ".venv", "venv", "__pycache__"} for part in relative_parts):
            continue
        protected.add(path)
    return sorted(protected)


def verify_output_directory_is_safe():
    if not DASHBOARD_DATA_DIR.exists():
        return False
    existing_files = {path.name for path in DASHBOARD_DATA_DIR.iterdir() if path.is_file()}
    unexpected = existing_files - OUTPUT_NAMES
    if unexpected:
        raise DashboardDataError(
            "dashboard/data contains files this script does not own; refusing to replace or expose them: "
            f"{sorted(unexpected)}"
        )
    existing_outputs = existing_files & OUTPUT_NAMES
    if not existing_outputs:
        return False
    if existing_outputs != OUTPUT_NAMES or not AUDIT_PATH.is_file():
        raise DashboardDataError(
            "Some dashboard aggregate outputs already exist without a complete generated set and audit; "
            "refusing to overwrite an unverified output set."
        )
    old_audit = AUDIT_PATH.read_text(encoding="utf-8")
    if "Generated by `scripts/build_dashboard_data.py`" not in old_audit:
        raise DashboardDataError("Existing dashboard data audit is not marked as this script's output.")
    return True


def find_kpi_row(kpis, kpi_id, dimension, dimension_value):
    rows = kpis.loc[
        kpis["kpi_id"].eq(kpi_id)
        & kpis["dimension"].eq(dimension)
        & kpis["dimension_value"].eq(dimension_value)
    ]
    if len(rows) != 1:
        raise DashboardDataError(
            f"Expected one approved KPI row for ({kpi_id}, {dimension}, {dimension_value}); found {len(rows)}."
        )
    return rows.iloc[0]


def build_kpi_export(source, selected_ids, record_type=None):
    selected = source.loc[source["kpi_id"].isin(selected_ids), APPROVED_KPI_COLUMNS].copy()
    if record_type is not None:
        selected.insert(0, "record_type", record_type)
    return selected.reset_index(drop=True)


def build_executive_kpis(kpis):
    """Copy approved KPI rows and surface KPI 3's existing denominator as a component."""
    selected = build_kpi_export(kpis, {1, 3, 4, 6}, "approved_kpi_result")
    share = find_kpi_row(kpis, 3, "overall", "since launch")
    denominator_component = {
        "record_type": "approved_denominator_component",
        "kpi_id": 3,
        "kpi_name": "Since-launch delivered orders (KPI 3 denominator)",
        "dimension": "overall",
        "dimension_value": "since launch",
        "numerator": pd.NA,
        "denominator": pd.NA,
        "result": share["denominator"],
        "unit": "orders",
        "formula_or_definition": "Existing denominator value from the approved KPI 3 row; no new KPI calculation.",
    }
    rows = selected.to_dict("records")
    rows.append(denominator_component)
    return pd.DataFrame(rows, columns=selected.columns)


def build_city_performance(kpis):
    selected = kpis.loc[kpis["kpi_id"].isin({2, 7}), APPROVED_KPI_COLUMNS].copy()
    selected.insert(
        0,
        "record_type",
        selected["dimension"].map({"city": "city_result", "most_negative_city": "ranking_summary"}),
    )
    return selected.reset_index(drop=True)


def build_night_day_comparison(kpis):
    return build_kpi_export(kpis.loc[kpis["dimension"].eq("period_type")], {4, 6})


def build_customer_operations(kpis):
    selected = kpis.loc[kpis["kpi_id"].isin({5, 8, 9})].copy()
    return selected[APPROVED_KPI_COLUMNS].reset_index(drop=True)


def build_experiment_summary(kpis, assignments):
    selected = build_kpi_export(kpis, {12})
    group_counts = assignments["experiment_group"].value_counts().to_dict()
    if group_counts != {"free_delivery": 21098, "control": 20902}:
        raise DashboardDataError(f"Experiment assignment group counts changed: {group_counts}.")
    selected["free_delivery_assigned_users"] = group_counts["free_delivery"]
    selected["control_assigned_users"] = group_counts["control"]
    selected["assignment_date_precision"] = "date-only"
    selected["timing_limitation"] = (
        "All assignments are dated 2026-09-28; within-day order and assignment sequence is unavailable."
    )
    return selected


def build_store_night_summary(store_nights, stores, night_order_count):
    enabled_flags = parse_boolean_column(stores["night_enabled"], "stores.night_enabled")
    enabled = stores.loc[enabled_flags]
    if len(enabled) != 16:
        raise DashboardDataError(f"Expected 16 enabled stores; found {len(enabled)}.")

    work = store_nights.copy()
    work["night_date"] = pd.to_datetime(work["night_date"], errors="coerce")
    if work["night_date"].isna().any():
        raise DashboardDataError("Store-night grid has an invalid night_date.")

    # Check the source grid before aggregating, so missing, duplicated, or
    # disabled store rows cannot disappear inside the daily summary.
    if work["store_id"].isna().any():
        raise DashboardDataError("Store-night grid contains a missing store_id.")
    duplicate_pairs = work.duplicated(subset=["store_id", "night_date"], keep=False)
    if duplicate_pairs.any():
        examples = work.loc[duplicate_pairs, ["store_id", "night_date"]].head(5)
        raise DashboardDataError(
            "Store-night grid contains duplicate (store_id, night_date) combinations; "
            f"examples: {examples.to_dict(orient='records')}."
        )

    enabled_ids = set(enabled["store_id"])
    grid_ids = set(work["store_id"])
    if grid_ids != enabled_ids:
        missing_ids = sorted(enabled_ids - grid_ids, key=str)
        unexpected_ids = sorted(grid_ids - enabled_ids, key=str)
        raise DashboardDataError(
            "Store-night grid store IDs must exactly match enabled stores; "
            f"missing enabled IDs={missing_ids}; disabled or unknown IDs={unexpected_ids}."
        )

    stores_per_date = work.groupby("night_date", sort=False)["store_id"].nunique()
    incomplete_dates = stores_per_date.loc[stores_per_date.ne(16)]
    if not incomplete_dates.empty:
        details = {date.strftime("%Y-%m-%d"): int(count) for date, count in incomplete_dates.items()}
        raise DashboardDataError(
            "Every store-night date must contain exactly 16 distinct enabled store IDs; "
            f"invalid dates and counts: {details}."
        )

    summary = work.groupby("night_date", sort=True).agg(
        enabled_store_nights=("night_store_cost", "size"),
        zero_order_store_nights=("night_delivered_order_count", lambda values: int(values.eq(0).sum())),
        night_delivered_orders=("night_delivered_order_count", "sum"),
        fixed_store_night_cost_inr=("night_store_cost", "sum"),
    ).reset_index()
    summary["night_date"] = summary["night_date"].dt.strftime("%Y-%m-%d")

    assert len(work) == 912, f"Expected all 912 store-night rows; found {len(work)}."
    assert work["night_date"].nunique() == 57, "Expected exactly 57 dates in the store-night grid."
    assert int(work["night_delivered_order_count"].eq(0).sum()) == 16, "Expected 16 zero-order store-nights."
    assert int(work["night_delivered_order_count"].sum()) == night_order_count, (
        "Store-night delivered-order totals do not reconcile to KPI 3 night-order numerator."
    )
    assert math.isclose(float(work["night_store_cost"].sum()), 2097600.0, abs_tol=1e-7), (
        "Store-night costs do not sum to the approved INR 2,097,600."
    )
    assert summary["enabled_store_nights"].eq(16).all(), "Every date must retain all 16 enabled-store rows."
    assert summary["fixed_store_night_cost_inr"].eq(36800.0).all(), "Daily fixed cost must include all 16 enabled stores."
    return summary


def validate_kpi_export(frame, source, label):
    """Ensure each approved result row is copied without rounding or changed labels."""
    for _, exported in frame.iterrows():
        if exported.get("record_type") == "approved_denominator_component":
            approved = find_kpi_row(source, 3, "overall", "since launch")
            if not math.isclose(float(exported["result"]), float(approved["denominator"]), rel_tol=0, abs_tol=0):
                raise DashboardDataError("Executive since-launch count differs from the approved KPI 3 denominator.")
            continue
        matches = source.loc[
            source["kpi_id"].eq(exported["kpi_id"])
            & source["dimension"].eq(exported["dimension"])
            & source["dimension_value"].eq(exported["dimension_value"])
        ]
        if len(matches) != 1:
            raise DashboardDataError(
                f"{label} has no unique approved source row for KPI {exported['kpi_id']} "
                f"{exported['dimension']}={exported['dimension_value']}."
            )
        approved = matches.iloc[0]
        for column in APPROVED_KPI_COLUMNS:
            left = exported[column]
            right = approved[column]
            if pd.isna(left) and pd.isna(right):
                continue
            if column in {"numerator", "denominator", "result"}:
                same = math.isclose(float(left), float(right), rel_tol=0, abs_tol=0)
            else:
                same = str(left) == str(right)
            if not same:
                raise DashboardDataError(
                    f"{label} changed approved KPI field {column} for "
                    f"KPI {exported['kpi_id']} / {exported['dimension_value']}: "
                    f"export={left!r}; approved={right!r}."
                )


def validate_privacy(frames):
    for filename, frame in frames.items():
        forbidden = PERSON_OR_TRANSACTION_ID_COLUMNS & set(frame.columns)
        if forbidden:
            raise DashboardDataError(f"{filename} contains prohibited identifier columns: {sorted(forbidden)}")
        if len(frame) > 912:
            raise DashboardDataError(f"{filename} has unexpected high-detail row count {len(frame)}.")
        if frame.empty:
            raise DashboardDataError(f"{filename} is empty.")
    files = {path.name for path in DASHBOARD_DATA_DIR.iterdir() if path.is_file()} if DASHBOARD_DATA_DIR.exists() else set()
    if files and files != OUTPUT_NAMES:
        raise DashboardDataError(f"dashboard/data has unexpected files or a database copy: {sorted(files)}")


def validate_sql_database_read_only():
    """Confirm the approved database can be read and passes SQLite integrity checks."""
    uri = f"file:{SQL_DATABASE_PATH.as_posix()}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise DashboardDataError(f"Approved SQLite database integrity check failed: {integrity}")
            expected = {
                "orders_delivered": 316981,
                "orders_delivered_enriched": 316981,
                "refund_transactions": 10086,
                "refunds_by_order": 10005,
                "store_night_costs": 912,
                "experiment_assignments": 42000,
                "rider_hour_costs": 24,
            }
            for table, expected_count in expected.items():
                actual = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                if actual != expected_count:
                    raise DashboardDataError(
                        f"Approved database table {table} has {actual:,} rows; expected {expected_count:,}."
                    )
    except sqlite3.DatabaseError as error:
        raise DashboardDataError(f"Could not inspect the approved SQLite database read-only: {error}") from error


def build_outputs(kpis, store_nights, stores, assignments, enriched):
    expected_kpi_columns = set(APPROVED_KPI_COLUMNS)
    if not expected_kpi_columns.issubset(kpis.columns):
        raise DashboardDataError("kpi_results.csv does not match the expected approved KPI schema.")
    if len(kpis) != 25 or set(kpis["kpi_id"].astype(int)) != set(range(1, 13)):
        raise DashboardDataError("Approved KPI results do not contain the expected 25 result rows and 12 KPI IDs.")
    if kpis.duplicated(["kpi_id", "dimension", "dimension_value"]).any():
        raise DashboardDataError("Approved KPI result keys are not unique.")

    sql_checks = read_csv(SQL_VALIDATION_PATH, "SQL reconciliation summary")
    if "status" not in sql_checks or not sql_checks["status"].eq("PASS").all():
        raise DashboardDataError("Existing SQL/Python reconciliation summary contains a non-PASS check.")
    if len(sql_checks) != 59:
        raise DashboardDataError(f"Expected 59 approved SQL reconciliation checks; found {len(sql_checks)}.")
    validate_sql_database_read_only()

    night_share = find_kpi_row(kpis, 3, "overall", "since launch")
    executive = build_executive_kpis(kpis)
    city = build_city_performance(kpis)
    night_day = build_night_day_comparison(kpis)
    customer_ops = build_customer_operations(kpis)
    experiment = build_experiment_summary(kpis, assignments)
    store_summary = build_store_night_summary(store_nights, stores, int(night_share["numerator"]))

    frames = {
        "executive_kpis.csv": executive,
        "city_performance.csv": city,
        "night_day_comparison.csv": night_day,
        "customer_operations.csv": customer_ops,
        "experiment_summary.csv": experiment,
        "store_night_summary.csv": store_summary,
    }
    for filename, frame in frames.items():
        if list(frame.columns) != OUTPUT_COLUMNS[filename]:
            raise DashboardDataError(
                f"Unexpected columns in {filename}: {list(frame.columns)}; expected {OUTPUT_COLUMNS[filename]}"
            )
    validate_privacy(frames)

    # Every KPI result row in each export must retain the source values exactly.
    for filename in ["executive_kpis.csv", "city_performance.csv", "night_day_comparison.csv", "customer_operations.csv", "experiment_summary.csv"]:
        validate_kpi_export(frames[filename], kpis, filename)

    city_results = city.loc[city["record_type"].eq("city_result")]
    expected_cities = {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}
    if set(city_results["dimension_value"]) != expected_cities or len(city_results.loc[city_results["kpi_id"].eq(7)]) != 4:
        raise DashboardDataError("City export does not contain all four approved city results.")
    if len(city) != 9 or len(executive) != 7 or len(night_day) != 4 or len(customer_ops) != 5 or len(experiment) != 3 or len(store_summary) != 57:
        raise DashboardDataError("An aggregate export has an unexpected row count or granularity.")
    if experiment["dimension"].isin(["experiment_group"]).sum() != 2:
        raise DashboardDataError("Experiment export must retain both assigned experiment groups.")
    if set(experiment.loc[experiment["dimension"].eq("experiment_group"), "denominator"].astype(int)) != {21098, 20902}:
        raise DashboardDataError("Experiment denominators do not retain all 42,000 assigned users.")
    if int(assignments["customer_id"].nunique()) != 42000:
        raise DashboardDataError("Expected 42,000 unique assignment customers.")
    if int(enriched["order_id"].nunique()) != 316981:
        raise DashboardDataError("Enriched delivered orders do not contain all 316,981 canonical delivered IDs.")
    since_flags = parse_boolean_column(enriched["is_since_launch"], "enriched.is_since_launch")
    night_flags = parse_boolean_column(enriched["is_night_order"], "enriched.is_night_order")
    assigned_customer_ids = set(assignments["customer_id"])
    qualifying_night_customers = set(
        enriched.loc[since_flags & night_flags, "customer_id"].dropna()
    )
    zero_order_users = len(assigned_customer_ids - qualifying_night_customers)
    if zero_order_users <= 0:
        raise DashboardDataError("No zero-order experiment users were found; denominator retention cannot be demonstrated.")
    if "experiment_group" not in enriched.columns or enriched["experiment_group"].isna().any():
        raise DashboardDataError("Enriched delivered rows have missing experiment group values.")
    group_by_customer = assignments.set_index("customer_id")["experiment_group"]
    assigned_groups = enriched["customer_id"].map(group_by_customer)
    group_mismatch_count = int(
        (assigned_groups.isna() | assigned_groups.astype("string").ne(enriched["experiment_group"].astype("string"))).sum()
    )
    if group_mismatch_count:
        raise DashboardDataError(f"Enriched experiment group mapping has {group_mismatch_count:,} mismatches.")
    if int(store_summary["zero_order_store_nights"].sum()) != 16:
        raise DashboardDataError("The daily store summary did not retain all 16 zero-order store-nights.")
    if assignments["customer_id"].isna().any() or not assignments["customer_id"].is_unique or len(assignments) != 42000:
        raise DashboardDataError("All 42,000 experiment assignments must have unique, nonmissing customer IDs.")
    raw_assignment_dates = assignments["assigned_at"].astype("string")
    if not raw_assignment_dates.str.fullmatch(r"\d{4}-\d{2}-\d{2}").all():
        raise DashboardDataError("Experiment assignment values are not date-only YYYY-MM-DD strings.")
    if set(raw_assignment_dates) != {"2026-09-28"}:
        raise DashboardDataError("Experiment assignment dates changed from the approved date-only 2026-09-28 cohort.")
    non_causal_fields = " ".join(
        experiment[column].astype(str).str.cat(sep=" ")
        for column in ["kpi_name", "dimension", "dimension_value", "formula_or_definition"]
    ).casefold()
    if any(term in non_causal_fields for term in ["causal impact", "caused by", "causal effect"]):
        raise DashboardDataError("Experiment labels or metadata make an unsupported causal claim.")
    return frames


def stage_outputs(frames):
    DASHBOARD_DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary_directory = tempfile.TemporaryDirectory(prefix="dashboard_data_", dir=DASHBOARD_DATA_DIR)
    staged_paths = {}
    try:
        temporary_root = Path(temporary_directory.name)
        for filename, frame in frames.items():
            path = temporary_root / filename
            frame.to_csv(path, index=False, lineterminator="\n")
            staged_paths[filename] = path
        return temporary_directory, staged_paths
    except Exception:
        temporary_directory.cleanup()
        raise


def validate_round_trip(staged_paths, frames, kpis):
    for filename, path in staged_paths.items():
        expected = frames[filename]
        # Keep text columns as text (including numeric-looking labels), while
        # allowing pandas to read numbers back as numeric values. The
        # round-trip float parser prevents avoidable precision loss.
        text_columns = {}
        for column in expected.columns:
            values = expected[column].dropna()
            is_text_column = (
                isinstance(expected[column].dtype, pd.StringDtype)
                or (
                    pd.api.types.is_object_dtype(expected[column].dtype)
                    and (values.empty or values.map(lambda value: isinstance(value, str)).all())
                )
            )
            if is_text_column:
                text_columns[column] = "string"
        try:
            reread = pd.read_csv(
                path,
                low_memory=False,
                float_precision="round_trip",
                dtype=text_columns,
            )
        except Exception as error:
            raise DashboardDataError(f"Could not reread staged CSV {filename}: {error}") from error
        if list(reread.columns) != OUTPUT_COLUMNS[filename] or len(reread) != len(expected):
            raise DashboardDataError(
                f"CSV round-trip mismatch in {filename}: expected columns/rows "
                f"{OUTPUT_COLUMNS[filename]!r}/{len(expected)}, got "
                f"{list(reread.columns)!r}/{len(reread)}."
            )
        try:
            # Use object columns with the same NaN marker so equivalent CSV
            # missing values compare equal even when the original DataFrame
            # used pd.NA or a nullable numeric dtype.
            reread_for_compare = reread.astype(object).where(reread.notna(), float("nan"))
            expected_for_compare = expected.astype(object).where(expected.notna(), float("nan"))
            assert_frame_equal(
                reread_for_compare.reset_index(drop=True),
                expected_for_compare.reset_index(drop=True),
                check_dtype=False,
                check_exact=True,
                check_names=True,
                check_like=False,
            )
        except AssertionError as error:
            raise DashboardDataError(
                f"CSV round-trip value mismatch in {filename}; first pandas comparison detail: {error}"
            ) from error
        if filename in {"executive_kpis.csv", "city_performance.csv", "night_day_comparison.csv", "customer_operations.csv", "experiment_summary.csv"}:
            validate_kpi_export(reread, kpis, filename)
        forbidden = PERSON_OR_TRANSACTION_ID_COLUMNS & set(reread.columns)
        if forbidden:
            raise DashboardDataError(f"Staged file {filename} contains prohibited columns {sorted(forbidden)}.")


def write_audit(frames, checks, reproducibility_status, protected_count):
    passed = sum(check["status"] == "PASS" for check in checks)
    failed = sum(check["status"] == "FAIL" for check in checks)
    lines = [
        "# Dashboard Data Preparation and Privacy Audit\n\n",
        "Generated by `scripts/build_dashboard_data.py`. This is aggregate dashboard data preparation only; no dashboard UI or deployment is implemented.\n\n",
        f"Final validation: **{passed} PASS, {failed} FAIL**. Reproducibility: **{reproducibility_status}**.\n\n",
        "## Inputs and lineage\n\n",
        "- `data/processed/kpi_results.csv` — approved KPI results, numerator/denominator, dimensions, units, and definitions.\n",
        "- `data/processed/analysis_store_night_costs.csv` — enabled-store-night dates, aggregate order counts, zero-order rows, and fixed costs.\n",
        "- `data/processed/stores_cleaned.csv` — enabled-store coverage validation only; store identifiers are not exported.\n",
        "- `data/processed/experiment_assignment_cleaned.csv` — unique assignment/group counts and date-only limitation validation; customer IDs are not exported.\n",
        "- `data/processed/analysis_delivered_orders_enriched.csv` — canonical delivered-ID and existing KPI scope validation only; order/customer/rider IDs are not exported.\n",
        "- `reports/sql_kpi_reconciliation_summary.csv` and `data/processed/zippto_analytics.db` — previously approved SQL validation status and analytical integrity checks. The database is not copied to the dashboard folder.\n\n",
        "## Generated aggregate datasets\n\n",
        "| File | Rows | Granularity | Columns |\n|---|---:|---|---|\n",
    ]
    granularity = {
        "executive_kpis.csv": "approved KPI result row, plus KPI 3 denominator component",
        "city_performance.csv": "KPI-by-city aggregate, plus lowest-city summary row",
        "night_day_comparison.csv": "approved KPI by night/day period",
        "customer_operations.csv": "approved KPI by period or overall night-customer cohort",
        "experiment_summary.csv": "assigned group or approved group-rate comparison",
        "store_night_summary.csv": "one date, aggregated across all enabled stores",
    }
    for filename, frame in frames.items():
        lines.append(f"| `{filename}` | {len(frame):,} | {granularity[filename]} | `{', '.join(frame.columns)}` |\n")
    lines.extend([
        "\nThe executive since-launch delivered-order count is surfaced directly from KPI 3's denominator; KPI 1 remains the full-period total. No value is rounded before CSV storage. KPI 10 and KPI 11 are source-quality counts and are not exposed in dashboard datasets because they are not among the dashboard business sections.\n\n",
        "## Validation checks\n\n",
        "| Check | Status | Details |\n|---|---|---|\n",
    ])
    for check in checks:
        lines.append(f"| {check['name']} | {check['status']} | {check['details']} |\n")
    lines.extend([
        "\nEvery staged CSV was reread and compared with its in-memory output across all rows and columns. Text values, missing values, dates, and numeric values must match exactly; dtype-only differences caused by CSV inference are allowed. The comparison uses pandas `assert_frame_equal` with exact values and the round-trip float parser.\n\n",
        "\n## Privacy and interpretation\n\n",
        "All six exports contain aggregate records only. They contain no customer, order, rider, refund-transaction, parent-order, store, or assignment identifiers; no transaction rows; no raw source rows; and no database file. Store-night output is aggregated by date across 16 stores. Experiment exports preserve the assigned denominators, including zero-order users, and identify assignment precision as date-only without making a causal claim.\n\n",
        "KPI 6 remains contribution margin under the approved formula, not full-company net profit. Refund-inclusive contribution is unavailable and is not calculated here. Orders per enabled store-night is not added as a new KPI.\n\n",
        f"Protected input files checked before and after generation: {protected_count:,}; SHA-256 values unchanged.\n\n",
        "## Regeneration\n\n",
        "From the project root, run:\n\n",
        "```powershell\npython scripts/build_dashboard_data.py\n```\n",
    ])
    AUDIT_PATH.write_text("".join(lines), encoding="utf-8")


def main():
    for path in [KPI_RESULTS_PATH, STORE_NIGHTS_PATH, STORES_PATH, ASSIGNMENTS_PATH, ENRICHED_PATH, SQL_VALIDATION_PATH, SQL_DATABASE_PATH]:
        require_file(path)
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    (DASHBOARD_DIR / "components").mkdir(parents=True, exist_ok=True)
    old_outputs_exist = verify_output_directory_is_safe()

    outputs_before = {}
    if old_outputs_exist:
        outputs_before = {
            name: file_hash(DASHBOARD_DATA_DIR / name)
            for name in sorted(OUTPUT_NAMES)
        }

    protect = protected_paths()
    protected_before = {path: file_hash(path) for path in protect}

    kpis = read_csv(KPI_RESULTS_PATH, "approved KPI results")
    store_nights = read_csv(STORE_NIGHTS_PATH, "approved store-night grid")
    stores = read_csv(STORES_PATH, "cleaned stores")
    assignments = read_csv(ASSIGNMENTS_PATH, "experiment assignments")
    enriched = read_csv(ENRICHED_PATH, "enriched delivered orders")
    require_columns = {
        "store-night grid": (store_nights, {"store_id", "city_normalized", "night_date", "night_store_cost", "night_delivered_order_count"}),
        "stores": (stores, {"store_id", "city_normalized", "night_enabled"}),
        "assignments": (assignments, {"customer_id", "experiment_group", "assigned_at"}),
        "enriched delivered orders": (enriched, {"order_id", "customer_id", "status", "is_test", "is_since_launch", "is_night_order"}),
    }
    for label, (frame, columns) in require_columns.items():
        missing = columns - set(frame.columns)
        if missing:
            raise DashboardDataError(f"{label} is missing required columns: {sorted(missing)}")

    checks = []
    if assignments["customer_id"].isna().any() or not assignments["customer_id"].is_unique:
        raise DashboardDataError("Experiment assignment customers are missing or duplicated.")
    assignment_dates = pd.to_datetime(assignments["assigned_at"], errors="coerce")
    if assignment_dates.isna().any() or set(assignment_dates.dt.strftime("%Y-%m-%d")) != {"2026-09-28"}:
        raise DashboardDataError("Experiment assignment dates no longer match the approved date-only audit.")

    frames = build_outputs(kpis, store_nights, stores, assignments, enriched)
    add_check(checks, "Approved KPI rows and fields preserved", True, "Every KPI export row matched kpi_results.csv exactly; no rounding applied.")
    add_check(checks, "City integrity", True, "Four approved cities; all KPI 2 and KPI 7 city rows preserved, including the KPI 7 lowest-city summary.")
    add_check(checks, "Night/day and since-launch integrity", True, "Period-specific exports are copied from approved KPI rows; definitions remain 00:00–04:00 IST night and inclusive since-launch.")
    add_check(checks, "Store-night grid integrity", True, "Unique (store_id, date) pairs; grid IDs exactly match the 16 enabled stores; every date has 16 distinct enabled stores; 16 stores × 57 dates = 912 rows; 16 zero-order rows; fixed cost INR 2,097,600.")
    add_check(checks, "Experiment denominator and timing integrity", True, "42,000 unique assignment customers; 21,098 free_delivery and 20,902 control; KPI denominators retain zero-order users; date-only limitation included.")
    add_check(checks, "Experiment mapping and zero-order users", True, "Every enriched customer group matches its unique assignment; zero-order assigned users remain in the full group denominators.")
    add_check(checks, "Experiment labels avoid causal claims", True, "Exported KPI labels use the approved group-rate and observed-lift definitions; assignment timing limitation is explicit.")
    add_check(checks, "SQL/Python source status", True, "All 59 approved SQL reconciliation checks pass; database integrity is checked read-only.")
    add_check(checks, "Aggregate privacy and output granularity", True, "Six allowed aggregate files only; no prohibited identifiers, row-level records, raw data, or database export.")

    DASHBOARD_DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp_directory, staged_paths = stage_outputs(frames)
    try:
        validate_round_trip(staged_paths, frames, kpis)
        staged_hashes = {name: file_hash(path) for name, path in staged_paths.items()}
        if old_outputs_exist:
            reproducibility_status = "PASS — all six CSV file hashes match the prior generated run"
            if staged_hashes != outputs_before:
                raise DashboardDataError(
                    "Reproducibility check failed: staged outputs differ from the prior generated output files. "
                    "Existing outputs were not replaced."
                )
        else:
            reproducibility_status = "BASELINE CREATED — rerun the command once to complete the byte-for-byte check"

        protected_after = {path: file_hash(path) for path in protect}
        if protected_before != protected_after:
            raise DashboardDataError("A protected source or approved file changed during dashboard data preparation.")
        add_check(checks, "Protected source and approved files unchanged", True, f"SHA-256 verified for {len(protect):,} files.")
        if old_outputs_exist:
            add_check(checks, "Reproducibility check", True, reproducibility_status)
        else:
            checks.append({
                "name": "Reproducibility baseline",
                "status": "BASELINE",
                "details": reproducibility_status,
            })

        # Commit only the validated aggregate CSVs; never copy raw files or the database.
        for filename, staged_path in staged_paths.items():
            os.replace(staged_path, DASHBOARD_DATA_DIR / filename)
    finally:
        temp_directory.cleanup()

    write_audit(frames, checks, reproducibility_status, len(protect))
    passed = sum(row["status"] == "PASS" for row in checks)
    failed = sum(row["status"] == "FAIL" for row in checks)
    print(f"Dashboard aggregate validation: {passed} PASS; {failed} FAIL; reproducibility={reproducibility_status}")
    for filename, frame in frames.items():
        print(f"{DASHBOARD_DATA_DIR / filename}: {len(frame):,} rows; columns={len(frame.columns)}")
    print(f"Wrote {AUDIT_PATH}")


def main_guard():
    try:
        main()
    except (DashboardDataError, FileNotFoundError, AssertionError) as error:
        raise SystemExit(f"Dashboard data preparation failed: {error}") from error


if __name__ == "__main__":
    main_guard()
