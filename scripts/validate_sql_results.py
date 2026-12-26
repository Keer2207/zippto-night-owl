"""Run the SQL KPI queries and reconcile them with approved Python results."""

from pathlib import Path
import hashlib
import math
import sqlite3
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "source_files"
PROCESSED_DIR = ROOT / "data" / "processed"
REPORT_DIR = ROOT / "reports"
SQL_DIR = ROOT / "sql"
DATABASE_PATH = PROCESSED_DIR / "zippto_analytics.db"
PYTHON_RESULTS_PATH = PROCESSED_DIR / "kpi_results.csv"
RECONCILIATION_REPORT = REPORT_DIR / "sql_kpi_reconciliation.md"
SUMMARY_PATH = REPORT_DIR / "sql_kpi_reconciliation_summary.csv"
NEW_REPORT_PATHS = {RECONCILIATION_REPORT, SUMMARY_PATH}

# SQLite and Pandas may sum floating-point values in a slightly different order.
NUMERIC_REL_TOLERANCE = 1e-9
NUMERIC_ABS_TOLERANCE = 0.01
EXPECTED_QUERY_OUTPUTS = {
    "01_total_delivered_orders.sql": (1, 1),
    "02_city_wise_net_gmv.sql": (2, 4),
    "03_night_order_share.sql": (3, 1),
    "04_night_vs_day_aov.sql": (4, 2),
    "05_on_time_delivery_rate.sql": (5, 2),
    "06_night_vs_day_contribution_margin.sql": (6, 2),
    "07_city_wise_night_contribution_margin.sql": (7, 5),
    "08_night_customer_repeat_rate.sql": (8, 1),
    "09_night_vs_day_refund_rate.sql": (9, 2),
    "10_exact_duplicate_rows_removed.sql": (10, 1),
    "11_utc_timestamp_rows.sql": (11, 1),
    "12_experiment_free_delivery_impact.sql": (12, 3),
}


class SQLValidationError(RuntimeError):
    """A clear error for query, data, or SQL/Python reconciliation failures."""


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def all_protected_files():
    """List source and approved project files that this validator must not change."""
    paths = []
    for folder in [RAW_DIR, PROCESSED_DIR, REPORT_DIR]:
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if not path.is_file() or path in NEW_REPORT_PATHS or path == DATABASE_PATH:
                continue
            paths.append(path)
    return sorted(paths)


def add_check(checks, name, expected, actual, passed, details=""):
    checks.append({
        "validation_type": "structural",
        "kpi_id": "",
        "kpi_name": name,
        "sql_result": str(actual),
        "python_result": str(expected),
        "difference": "",
        "status": "PASS" if passed else "FAIL",
        "details": details,
    })


def require_file(path):
    if not path.is_file():
        raise FileNotFoundError(f"Required SQL validation input not found: {path}")
    return path


def read_sql_results(connection, query_paths):
    rows = []
    file_checks = []
    failures = []
    for path in query_paths:
        if path.name not in EXPECTED_QUERY_OUTPUTS:
            raise SQLValidationError(f"Unexpected SQL file has no approved KPI mapping: {path.name}")
        expected_kpi_id, expected_row_count = EXPECTED_QUERY_OUTPUTS[path.name]
        query = path.read_text(encoding="utf-8")
        try:
            cursor = connection.execute(query)
            columns = [item[0] for item in cursor.description]
            query_rows = []
            for values in cursor.fetchall():
                row = dict(zip(columns, values))
                if "kpi_id" not in row or "dimension_value" not in row:
                    raise SQLValidationError(f"Query {path.name} did not return KPI identity columns.")
                row["query_file"] = path.name
                query_rows.append(row)
        except sqlite3.DatabaseError as error:
            raise SQLValidationError(f"SQL query failed ({path.name}): {error}") from error
        actual_row_count = len(query_rows)
        actual_kpi_ids = sorted({str(row["kpi_id"]) for row in query_rows if row["kpi_id"] is not None})
        nonnumeric_kpi_ids = [row["kpi_id"] for row in query_rows if row["kpi_id"] is None]
        ids_match = actual_kpi_ids == [str(expected_kpi_id)] and not nonnumeric_kpi_ids
        row_count_matches = actual_row_count == expected_row_count
        file_passed = actual_row_count > 0 and ids_match and row_count_matches
        details = (
            f"expected KPI ID={expected_kpi_id}; actual KPI IDs={actual_kpi_ids}; "
            f"expected rows={expected_row_count}; actual rows={actual_row_count}"
        )
        file_checks.append({
            "validation_type": "sql_file_validation",
            "kpi_id": expected_kpi_id,
            "kpi_name": path.name,
            "sql_result": f"KPI IDs={actual_kpi_ids}; rows={actual_row_count}",
            "python_result": f"KPI ID={expected_kpi_id}; rows={expected_row_count}",
            "difference": str(actual_row_count - expected_row_count),
            "status": "PASS" if file_passed else "FAIL",
            "details": details,
        })
        if not file_passed:
            failures.append(
                f"{path.name}: expected KPI ID={expected_kpi_id}, actual KPI IDs={actual_kpi_ids}; "
                f"expected rows={expected_row_count}, actual rows={actual_row_count}"
            )
        rows.extend(query_rows)
    if failures:
        raise SQLValidationError("Individual SQL file validation failed: " + " | ".join(failures))
    return pd.DataFrame(rows), file_checks


def value_matches(sql_value, python_value, label):
    sql_missing = sql_value is None or pd.isna(sql_value)
    python_missing = python_value is None or pd.isna(python_value)
    if sql_missing or python_missing:
        return sql_missing and python_missing, "" if sql_missing and python_missing else f"{label}: SQL={sql_value}; Python={python_value}"
    try:
        left = float(sql_value)
        right = float(python_value)
    except (TypeError, ValueError):
        return str(sql_value) == str(python_value), "" if str(sql_value) == str(python_value) else f"{label}: SQL={sql_value}; Python={python_value}"
    matches = math.isclose(left, right, rel_tol=NUMERIC_REL_TOLERANCE, abs_tol=NUMERIC_ABS_TOLERANCE)
    difference = left - right
    return matches, f"{label}: SQL={left:.12g}; Python={right:.12g}; difference={difference:.12g}"


def compare_kpi_rows(sql_frame, python_frame):
    key_columns = ["kpi_id", "dimension", "dimension_value"]
    for frame, label in [(sql_frame, "SQL"), (python_frame, "Python")]:
        missing = set(key_columns + ["kpi_name", "numerator", "denominator", "result", "unit"]) - set(frame.columns)
        if missing:
            raise SQLValidationError(f"{label} KPI results are missing columns: {sorted(missing)}")
    sql_rows = {}
    for row in sql_frame.to_dict("records"):
        key = (int(row["kpi_id"]), str(row["dimension"]), str(row["dimension_value"]))
        if key in sql_rows:
            raise SQLValidationError(f"SQL queries returned duplicate KPI result key: {key}")
        sql_rows[key] = row
    python_rows = {}
    for row in python_frame.to_dict("records"):
        key = (int(row["kpi_id"]), str(row["dimension"]), str(row["dimension_value"]))
        if key in python_rows:
            raise SQLValidationError(f"Approved Python results have duplicate KPI key: {key}")
        python_rows[key] = row
    if set(sql_rows) != set(python_rows):
        raise SQLValidationError(
            f"SQL/Python KPI result keys differ. SQL-only={sorted(set(sql_rows)-set(python_rows))}; "
            f"Python-only={sorted(set(python_rows)-set(sql_rows))}."
        )

    checks = []
    for key in sorted(python_rows):
        sql_row = sql_rows[key]
        python_row = python_rows[key]
        differences = []
        if str(sql_row["kpi_name"]) != str(python_row["kpi_name"]):
            differences.append(f"name: SQL={sql_row['kpi_name']}; Python={python_row['kpi_name']}")
        if str(sql_row["unit"]) != str(python_row["unit"]):
            differences.append(f"unit: SQL={sql_row['unit']}; Python={python_row['unit']}")
        for column in ["numerator", "denominator", "result"]:
            matches, detail = value_matches(sql_row[column], python_row[column], column)
            if not matches:
                differences.append(detail)
        checks.append({
            "validation_type": "kpi_reconciliation",
            "kpi_id": key[0],
            "kpi_name": python_row["kpi_name"],
            "sql_result": sql_row["result"],
            "python_result": python_row["result"],
            "difference": (float(sql_row["result"]) - float(python_row["result"])) if pd.notna(sql_row["result"]) and pd.notna(python_row["result"]) else "",
            "status": "PASS" if not differences else "FAIL",
            "details": "; ".join(differences) if differences else f"SQL file: {sql_row['query_file']}; keys, numerator, denominator, result, name, and unit match within tolerance.",
        })
    return checks


def validate_database(connection, python_results):
    checks = []
    integrity_result = connection.execute("PRAGMA integrity_check").fetchone()[0]
    add_check(checks, "SQLite database integrity check", "ok", integrity_result, integrity_result == "ok")
    if integrity_result != "ok":
        raise SQLValidationError(f"SQLite integrity_check failed: {integrity_result}")
    expected_tables = {
        "orders_delivered", "orders_delivered_enriched", "refund_transactions", "refunds_by_order",
        "store_night_costs", "experiment_assignments", "stores", "raw_orders_audit",
        "rider_hour_costs", "cost_parameters", "approved_audit_metrics", "build_metadata",
    }
    existing_tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    add_check(checks, "Required analytical tables exist", sorted(expected_tables), sorted(existing_tables), expected_tables.issubset(existing_tables))
    if not expected_tables.issubset(existing_tables):
        raise SQLValidationError(f"SQL database is missing tables: {sorted(expected_tables - existing_tables)}")

    counts = {
        table: int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        for table in sorted(expected_tables)
    }
    expected_counts = {
        "orders_delivered": 316981,
        "orders_delivered_enriched": 316981,
        "refund_transactions": 10086,
        "refunds_by_order": 10005,
        "store_night_costs": 912,
        "experiment_assignments": 42000,
        "rider_hour_costs": 24,
    }
    for table, expected in expected_counts.items():
        add_check(checks, f"Table row count: {table}", expected, counts[table], counts[table] == expected)

    delivered_order_mismatch = int(connection.execute("""
        SELECT
          (SELECT COUNT(*) FROM orders_delivered AS d
           LEFT JOIN orders_delivered_enriched AS e ON e.order_id = d.order_id
           WHERE e.order_id IS NULL)
          +
          (SELECT COUNT(*) FROM orders_delivered_enriched AS e
           LEFT JOIN orders_delivered AS d ON d.order_id = e.order_id
           WHERE d.order_id IS NULL)
    """).fetchone()[0])
    if delivered_order_mismatch:
        raise SQLValidationError(f"Canonical/enriched order ID mismatch count: {delivered_order_mismatch}.")
    add_check(checks, "No canonical delivered order lost in enriched dataset", 0, delivered_order_mismatch, delivered_order_mismatch == 0)

    assignment_groups = dict(connection.execute("SELECT experiment_group, COUNT(*) FROM experiment_assignments GROUP BY experiment_group"))
    expected_groups = {"free_delivery": 21098, "control": 20902}
    add_check(checks, "All experiment assignment groups and users retained", expected_groups, assignment_groups, assignment_groups == expected_groups)
    assignment_customer_issues = int(connection.execute("""
        SELECT COUNT(*) FROM (
          SELECT customer_id FROM experiment_assignments GROUP BY customer_id HAVING COUNT(*) != 1
        )
    """).fetchone()[0])
    add_check(checks, "Experiment customer assignments are unique", 0, assignment_customer_issues, assignment_customer_issues == 0)

    zero_order_users = int(connection.execute("""
        SELECT COUNT(*)
        FROM experiment_assignments AS a
        WHERE NOT EXISTS (
          SELECT 1 FROM orders_delivered_enriched AS o
          WHERE o.customer_id = a.customer_id AND o.status = 'DELIVERED' AND o.is_test = 0
            AND o.is_since_launch = 1 AND o.is_night_order = 1
        )
    """).fetchone()[0])
    sql_denominators = dict(connection.execute("""
        SELECT experiment_group, COUNT(DISTINCT customer_id)
        FROM experiment_assignments GROUP BY experiment_group
    """))
    zero_users_kept = sql_denominators == expected_groups and zero_order_users > 0
    add_check(checks, "Zero-order experiment users remain in SQL denominators", f"all 42,000 assignments; zero-order users={zero_order_users:,}", f"denominators={sql_denominators}; zero-order users={zero_order_users:,}", zero_users_kept)

    store_stats = connection.execute("""
        SELECT COUNT(*), COUNT(DISTINCT store_id), COUNT(DISTINCT night_date),
               SUM(CASE WHEN night_delivered_order_count = 0 THEN 1 ELSE 0 END),
               SUM(night_store_cost)
        FROM store_night_costs
    """).fetchone()
    store_grid_ok = store_stats == (912, 16, 57, 16, 2097600.0)
    add_check(checks, "All enabled store-night rows and zero-order nights retained", "912 rows; 16 stores; 57 dates; 16 zero-order rows; INR 2,097,600", store_stats, store_grid_ok)
    enabled_by_city = dict(connection.execute("SELECT city_normalized, COUNT(DISTINCT store_id) FROM stores WHERE night_enabled = 1 GROUP BY city_normalized"))
    four_per_city = enabled_by_city == {"Bengaluru": 4, "Gurugram": 4, "Hyderabad": 4, "Mumbai": 4}
    add_check(checks, "Four enabled stores per city", "4 in each of 4 cities", enabled_by_city, four_per_city)
    if not store_grid_ok or not four_per_city:
        raise SQLValidationError(f"Enabled store-night grid failed validation: grid={store_stats}; enabled_by_city={enabled_by_city}.")

    refunds = connection.execute("""
        SELECT COUNT(*), COUNT(DISTINCT parent_order_id), SUM(gmv),
               SUM(CASE WHEN gmv < 0 THEN 1 ELSE 0 END)
        FROM refund_transactions
    """).fetchone()
    multi_refund_parents = int(connection.execute("SELECT COUNT(*) FROM refunds_by_order WHERE refund_transaction_count > 1").fetchone()[0])
    summary_transaction_total = int(connection.execute("SELECT SUM(refund_transaction_count) FROM refunds_by_order").fetchone()[0])
    unmatched_parents = int(connection.execute("""
        SELECT COUNT(DISTINCT r.parent_order_id)
        FROM refund_transactions AS r
        LEFT JOIN orders_delivered AS d ON d.order_id = r.parent_order_id
        WHERE d.order_id IS NULL
    """).fetchone()[0])
    refund_integrity_ok = (
        refunds[0] == 10086
        and refunds[1] == 10005
        and math.isclose(refunds[2], -3399985.0, rel_tol=NUMERIC_REL_TOLERANCE, abs_tol=NUMERIC_ABS_TOLERANCE)
        and refunds[3] == 10086
        and summary_transaction_total == 10086
        and multi_refund_parents > 0
        and unmatched_parents == 0
    )
    add_check(checks, "Refund transactions retained, parent-linked, and not collapsed", "10,086 transactions; 10,005 parents; multiple transactions retained; 0 unmatched", f"rows/parents/GMV/negative={refunds}; summary transaction total={summary_transaction_total}; multi-refund parents={multi_refund_parents}; unmatched={unmatched_parents}", refund_integrity_ok)
    if not refund_integrity_ok:
        raise SQLValidationError(f"Refund integrity failed: stats={refunds}; summary_count={summary_transaction_total}; multi_parents={multi_refund_parents}; unmatched={unmatched_parents}.")

    assignment_map_mismatches = int(connection.execute("""
        SELECT COUNT(*)
        FROM orders_delivered_enriched AS o
        LEFT JOIN experiment_assignments AS a ON a.customer_id = o.customer_id
        WHERE a.customer_id IS NULL OR a.experiment_group != o.experiment_group
    """).fetchone()[0])
    add_check(checks, "Every delivered order joins to the correct experiment assignment", 0, assignment_map_mismatches, assignment_map_mismatches == 0)

    rider_map_mismatches = int(connection.execute("""
        SELECT COUNT(*)
        FROM orders_delivered_enriched AS o
        LEFT JOIN rider_hour_costs AS r ON r.hour = o.order_hour_ist
        WHERE r.hour IS NULL OR ABS(r.rider_cost_per_order - o.rider_cost_per_order) > 0.0000001
    """).fetchone()[0])
    rider_hours = int(connection.execute("SELECT COUNT(DISTINCT hour) FROM rider_hour_costs WHERE hour BETWEEN 0 AND 23").fetchone()[0])
    rider_ok = rider_hours == 24 and rider_map_mismatches == 0
    add_check(checks, "All 24 rider-hour costs match every enriched order", f"24 hours; 0 cost mismatches", f"hours={rider_hours}; mismatches={rider_map_mismatches}", rider_ok)

    night_non_enabled = int(connection.execute("""
        SELECT COUNT(*)
        FROM orders_delivered_enriched AS o
        LEFT JOIN stores AS s ON s.store_id = o.store_id
        WHERE o.is_since_launch = 1 AND o.is_night_order = 1
          AND (s.store_id IS NULL OR s.night_enabled = 0)
    """).fetchone()[0])
    sql_night_orders = int(connection.execute("""
        SELECT COUNT(*) FROM orders_delivered_enriched
        WHERE status = 'DELIVERED' AND is_test = 0 AND is_since_launch = 1 AND is_night_order = 1
    """).fetchone()[0])
    python_night = int(python_results.loc[python_results.kpi_id.eq(3), "numerator"].iloc[0])
    non_enabled_ok = night_non_enabled == 0 and sql_night_orders == python_night
    add_check(checks, "Night orders at non-enabled stores are not filtered", f"non-enabled=0; all night rows={python_night}", f"non-enabled={night_non_enabled}; KPI 6 source night rows={sql_night_orders}", non_enabled_ok)

    approved_duplicates = connection.execute("SELECT metric_value FROM approved_audit_metrics WHERE metric_name='exact_full_row_duplicates_removed'").fetchone()
    raw_utc = int(connection.execute("SELECT SUM(CASE WHEN trim(created_at) GLOB '*Z' THEN 1 ELSE 0 END) FROM raw_orders_audit").fetchone()[0])
    legacy_utc_mismatch = int(connection.execute("SELECT COUNT(*) FROM raw_orders_audit WHERE trim(created_at) GLOB '*Z' AND lower(trim(source_system)) != 'legacy_pos'").fetchone()[0])
    audit_ok = approved_duplicates is not None and int(approved_duplicates[0]) == 1133 and raw_utc == 102224 and legacy_utc_mismatch == 0
    add_check(checks, "KPI 10/11 use approved raw audit evidence", "duplicates=1,133; Z timestamps=102,224; all Z rows legacy_pos", f"duplicates={approved_duplicates[0] if approved_duplicates else None}; raw Z={raw_utc}; non-legacy Z={legacy_utc_mismatch}", audit_ok)

    checks.append({
        "validation_type": "structural", "kpi_id": "", "kpi_name": "Numerical comparison tolerance",
        "sql_result": f"relative={NUMERIC_REL_TOLERANCE}; absolute={NUMERIC_ABS_TOLERANCE}",
        "python_result": "documented numeric tolerances", "difference": "", "status": "PASS",
        "details": "Applied to each KPI numerator, denominator, and result; no displayed result is silently rounded before comparison.",
    })
    return checks


def main():
    require_file(DATABASE_PATH)
    require_file(PYTHON_RESULTS_PATH)
    query_paths = sorted(SQL_DIR.glob("[0-9][0-9]_*.sql"))
    actual_query_names = {path.name for path in query_paths}
    expected_query_names = set(EXPECTED_QUERY_OUTPUTS)
    if actual_query_names != expected_query_names:
        raise SQLValidationError(
            f"Expected exactly 12 mapped KPI SQL files. Missing={sorted(expected_query_names - actual_query_names)}; "
            f"unexpected={sorted(actual_query_names - expected_query_names)}."
        )
    protected_paths = all_protected_files()
    hashes_before = {path: sha256(path) for path in protected_paths}
    python_results = pd.read_csv(PYTHON_RESULTS_PATH)
    with sqlite3.connect(DATABASE_PATH) as connection:
        sql_results, query_file_checks = read_sql_results(connection, query_paths)
        kpi_checks = compare_kpi_rows(sql_results, python_results)
        structural_checks = validate_database(connection, python_results)
    checks = query_file_checks + kpi_checks + structural_checks
    failed = [row for row in checks if row["status"] != "PASS"]
    hashes_after = {path: sha256(path) for path in protected_paths}
    input_hashes_unchanged = hashes_before == hashes_after
    checks.append({
        "validation_type": "structural", "kpi_id": "", "kpi_name": "Protected source and approved files unchanged",
        "sql_result": str(input_hashes_unchanged), "python_result": "all protected SHA-256 hashes unchanged",
        "difference": "", "status": "PASS" if input_hashes_unchanged else "FAIL",
        "details": f"Protected files checked: {len(protected_paths):,}",
    })
    if not input_hashes_unchanged:
        failed.append(checks[-1])
    if failed:
        raise SQLValidationError(
            f"SQL reconciliation failed: {len(failed):,} validation(s) failed. "
            + " | ".join(f"{row['kpi_name']}: {row['details']}" for row in failed[:8])
        )

    summary = pd.DataFrame(checks)
    query_check_count = len(query_file_checks)
    kpi_check_count = len(kpi_checks)
    structural_check_count = sum(row["validation_type"] == "structural" for row in checks)
    warning_count = sum(row["status"] == "WARNING" for row in checks)
    pass_count = sum(row["status"] == "PASS" for row in checks)
    fail_count = sum(row["status"] == "FAIL" for row in checks)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    # Outputs are written only after every KPI and structural check passes.
    summary.to_csv(SUMMARY_PATH, index=False)
    lines = [
        "# SQL KPI reconciliation\n\n",
        f"Final status: **PASS** — {pass_count:,} PASS; {fail_count:,} FAIL; {warning_count:,} warnings; {len(checks):,} total validations.\n\n",
        f"- Individual SQL file checks: {query_check_count:,}\n",
        f"- KPI reconciliation result checks: {kpi_check_count:,}\n",
        f"- Structural checks: {structural_check_count:,}\n\n",
        f"Database: `data/processed/zippto_analytics.db`. SQL used {len(query_paths)} individual query files.\n\n",
        "## Database tables and row counts\n\n",
        "| Table | Rows |\n|---|---:|\n",
    ]
    with sqlite3.connect(DATABASE_PATH) as connection:
        table_names = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        for table in table_names:
            rows = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            lines.append(f"| `{table}` | {rows:,} |\n")
    lines.extend([
        "\n## SQL query files\n\n",
        *[f"- `{path.relative_to(ROOT).as_posix()}`\n" for path in query_paths],
        "\n## Individual SQL file ID and row-count checks\n\n",
        "| SQL file | Expected KPI ID | Actual KPI IDs | Expected rows | Actual rows | Status |\n|---|---:|---|---:|---:|---|\n",
    ])
    for row in query_file_checks:
        expected_id, expected_rows = EXPECTED_QUERY_OUTPUTS[row["kpi_name"]]
        actual_id_text = row["sql_result"].split("; rows=")[0].replace("KPI IDs=", "")
        actual_rows_text = row["sql_result"].rsplit("rows=", 1)[-1]
        lines.append(f"| `{row['kpi_name']}` | {expected_id} | {actual_id_text} | {expected_rows} | {actual_rows_text} | {row['status']} |\n")
    lines.extend([
        "\n## KPI reconciliation\n\n",
        "| KPI | Name | SQL result | Python result | Difference | Status |\n|---:|---|---:|---:|---:|---|\n",
    ])
    for row in kpi_checks:
        difference = row["difference"]
        lines.append(f"| {row['kpi_id']} | {row['kpi_name']} | {row['sql_result']} | {row['python_result']} | {difference} | {row['status']} |\n")
    lines.extend([
        "\n## Structural validations\n\n",
        "| Validation | Status | Details |\n|---|---|---|\n",
    ])
    for row in structural_checks:
        lines.append(f"| {row['kpi_name']} | {row['status']} | {row['details']} |\n")
    lines.extend([
        "\n## Precision and limitations\n\n",
        f"Numerical comparisons use relative tolerance `{NUMERIC_REL_TOLERANCE}` and absolute tolerance `{NUMERIC_ABS_TOLERANCE}` for numerator, denominator, and result values. "
        "The SQL outputs matched the Python outputs within those tolerances.\n\n",
        "KPI 12 retains all 42,000 assigned customers, including zero-order users. Assignment values are date-only for 2026-09-28, "
        "so order-versus-assignment sequence within that day is unavailable; the comparison is not a causal claim.\n\n",
        "Refund transactions remain separate records and are linked through parent order IDs. The complete 912-row store-night grid "
        "and all 24 hourly rider-cost entries were retained. Source and approved processed/report inputs kept their SHA-256 hashes.\n",
    ])
    RECONCILIATION_REPORT.write_text("".join(lines), encoding="utf-8")
    print(
        f"SQL validation: {query_check_count:,} individual query checks; "
        f"{kpi_check_count:,} KPI reconciliation checks; {structural_check_count:,} structural checks; "
        f"{len(checks):,} total; {pass_count:,} PASS; {fail_count:,} FAIL; {warning_count:,} warnings"
    )
    print(f"Wrote {RECONCILIATION_REPORT}")
    print(f"Wrote {SUMMARY_PATH}")


if __name__ == "__main__":
    try:
        main()
    except (SQLValidationError, FileNotFoundError) as error:
        raise SystemExit(f"SQL validation failed: {error}") from error
