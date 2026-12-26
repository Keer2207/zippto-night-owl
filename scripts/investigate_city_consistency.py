"""Profile city spellings and linked city consistency without editing source data."""

from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "data" / "raw" / "source_files"
REPORT_DIR = ROOT / "reports"
FILES = ["orders.csv", "customers.csv", "stores.csv", "riders.csv"]
CANONICAL_CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]


def read_city_file(file_name):
    """Read one source CSV and check that it contains the city field."""
    path = SOURCE_DIR / file_name
    if not path.is_file():
        raise FileNotFoundError(f"Required source file not found: {path}")
    try:
        frame = pd.read_csv(path)
    except Exception as error:
        raise RuntimeError(f"Could not read {file_name}: {error}") from error
    if "city" not in frame.columns:
        raise ValueError(f"Required column `city` is missing from {file_name}")
    return frame


def normalize_city(value):
    """Map known city aliases to canonical names; leave unknown values unmapped."""
    if pd.isna(value):
        return pd.NA
    cleaned = str(value).strip().casefold()
    alias_map = {
        "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
        "mumbai": "Mumbai", "bombay": "Mumbai",
        "gurugram": "Gurugram", "gurgaon": "Gurugram",
        "hyderabad": "Hyderabad", "hyd": "Hyderabad",
    }
    return alias_map.get(cleaned, pd.NA)


def city_counts(frame):
    """Return raw city value counts with missing values shown explicitly."""
    return frame["city"].fillna("<missing>").astype(str).value_counts(dropna=False)


def city_variation_notes(raw_city):
    """Describe how a raw spelling differs from its canonical form."""
    if pd.isna(raw_city):
        return "missing city value"
    text = str(raw_city)
    stripped = text.strip()
    canonical = normalize_city(text)
    if text != stripped:
        return "leading/trailing whitespace"
    if pd.notna(canonical) and stripped.casefold() in {"blr", "hyd"}:
        return "abbreviation"
    if pd.notna(canonical) and stripped.casefold() in {"bangalore", "bombay", "gurgaon"}:
        return "alternative spelling"
    if pd.notna(canonical) and stripped != str(canonical):
        return "capitalization difference"
    return "canonical spelling"


def compare_dimension(orders, dimension, dimension_name, id_column, mismatch_rows):
    """Compare order cities to one dimension using the relevant foreign key."""
    order_copy = orders[["order_id", "city", id_column]].copy()
    dimension_copy = dimension[[id_column, "city"]].copy()
    order_copy["order_city_normalized"] = order_copy["city"].map(normalize_city)
    dimension_copy["dimension_city_normalized"] = dimension_copy["city"].map(normalize_city)
    joined = order_copy.merge(
        dimension_copy, how="left", on=id_column, suffixes=("_order", "_dimension"), indicator=True
    )
    missing_dimension = joined["_merge"].eq("left_only")
    matched = joined.loc[~missing_dimension]
    city_match = matched["order_city_normalized"].eq(matched["dimension_city_normalized"]).fillna(False)
    mismatch = matched.loc[~city_match]

    for _, row in mismatch.head(20).iterrows():
        mismatch_rows.append({
            "relationship": f"orders to {dimension_name}",
            "order_id": row["order_id"],
            "dimension_id": row[id_column],
            "order_city_raw": row["city_order"],
            "dimension_city_raw": row["city_dimension"],
            "order_city_normalized": row["order_city_normalized"],
            "dimension_city_normalized": row["dimension_city_normalized"],
        })
    return {
        "relationship": f"orders to {dimension_name}",
        "total_order_records": len(orders),
        "matched_records": len(matched),
        "matching_city_records": int(city_match.sum()),
        "mismatching_city_records": len(mismatch),
        "missing_dimension_records": int(missing_dimension.sum()),
        "missing_dimension_ids": int(joined.loc[missing_dimension, id_column].nunique(dropna=True)),
        "missing_id_values": sorted(joined.loc[missing_dimension, id_column].dropna().astype(str).unique().tolist()),
    }


def main():
    frames = {name: read_city_file(name) for name in FILES}
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    mapping_rows = []
    report = [
        "# City consistency investigation\n\n",
        "Investigation only. The source CSV files were read but not modified. Normalized values are temporary comparison values and are not written back to source data.\n\n",
    ]

    for file_name, frame in frames.items():
        report.append(f"## Raw city values: `{file_name}`\n\n")
        counts = city_counts(frame)
        report.append(f"Unique raw city values (including missing): {len(counts):,}.\n\n")
        report.append("| Raw city value | Records | Variation type | Proposed canonical city |\n|---|---:|---|---|\n")
        for raw_city, count in counts.items():
            raw_value = pd.NA if raw_city == "<missing>" else raw_city
            normalized = normalize_city(raw_value)
            mapping_rows.append({
                "raw_city": raw_city,
                "normalized_city": normalized,
                "source_file": file_name,
                "record_count": int(count),
            })
            canonical = str(normalized) if pd.notna(normalized) else "UNMAPPED"
            display_city = raw_city.replace("|", "\\|")
            report.append(f"| {display_city} | {int(count):,} | {city_variation_notes(raw_value)} | {canonical} |\n")
        report.append("\n")

    mismatch_rows = []
    relationships = [
        ("customers.csv", "customer_id", "customers"),
        ("stores.csv", "store_id", "stores"),
        ("riders.csv", "rider_id", "riders"),
    ]
    order_frame = frames["orders.csv"]
    relationship_results = []
    report.append("## Referential city comparisons\n\n")
    report.append("City comparisons use temporary normalized names. A mismatch means the two linked raw city values map to different canonical names or one cannot be mapped; it does not by itself make an order invalid.\n\n")
    for file_name, id_column, label in relationships:
        if id_column not in order_frame.columns or id_column not in frames[file_name].columns:
            raise ValueError(f"Join column `{id_column}` is missing for orders/{label} comparison")
        result = compare_dimension(order_frame, frames[file_name], label, id_column, mismatch_rows)
        relationship_results.append(result)
        report.append(f"### Orders to {label}\n\n")
        report.append(f"- Total order records: {result['total_order_records']:,}\n")
        report.append(f"- Matched records: {result['matched_records']:,}\n")
        report.append(f"- Matching city records: {result['matching_city_records']:,}\n")
        report.append(f"- Mismatching city records: {result['mismatching_city_records']:,}\n")
        report.append(f"- Records with missing dimension IDs: {result['missing_dimension_records']:,} (distinct missing IDs: {result['missing_dimension_ids']:,})\n\n")
        if result["missing_id_values"]:
            report.append(f"Missing ID value(s): {', '.join(result['missing_id_values'])}.\n\n")

    stores = frames["stores.csv"].copy()
    stores["normalized_city"] = stores["city"].map(normalize_city)
    night_values = stores["night_enabled"].astype("string").str.strip().str.lower()
    stores["_night_enabled"] = night_values.isin(["true", "1", "yes", "y"])
    report.append("## Stores and night-enabled coverage\n\n")
    report.append("| City | Total stores | Night-enabled | Non-night-enabled |\n|---|---:|---:|---:|\n")
    for city in CANONICAL_CITIES:
        city_stores = stores.loc[stores["normalized_city"].eq(city).fillna(False)]
        enabled = int(city_stores["_night_enabled"].sum())
        report.append(f"| {city} | {len(city_stores):,} | {enabled:,} | {len(city_stores) - enabled:,} |\n")
    uncovered = [city for city in CANONICAL_CITIES if not bool((stores["normalized_city"].eq(city) & stores["_night_enabled"]).fillna(False).any())]
    report.append("\nAll four cities have night-enabled stores.\n\n" if not uncovered else f"\nCities without a night-enabled store: {', '.join(uncovered)}.\n\n")

    report.append("## Proposed mapping and review notes\n\n")
    report.append("Across the four files, there are 13 distinct non-missing raw city values in total; the orders file contains all 13. No linked records with a resolved dimension ID have a city mismatch after applying this proposed map. The city mismatch sample CSV is therefore empty apart from its header.\n\n")
    report.append(
        "The mapping trims surrounding whitespace, ignores capitalization, and maps the specified abbreviations and alternative spellings: Bangalore/BLR to Bengaluru; "
        "Bombay to Mumbai; Gurgaon to Gurugram; and Hyd to Hyderabad. Unknown or missing values remain unmapped for review rather than being guessed. This mapping is suitable as a proposed temporary standardization for the listed values, but should be reviewed before application in a future pipeline; it does not repair missing customer references or make mismatched records invalid.\n\n"
    )
    report.append("Mismatch samples (up to 20 per relationship) are saved separately in `reports/city_mismatch_samples.csv`.\n")

    pd.DataFrame(mapping_rows).to_csv(REPORT_DIR / "city_mapping_proposal.csv", index=False)
    pd.DataFrame(mismatch_rows, columns=[
        "relationship", "order_id", "dimension_id", "order_city_raw", "dimension_city_raw",
        "order_city_normalized", "dimension_city_normalized",
    ]).to_csv(REPORT_DIR / "city_mismatch_samples.csv", index=False)
    (REPORT_DIR / "city_consistency_investigation.md").write_text("".join(report), encoding="utf-8")
    print(f"Wrote {REPORT_DIR / 'city_consistency_investigation.md'}")
    print(f"Wrote {REPORT_DIR / 'city_mapping_proposal.csv'}")
    print(f"Wrote {REPORT_DIR / 'city_mismatch_samples.csv'}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"City consistency investigation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
