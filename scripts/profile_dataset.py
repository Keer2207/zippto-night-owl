"""Create a readable, reproducible profile of the Zippto source files."""

from pathlib import Path
import json
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "data" / "raw" / "source_files"
REPORT_DIR = ROOT / "reports"


def find_column(frame, name):
    """Find a column without depending on capitalization or surrounding spaces."""
    wanted = name.strip().lower()
    for column in frame.columns:
        if str(column).strip().lower() == wanted:
            return column
    return None


def read_csv(path):
    """Read a source CSV and explain failures with the file name."""
    try:
        return pd.read_csv(path)
    except Exception as error:
        raise RuntimeError(f"Could not read {path.name}: {error}") from error


def add_column_profiles(file_name, frame, rows):
    for column in frame.columns:
        rows.append({
            "file": file_name,
            "column": column,
            "dtype": str(frame[column].dtype),
            "row_count": len(frame),
            "missing_count": int(frame[column].isna().sum()),
            "missing_percent": round(float(frame[column].isna().mean() * 100), 2),
            "unique_values": int(frame[column].nunique(dropna=True)),
        })


def add_categories(file_name, column, series, rows):
    counts = series.fillna("<missing>").astype(str).value_counts(dropna=False)
    for value, count in counts.items():
        rows.append({"file": file_name, "column": column, "value": value, "count": int(count)})


def basic_frame_details(name, frame, report, column_rows):
    report.append(f"## {name}\n\n- Rows: {len(frame):,}\n- Columns: {len(frame.columns):,}\n- Exact duplicate rows: {int(frame.duplicated().sum()):,}\n")
    report.append("Missing values by column:\n")
    report.extend(f"- `{column}`: {int(frame[column].isna().sum()):,}\n" for column in frame.columns)
    add_column_profiles(name, frame, column_rows)


def profile_orders(frame, report, category_rows):
    report.append("## Orders detail\n")
    report.append(f"Exact duplicate rows: {int(frame.duplicated().sum()):,}\n")
    order_id = find_column(frame, "order_id")
    if order_id:
        duplicate_mask = frame[order_id].duplicated(keep="first")
        report.append(f"Duplicate order_id values: {int(frame.loc[duplicate_mask, order_id].nunique()):,}; excess duplicate rows: {int(duplicate_mask.sum()):,}\n")
    for label, candidates in [("Order status", ["status", "order_status"]), ("Source system", ["source_system", "source"]), ("Test flag", ["is_test", "test_order", "test_flag"]), ("City", ["city"]), ("Timestamps", [])]:
        column = next((find_column(frame, c) for c in candidates if find_column(frame, c)), None)
        if label == "Timestamps":
            time_columns = [c for c in frame.columns if any(word in str(c).lower() for word in ("timestamp", "_at", "datetime"))]
            source_column = find_column(frame, "source_system")
            for column in time_columns:
                if source_column is None:
                    report.append(f"Timestamp `{column}` was not parsed because `source_system` is missing; timezone cannot be selected safely.\n")
                    continue

                # Normalize each source system according to its documented timezone.
                # App values are naive local IST; legacy_pos values carry UTC (Z).
                values = frame[column].astype("string").str.strip()
                sources = frame[source_column].astype("string").str.strip().str.lower()
                normalized_ist = pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns, Asia/Kolkata]")
                missing_count = int(values.isna().sum())
                source_counts = sources.fillna("<missing>").value_counts()

                for source_name in ["app", "legacy_pos"]:
                    source_mask = sources.eq(source_name).fillna(False)
                    timestamp_values = values.loc[source_mask]
                    if source_name == "app":
                        parsed_local = pd.to_datetime(timestamp_values, errors="coerce")
                        # Localize naive app timestamps as IST, then keep them in common IST.
                        normalized_ist.loc[source_mask] = parsed_local.dt.tz_localize(
                            "Asia/Kolkata", ambiguous="NaT", nonexistent="NaT"
                        )
                    else:
                        parsed_utc = pd.to_datetime(timestamp_values, errors="coerce", utc=True)
                        normalized_ist.loc[source_mask] = parsed_utc.dt.tz_convert("Asia/Kolkata")

                supported_source = sources.isin(["app", "legacy_pos"]).fillna(False)
                attempted = values.notna() & supported_source
                successful = normalized_ist.notna() & attempted
                failures = int((attempted & normalized_ist.isna()).sum())
                successful_count = int(successful.sum())
                parsed = normalized_ist.loc[successful]
                format_counts = values.str.contains("T", regex=False).map({True: "ISO-like with T", False: "space-separated or other"}).value_counts()
                report.append(
                    f"Timestamp `{column}` timezone handling: `app` values without timezone are treated as local IST; "
                    "`legacy_pos` values are parsed as UTC and converted to IST. Both are compared as timezone-aware IST timestamps.\n"
                )
                report.append("Timestamp rows by source system: " + ", ".join(f"{name}={int(count):,}" for name, count in source_counts.items()) + ".\n")
                report.append(
                    f"Timestamp parse results: successfully parsed {successful_count:,} of {int(attempted.sum()):,} non-missing timestamps; "
                    f"failures={failures:,}; missing timestamp values={missing_count:,}; "
                    f"unsupported or missing source-system rows={int((values.notna() & ~supported_source).sum()):,}.\n"
                )
                report.append(
                    f"Corrected chronological range in IST: minimum `{parsed.min() if len(parsed) else 'n/a'}`, "
                    f"maximum `{parsed.max() if len(parsed) else 'n/a'}`.\n"
                )
                report.append(
                    f"Timestamp strings ending in Z: {int(values.str.endswith('Z', na=False).sum()):,}. "
                    "Format counts: " + ", ".join(f"{key}={value:,}" for key, value in format_counts.items()) + ".\n"
                )
            continue
        if column is None:
            continue
        if label == "Test flag":
            normalized = frame[column].astype("string").str.strip().str.lower()
            test = normalized.isin(["true", "1", "yes", "y", "test"])
            report.append(f"Test versus non-test: test={int(test.sum()):,}, non-test={int((~test & normalized.notna()).sum()):,}, missing={int(normalized.isna().sum()):,}.\n")
        else:
            report.append(f"{label} distribution (`{column}`):\n")
            add_categories("orders.csv", column, frame[column], category_rows)
            report.extend(f"- {value}: {count:,}\n" for value, count in frame[column].fillna("<missing>").astype(str).value_counts().items())
            if label == "City":
                report.append("City spellings are listed exactly as stored above.\n")
    report.append("\nNumerical summaries:\n")
    aliases = {"GMV": ["gmv"], "Discount": ["discount"], "Delivery fee": ["delivery_fee"], "Promised minutes": ["promised_minutes"], "Delivered minutes": ["delivered_minutes"]}
    for label, names in aliases.items():
        column = next((find_column(frame, n) for n in names if find_column(frame, n)), None)
        if column is None:
            report.append(f"- {label}: matching column not found.\n")
        else:
            numbers = pd.to_numeric(frame[column], errors="coerce")
            report.append(f"- {label} (`{column}`):\n\n{numbers.describe().to_string()}\n\n")


def main():
    if not SOURCE_DIR.is_dir():
        raise FileNotFoundError(f"Source folder not found: {SOURCE_DIR}. Extract the ZIP there first.")
    csv_files = sorted(SOURCE_DIR.glob("*.csv"))
    json_files = sorted(SOURCE_DIR.glob("*.json"))
    if not csv_files and not json_files:
        raise FileNotFoundError(f"No CSV or JSON source files found in {SOURCE_DIR}.")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report = ["# Zippto Night Owl dataset profile\n\nGenerated by `scripts/profile_dataset.py`. Source files are read only; this script does not clean or rewrite them.\n\n"]
    column_rows, category_rows = [], []
    frames = {path.name: read_csv(path) for path in csv_files}
    for name, frame in frames.items():
        basic_frame_details(name, frame, report, column_rows)
        if name == "orders.csv":
            profile_orders(frame, report, category_rows)
        if name == "experiment_assignment.csv":
            group = next((find_column(frame, c) for c in ["experiment_group", "group", "variant"] if find_column(frame, c)), None)
            customer = find_column(frame, "customer_id")
            if group:
                add_categories(name, group, frame[group], category_rows)
                report.append(f"Experiment group distribution (`{group}`):\n" + "".join(f"- {v}: {n:,}\n" for v, n in frame[group].fillna("<missing>").astype(str).value_counts().items()))
            if customer:
                report.append(f"Duplicate customer IDs: {int(frame[customer].duplicated().sum()):,} excess rows ({int(frame[customer].nunique(dropna=True)):,} unique non-missing IDs).\n")
        if name == "stores.csv":
            night = next((find_column(frame, c) for c in ["night_enabled", "is_night_enabled"] if find_column(frame, c)), None)
            city = find_column(frame, "city")
            for label, column in [("Night-enabled flag", night), ("Store city", city)]:
                if column:
                    add_categories(name, column, frame[column], category_rows)
                    report.append(f"{label} distribution:\n" + "".join(f"- {v}: {n:,}\n" for v, n in frame[column].fillna("<missing>").astype(str).value_counts().items()))
        if name != "orders.csv":
            for id_column in [c for c in frame.columns if str(c).strip().lower().endswith("_id")]:
                report.append(f"Unique IDs in `{id_column}`: {int(frame[id_column].nunique(dropna=True)):,}; missing IDs: {int(frame[id_column].isna().sum()):,}.\n")
            city = find_column(frame, "city")
            if city and name not in ("stores.csv", "experiment_assignment.csv"):
                add_categories(name, city, frame[city], category_rows)
                report.append(f"City distribution (`{city}`):\n" + "".join(f"- {v}: {n:,}\n" for v, n in frame[city].fillna("<missing>").astype(str).value_counts().items()))
    for path in json_files:
        report.append(f"## {path.name}\n\nContents:\n\n```json\n")
        try:
            with path.open(encoding="utf-8") as handle:
                content = json.load(handle)
        except Exception as error:
            raise RuntimeError(f"Could not read JSON {path.name}: {error}") from error
        report.append(json.dumps(content, indent=2, ensure_ascii=False) + "\n```\n\n")
        report.append(f"Top-level structure: {type(content).__name__}; " + (f"keys: {', '.join(map(str, content.keys()))}" if isinstance(content, dict) else f"items: {len(content)}" if isinstance(content, list) else "scalar value") + "\n")
    if "cost_rider_by_hour.csv" in frames:
        report.append("## cost_rider_by_hour.csv contents\n\n```csv\n")
        report.append((SOURCE_DIR / "cost_rider_by_hour.csv").read_text(encoding="utf-8-sig"))
        report.append("```\n\nBasic structure: 24 rows, 2 columns; hourly rider cost values and missingness are summarized in the sections above.\n")
    pd.DataFrame(column_rows).to_csv(REPORT_DIR / "column_profile.csv", index=False)
    pd.DataFrame(category_rows, columns=["file", "column", "value", "count"]).to_csv(REPORT_DIR / "category_profile.csv", index=False)
    (REPORT_DIR / "dataset_profile.md").write_text("".join(report), encoding="utf-8")
    print(f"Wrote {REPORT_DIR / 'dataset_profile.md'}")
    print(f"Wrote {REPORT_DIR / 'column_profile.csv'}")
    print(f"Wrote {REPORT_DIR / 'category_profile.csv'}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Profiling failed: {error}", file=sys.stderr)
        raise SystemExit(1)
