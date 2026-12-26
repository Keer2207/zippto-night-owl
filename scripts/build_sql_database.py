"""Build a reproducible SQLite database from approved Zippto analysis inputs."""

from pathlib import Path
import hashlib
import json
import os
import re
import sqlite3
import tempfile

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "source_files"
PROCESSED_DIR = ROOT / "data" / "processed"
REPORT_DIR = ROOT / "reports"
DATABASE_PATH = PROCESSED_DIR / "zippto_analytics.db"
BUILD_AUDIT_PATH = REPORT_DIR / "sql_database_build_audit.md"


class DatabaseBuildError(RuntimeError):
    """Raised when an input or database integrity check fails."""


def require_file(path):
    if not path.is_file():
        raise FileNotFoundError(f"Required SQL database input not found: {path}")
    return path


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(path):
    require_file(path)
    try:
        return pd.read_csv(path, low_memory=False)
    except Exception as error:
        raise DatabaseBuildError(f"Could not read {path}: {error}") from error


def parse_boolean_column(series, label):
    """Convert documented boolean representations to SQLite integer 0/1."""
    values = {"true": 1, "false": 0, "1": 1, "0": 0, "yes": 1, "no": 0}
    parsed = []
    for index, value in series.items():
        if isinstance(value, bool):
            parsed.append(int(value))
        elif pd.isna(value) or str(value).strip().casefold() not in values:
            raise DatabaseBuildError(f"Unexpected boolean in {label} at row {index}: {value!r}")
        else:
            parsed.append(values[str(value).strip().casefold()])
    return pd.Series(parsed, index=series.index, dtype="int64")


def read_approved_duplicate_count(cleaning_audit):
    text = cleaning_audit.read_text(encoding="utf-8")
    match = re.search(r"Exact full-row duplicates removed:\s*([\d,]+)", text)
    if not match:
        raise DatabaseBuildError("Could not read exact duplicate count from reports/cleaning_audit.md.")
    return int(match.group(1).replace(",", ""))


def make_input_frames():
    files = {
        "orders_delivered": PROCESSED_DIR / "analysis_delivered_orders.csv",
        "orders_delivered_enriched": PROCESSED_DIR / "analysis_delivered_orders_enriched.csv",
        "refund_transactions": PROCESSED_DIR / "analysis_refund_transactions.csv",
        "refunds_by_order": PROCESSED_DIR / "analysis_refunds_by_order.csv",
        "store_night_costs": PROCESSED_DIR / "analysis_store_night_costs.csv",
        "experiment_assignments": PROCESSED_DIR / "experiment_assignment_cleaned.csv",
        "stores": PROCESSED_DIR / "stores_cleaned.csv",
        "raw_orders_audit": RAW_DIR / "orders.csv",
        "rider_hour_costs": RAW_DIR / "cost_rider_by_hour.csv",
    }
    for path in files.values():
        require_file(path)
    frames = {name: read_csv(path) for name, path in files.items()}
    for name, frame in frames.items():
        if frame.empty:
            raise DatabaseBuildError(f"SQL input {name} has no rows.")
    for name, frame in frames.items():
        for column in frame.columns:
            if column in {"is_test", "is_refund", "repeated_order_id", "timestamp_valid", "city_mapping_valid", "refund_parent_unmatched", "is_night_order", "is_since_launch", "night_enabled"}:
                frame[column] = parse_boolean_column(frame[column], f"{name}.{column}")
    return files, frames


def inspect_existing_database():
    """Only replace a database previously created by this project script."""
    if not DATABASE_PATH.exists():
        return "No existing database."
    try:
        connection = sqlite3.connect(f"file:{DATABASE_PATH.as_posix()}?mode=ro", uri=True)
        try:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "build_metadata" not in tables:
                raise DatabaseBuildError(
                    f"Existing file {DATABASE_PATH} is not marked as a Zippto SQL database; refusing to replace it."
                )
            metadata = dict(connection.execute("SELECT key, value FROM build_metadata"))
            if metadata.get("database_name") != "zippto_analytics":
                raise DatabaseBuildError(
                    f"Existing database at {DATABASE_PATH} has unrelated metadata; refusing to replace it."
                )
            return f"Inspected existing project database with {len(tables):,} tables; safe project rebuild."
        finally:
            connection.close()
    except sqlite3.DatabaseError as error:
        raise DatabaseBuildError(f"Could not safely inspect existing database {DATABASE_PATH}: {error}") from error


def prepare_reference_frames(frames, cleaning_audit):
    cost_sheet_path = require_file(RAW_DIR / "cost_sheet.json")
    with cost_sheet_path.open(encoding="utf-8") as handle:
        cost_sheet = json.load(handle)
    cost_rows = [
        {"parameter": name, "value": float(value)}
        for name, value in cost_sheet.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    if not cost_rows:
        raise DatabaseBuildError("cost_sheet.json contains no numeric cost parameters.")
    frames["cost_parameters"] = pd.DataFrame(cost_rows)

    raw_orders = frames["raw_orders_audit"]
    raw_duplicates = int(raw_orders.duplicated(keep="first").sum())
    approved_duplicates = read_approved_duplicate_count(cleaning_audit)
    if raw_duplicates != approved_duplicates:
        raise DatabaseBuildError(
            f"Raw exact duplicate count ({raw_duplicates:,}) does not match cleaning audit ({approved_duplicates:,})."
        )
    raw_created = raw_orders["created_at"].astype("string").str.strip()
    raw_utc_count = int(raw_created.str.endswith("Z", na=False).sum())
    audit_rows = [
        {"metric_name": "exact_full_row_duplicates_removed", "metric_value": approved_duplicates,
         "source_description": "reports/cleaning_audit.md; cross-checked against exact full-row raw duplicates"},
        {"metric_name": "raw_created_at_values_ending_z", "metric_value": raw_utc_count,
         "source_description": "raw orders.csv; count of created_at values ending in Z"},
    ]
    frames["approved_audit_metrics"] = pd.DataFrame(audit_rows)
    return raw_duplicates, raw_utc_count


def create_indexes(connection):
    statements = [
        "CREATE UNIQUE INDEX idx_delivered_order_id ON orders_delivered(order_id)",
        "CREATE INDEX idx_delivered_customer ON orders_delivered(customer_id)",
        "CREATE INDEX idx_delivered_city_launch ON orders_delivered(city_normalized, is_since_launch)",
        "CREATE INDEX idx_delivered_period ON orders_delivered(is_since_launch, is_night_order)",
        "CREATE INDEX idx_enriched_order_id ON orders_delivered_enriched(order_id)",
        "CREATE INDEX idx_enriched_customer ON orders_delivered_enriched(customer_id)",
        "CREATE INDEX idx_enriched_store_period ON orders_delivered_enriched(store_id, is_since_launch, is_night_order)",
        "CREATE INDEX idx_refunds_parent ON refund_transactions(parent_order_id)",
        "CREATE INDEX idx_refunds_by_order_parent ON refunds_by_order(parent_order_id)",
        "CREATE INDEX idx_store_nights_city_date ON store_night_costs(city_normalized, night_date)",
        "CREATE INDEX idx_store_nights_store_date ON store_night_costs(store_id, night_date)",
        "CREATE UNIQUE INDEX idx_assignments_customer ON experiment_assignments(customer_id)",
        "CREATE INDEX idx_assignments_group ON experiment_assignments(experiment_group)",
        "CREATE INDEX idx_raw_created_at ON raw_orders_audit(created_at)",
        "CREATE UNIQUE INDEX idx_rider_hour ON rider_hour_costs(hour)",
    ]
    for statement in statements:
        connection.execute(statement)


def build_database(existing_status, frames, raw_duplicates, raw_utc_count):
    fd, temporary_name = tempfile.mkstemp(prefix="zippto_analytics_", suffix=".db", dir=PROCESSED_DIR)
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        with sqlite3.connect(temporary_path) as connection:
            for table_name, frame in frames.items():
                frame.to_sql(table_name, connection, if_exists="fail", index=False)
            metadata = pd.DataFrame([
                {"key": "database_name", "value": "zippto_analytics"},
                {"key": "build_script", "value": "scripts/build_sql_database.py"},
                {"key": "approved_exact_duplicates_removed", "value": str(raw_duplicates)},
                {"key": "raw_utc_timestamp_rows", "value": str(raw_utc_count)},
                {"key": "existing_database_inspection", "value": existing_status},
            ])
            metadata.to_sql("build_metadata", connection, if_exists="fail", index=False)
            create_indexes(connection)
            connection.execute("PRAGMA integrity_check")
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise DatabaseBuildError(f"SQLite integrity check failed: {integrity}")
            row_counts = {
                table: int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
                for table in [*frames, "build_metadata"]
            }
            connection.commit()
        # sqlite3's context manager commits but does not close the file handle.
        # Close it explicitly so Windows can rename the finished temporary file.
        connection.close()
        os.replace(temporary_path, DATABASE_PATH)
        return row_counts
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    cleaning_audit = require_file(REPORT_DIR / "cleaning_audit.md")
    files, frames = make_input_frames()
    cost_sheet_path = require_file(RAW_DIR / "cost_sheet.json")
    protected_paths = {**files, "cost_sheet": cost_sheet_path, "cleaning_audit": cleaning_audit}
    # Hash all raw source files and processed artifacts to confirm the build only reads them.
    protected_paths.update({f"raw:{path.name}": path for path in RAW_DIR.iterdir() if path.is_file()})
    protected_paths.update({
        f"processed:{path.name}": path
        for path in PROCESSED_DIR.iterdir()
        if path.is_file() and path != DATABASE_PATH
    })
    hashes_before = {name: sha256(path) for name, path in protected_paths.items()}
    existing_status = inspect_existing_database()
    raw_duplicates, raw_utc_count = prepare_reference_frames(frames, cleaning_audit)
    row_counts = build_database(existing_status, frames, raw_duplicates, raw_utc_count)
    hashes_after = {name: sha256(path) for name, path in protected_paths.items()}
    if hashes_before != hashes_after:
        raise DatabaseBuildError("An approved input changed during SQL database construction.")

    report_lines = [
        "# SQL database build audit\n\n",
        "Database rebuilt reproducibly from the approved analysis-ready data and required source evidence.\n\n",
        f"- Database: `{DATABASE_PATH.relative_to(ROOT).as_posix()}`\n",
        f"- Existing database inspection: {existing_status}\n",
        "- SQLite integrity check: `ok`\n",
        "- Input SHA-256 hashes before and after build: unchanged\n\n",
        "## Tables and row counts\n\n",
        "| Table | Rows | Source |\n|---|---:|---|\n",
    ]
    sources = {
        "orders_delivered": "analysis_delivered_orders.csv",
        "orders_delivered_enriched": "analysis_delivered_orders_enriched.csv",
        "refund_transactions": "analysis_refund_transactions.csv",
        "refunds_by_order": "analysis_refunds_by_order.csv",
        "store_night_costs": "analysis_store_night_costs.csv",
        "experiment_assignments": "experiment_assignment_cleaned.csv",
        "stores": "stores_cleaned.csv",
        "raw_orders_audit": "raw orders.csv (KPI 10/11 evidence)",
        "rider_hour_costs": "cost_rider_by_hour.csv",
        "cost_parameters": "cost_sheet.json",
        "approved_audit_metrics": "cleaning audit and raw orders evidence",
        "build_metadata": "this build",
    }
    for table, count in row_counts.items():
        report_lines.append(f"| `{table}` | {count:,} | {sources[table]} |\n")
    report_lines.extend([
        "\nRefund transactions remain separate rows. Experiment assignments include assigned customers with no qualifying orders. "
        "The store-night table retains the complete enabled-store grid, including zero-order nights.\n",
    ])
    BUILD_AUDIT_PATH.write_text("".join(report_lines), encoding="utf-8")
    print(f"Built SQLite database: {DATABASE_PATH}")
    print("Tables: " + ", ".join(f"{name}={count:,}" for name, count in row_counts.items()))
    print(f"Wrote {BUILD_AUDIT_PATH}")


if __name__ == "__main__":
    try:
        main()
    except (DatabaseBuildError, FileNotFoundError) as error:
        raise SystemExit(f"SQL database build failed: {error}") from error
