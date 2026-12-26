"""Executive overview for the Zippto Night Owl late-night order analysis."""

from pathlib import Path
import math
from collections import Counter

import altair as alt
import pandas as pd
import streamlit as st


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "dashboard" / "data"

CSV_COLUMNS = {
    "executive_kpis.csv": {
        "record_type", "kpi_id", "kpi_name", "dimension", "dimension_value",
        "numerator", "denominator", "result", "unit", "formula_or_definition",
    },
    "city_performance.csv": {
        "record_type", "kpi_id", "kpi_name", "dimension", "dimension_value",
        "numerator", "denominator", "result", "unit", "formula_or_definition",
    },
    "night_day_comparison.csv": {
        "kpi_id", "kpi_name", "dimension", "dimension_value", "numerator",
        "denominator", "result", "unit", "formula_or_definition",
    },
    "customer_operations.csv": {
        "kpi_id", "kpi_name", "dimension", "dimension_value", "numerator",
        "denominator", "result", "unit", "formula_or_definition",
    },
    "experiment_summary.csv": {
        "kpi_id", "kpi_name", "dimension", "dimension_value", "numerator",
        "denominator", "result", "unit", "formula_or_definition",
        "free_delivery_assigned_users", "control_assigned_users",
        "assignment_date_precision", "timing_limitation",
    },
    "store_night_summary.csv": {
        "night_date", "enabled_store_nights", "zero_order_store_nights",
        "night_delivered_orders", "fixed_store_night_cost_inr",
    },
}


class DashboardDataError(Exception):
    """An aggregate dashboard export is missing or does not match its contract."""


def load_dashboard_data(data_dir=DATA_DIR):
    """Load and check every approved Phase 4.1 aggregate export."""
    data = {}
    for filename, required_columns in CSV_COLUMNS.items():
        path = Path(data_dir) / filename
        display_path = f"dashboard/data/{filename}"
        if not path.is_file():
            raise DashboardDataError(f"Required dashboard data file is missing: {display_path}")
        try:
            frame = pd.read_csv(path, low_memory=False, float_precision="round_trip")
        except Exception as error:
            raise DashboardDataError(
                f"Could not read {display_path} as a valid CSV ({type(error).__name__})."
            ) from error

        missing_columns = sorted(required_columns - set(frame.columns))
        if missing_columns:
            raise DashboardDataError(
                f"{filename} is missing required columns: {', '.join(missing_columns)}"
            )
        if frame.empty:
            raise DashboardDataError(f"{filename} has no data rows.")
        data[filename] = frame
    return data


def validate_expected_rows(data):
    """Reject unexpected, missing, or duplicated KPI rows in approved exports."""
    expected = {
        "executive_kpis.csv": (
            ["record_type", "kpi_id", "dimension", "dimension_value"],
            [
                ("approved_kpi_result", 1, "overall", "all weeks"),
                ("approved_kpi_result", 3, "overall", "since launch"),
                ("approved_kpi_result", 4, "period_type", "night"),
                ("approved_kpi_result", 4, "period_type", "day"),
                ("approved_kpi_result", 6, "period_type", "night"),
                ("approved_kpi_result", 6, "period_type", "day"),
                ("approved_denominator_component", 3, "overall", "since launch"),
            ],
        ),
        "night_day_comparison.csv": (
            ["kpi_id", "dimension", "dimension_value"],
            [(kpi, "period_type", period) for kpi in (4, 6) for period in ("night", "day")],
        ),
        "customer_operations.csv": (
            ["kpi_id", "dimension", "dimension_value"],
            [
                (5, "period_type", "night"), (5, "period_type", "day"),
                (8, "overall", "since launch"),
                (9, "period_type", "night"), (9, "period_type", "day"),
            ],
        ),
        "experiment_summary.csv": (
            ["kpi_id", "dimension", "dimension_value"],
            [
                (12, "experiment_group", "free_delivery"),
                (12, "experiment_group", "control"),
                (12, "experiment_comparison", "free_delivery vs control"),
            ],
        ),
    }
    city_rows = data["city_performance.csv"]
    city_summary = city_rows.loc[
        city_rows["record_type"].eq("ranking_summary")
        & city_rows["kpi_id"].eq(7)
        & city_rows["dimension"].eq("most_negative_city")
    ]
    expected["city_performance.csv"] = (
        ["record_type", "kpi_id", "dimension", "dimension_value"],
        [
            ("city_result", 2, "city", city)
            for city in ("Bengaluru", "Mumbai", "Gurugram", "Hyderabad")
        ]
        + [
            ("city_result", 7, "city", city)
            for city in ("Bengaluru", "Mumbai", "Gurugram", "Hyderabad")
        ]
        + ([tuple(city_summary.iloc[0][["record_type", "kpi_id", "dimension", "dimension_value"]])]
           if len(city_summary) == 1 else []),
    )

    for filename, (key_columns, expected_keys) in expected.items():
        frame = data[filename]
        actual_keys = [tuple(row) for row in frame[key_columns].itertuples(index=False, name=None)]
        counts = Counter(actual_keys)
        expected_set = set(expected_keys)
        actual_set = set(actual_keys)
        duplicates = [key for key, count in counts.items() if count > 1]
        missing = sorted(expected_set - actual_set, key=str)
        unexpected = sorted(actual_set - expected_set, key=str)
        if duplicates or missing or unexpected or len(actual_keys) != len(expected_keys):
            raise DashboardDataError(
                f"Unexpected KPI rows in {filename}; duplicated={duplicates}, "
                f"missing={missing}, unexpected={unexpected}."
            )


def select_one(frame, source_name, **conditions):
    """Return one matching approved row or raise a clear data error."""
    matches = frame
    for column, value in conditions.items():
        if column not in matches.columns:
            raise DashboardDataError(f"{source_name} has no required column '{column}'.")
        matches = matches.loc[matches[column].eq(value)]

    if len(matches) != 1:
        requested = ", ".join(f"{column}={value!r}" for column, value in conditions.items())
        raise DashboardDataError(
            f"Expected one row in {source_name} for {requested}; found {len(matches)}."
        )
    return matches.iloc[0]


def number(row, column, source_name):
    """Read a required numeric value without substituting for missing data."""
    value = pd.to_numeric(pd.Series([row[column]]), errors="coerce").iloc[0]
    if pd.isna(value) or not math.isfinite(float(value)):
        raise DashboardDataError(f"{source_name} has a missing or invalid '{column}' value.")
    return float(value)


def numeric_series(frame, column, source_name):
    """Validate a numeric chart field instead of coercing bad values to zero."""
    values = pd.to_numeric(frame[column], errors="coerce")
    invalid = values.isna() | ~values.map(math.isfinite)
    if invalid.any():
        examples = frame.loc[invalid].index.tolist()[:5]
        raise DashboardDataError(
            f"{source_name} has missing, invalid, or non-finite numeric values in '{column}' at rows {examples}."
        )
    return values


def format_currency(value, signed=False):
    """Format a rupee value for an executive metric card."""
    if signed and value < 0:
        return f"-₹{abs(value):,.2f}"
    if signed and value > 0:
        return f"+₹{value:,.2f}"
    return f"₹{value:,.2f}"


def format_percent(value):
    return f"{value:,.2f}%"


def make_profitability_chart(comparison):
    """Build the approved night/day contribution margin comparison."""
    chart_data = comparison.loc[comparison["kpi_id"].eq(6), ["dimension_value", "result"]].copy()
    chart_data["period"] = chart_data["dimension_value"].str.title()
    chart_data["result"] = numeric_series(chart_data, "result", "night_day_comparison.csv")
    if len(chart_data) != 2 or set(chart_data["dimension_value"]) != {"night", "day"}:
        raise DashboardDataError("night_day_comparison.csv must contain one KPI 6 night row and one day row.")

    minimum = min(float(chart_data["result"].min()), 0.0)
    maximum = max(float(chart_data["result"].max()), 0.0)
    padding = max((maximum - minimum) * 0.12, 1.0)
    zero_line = alt.Chart(pd.DataFrame({"value": [0]})).mark_rule(
        color="#A7C1CC", strokeDash=[5, 4], strokeWidth=2
    ).encode(x="value:Q")
    bars = alt.Chart(chart_data).mark_bar(size=42, cornerRadiusEnd=4).encode(
        x=alt.X(
            "result:Q",
            title="Contribution margin per delivered order (₹)",
            scale=alt.Scale(domain=[minimum - padding, maximum + padding]),
        ),
        y=alt.Y("period:N", title=None, sort=["Night", "Day"]),
        color=alt.condition(
            alt.datum.result < 0,
            alt.value("#FF7C85"),
            alt.value("#40D6A1"),
        ),
        tooltip=[
            alt.Tooltip("period:N", title="Period"),
            alt.Tooltip("result:Q", title="CM per order (₹)", format="+.2f"),
        ],
    )
    labels = bars.mark_text(
        align="left", baseline="middle", dx=7, color="#F1F5F9", fontSize=13
    ).encode(text=alt.Text("result:Q", format="+.2f"))
    return (bars + zero_line + labels).properties(height=150).configure(background="rgba(18,65,77,0.55)").configure_view(stroke=None).configure_axis(labelColor="#7794A2", titleColor="#A7C1CC", gridColor="#29364C", domainColor="#526079", tickColor="#526079").configure_title(color="#F1F5F9")


def make_city_chart(city_rows, weakest_city):
    """Build the sorted city comparison and highlight the approved weakest city."""
    chart_data = city_rows[["dimension_value", "result", "denominator"]].copy()
    chart_data["result"] = numeric_series(chart_data, "result", "city_performance.csv")
    chart_data["denominator"] = numeric_series(chart_data, "denominator", "city_performance.csv")
    chart_data = chart_data.sort_values("result", ascending=True)
    chart_data["highlight"] = chart_data["dimension_value"].eq(weakest_city)
    city_order = chart_data["dimension_value"].tolist()

    minimum = min(float(chart_data["result"].min()), 0.0)
    maximum = max(float(chart_data["result"].max()), 0.0)
    padding = max((maximum - minimum) * 0.12, 1.0)
    zero_line = alt.Chart(pd.DataFrame({"value": [0]})).mark_rule(
        color="#A7C1CC", strokeDash=[5, 4], strokeWidth=2
    ).encode(x="value:Q")
    bars = alt.Chart(chart_data).mark_bar(size=30, cornerRadiusEnd=4).encode(
        x=alt.X(
            "result:Q",
            title="Night contribution margin per delivered order (₹)",
            scale=alt.Scale(domain=[minimum - padding, maximum + padding]),
        ),
        y=alt.Y("dimension_value:N", title=None, sort=city_order),
        color=alt.condition(
            alt.datum.highlight,
            alt.value("#FF7C85"),
            alt.value("#9B4B54"),
        ),
        tooltip=[
            alt.Tooltip("dimension_value:N", title="City"),
            alt.Tooltip("result:Q", title="CM per order (₹)", format="+.2f"),
            alt.Tooltip("denominator:Q", title="Night delivered orders", format=",.0f"),
        ],
    )
    labels = bars.mark_text(
        align="left", baseline="middle", dx=7, color="#F1F5F9", fontSize=12
    ).encode(text=alt.Text("result:Q", format="+.2f"))
    return (bars + zero_line + labels).properties(height=235).configure(background="rgba(18,65,77,0.55)").configure_view(stroke=None).configure_axis(labelColor="#7794A2", titleColor="#A7C1CC", gridColor="#29364C", domainColor="#526079", tickColor="#526079").configure_title(color="#F1F5F9")


def make_city_gmv_chart(city_rows):
    """Build city net-GMV context from the approved KPI 2 rows."""
    chart_data = city_rows[["dimension_value", "result"]].copy()
    chart_data["result"] = numeric_series(chart_data, "result", "city_performance.csv")
    chart_data = chart_data.sort_values("result", ascending=True)
    city_order = chart_data["dimension_value"].tolist()
    bars = alt.Chart(chart_data).mark_bar(color="#55C9F0", size=30, cornerRadiusEnd=4).encode(
        x=alt.X("result:Q", title="Net GMV (₹)", axis=alt.Axis(format="~s")),
        y=alt.Y("dimension_value:N", title=None, sort=city_order),
        tooltip=[
            alt.Tooltip("dimension_value:N", title="City"),
            alt.Tooltip("result:Q", title="Net GMV (₹)", format=",.2f"),
        ],
    )
    labels = bars.mark_text(
        align="left", baseline="middle", dx=7, color="#F1F5F9", fontSize=12
    ).encode(text=alt.Text("result:Q", format="~s"))
    return (bars + labels).properties(height=235).configure(background="rgba(18,65,77,0.55)").configure_view(stroke=None).configure_axis(labelColor="#7794A2", titleColor="#A7C1CC", gridColor="#29364C", domainColor="#526079", tickColor="#526079").configure_title(color="#F1F5F9")


def make_period_rate_chart(operations, kpi_id, title, source_name, color):
    """Compare the approved night/day percentage rows without recalculating them."""
    chart_data = operations.loc[
        operations["kpi_id"].eq(kpi_id) & operations["dimension"].eq("period_type"),
        ["dimension_value", "numerator", "denominator", "result", "unit"],
    ].copy()
    if len(chart_data) != 2 or set(chart_data["dimension_value"]) != {"night", "day"}:
        raise DashboardDataError(
            f"{source_name} must contain exactly one night and one day row for KPI {kpi_id}."
        )
    for column in ("numerator", "denominator", "result"):
        chart_data[column] = numeric_series(chart_data, column, source_name)
    if not chart_data["unit"].eq("%").all():
        raise DashboardDataError(f"KPI {kpi_id} in {source_name} must use percent units.")
    if not chart_data["result"].between(0, 100).all():
        raise DashboardDataError(f"KPI {kpi_id} in {source_name} contains a rate outside 0–100%.")

    chart_data["period"] = chart_data["dimension_value"].str.title()
    bars = alt.Chart(chart_data).mark_bar(color=color, size=42, cornerRadiusEnd=4).encode(
        x=alt.X("period:N", title=None, sort=["Night", "Day"]),
        y=alt.Y("result:Q", title="Rate (%)", scale=alt.Scale(domain=[0, 100])),
        tooltip=[
            alt.Tooltip("period:N", title="Period"),
            alt.Tooltip("result:Q", title="Rate (%)", format=".2f"),
            alt.Tooltip("numerator:Q", title="Numerator", format=",.2f"),
            alt.Tooltip("denominator:Q", title="Denominator", format=",.2f"),
        ],
    )
    labels = bars.mark_text(dy=-8, color="#F1F5F9", fontSize=12).encode(
        text=alt.Text("result:Q", format=".2f")
    )
    return (bars + labels).properties(title=title, height=230).configure(background="rgba(18,65,77,0.55)").configure_view(stroke=None).configure_axis(labelColor="#7794A2", titleColor="#A7C1CC", gridColor="#29364C", domainColor="#526079", tickColor="#526079").configure_title(color="#F1F5F9")


def get_experiment_rows(experiment):
    """Select and validate the approved KPI 12 aggregate rows."""
    if len(experiment) != 3:
        raise DashboardDataError(
            f"experiment_summary.csv must contain exactly three KPI 12 rows; found {len(experiment)}."
        )
    free = select_one(
        experiment, "experiment_summary.csv", kpi_id=12,
        dimension="experiment_group", dimension_value="free_delivery",
    )
    control = select_one(
        experiment, "experiment_summary.csv", kpi_id=12,
        dimension="experiment_group", dimension_value="control",
    )
    lift = select_one(
        experiment, "experiment_summary.csv", kpi_id=12,
        dimension="experiment_comparison", dimension_value="free_delivery vs control",
    )
    expected_counts = {
        "free_delivery": (number(free, "denominator", "experiment_summary.csv"), 21098),
        "control": (number(control, "denominator", "experiment_summary.csv"), 20902),
    }
    for group, (actual, expected) in expected_counts.items():
        if actual != expected:
            raise DashboardDataError(
                f"Experiment group {group} has {actual:,.0f} assigned users; expected {expected:,.0f}."
            )
    for row in (free, control, lift):
        if row["assignment_date_precision"] != "date-only":
            raise DashboardDataError("KPI 12 assignment timing must retain its approved date-only limitation.")
        if not isinstance(row["timing_limitation"], str) or not row["timing_limitation"].strip():
            raise DashboardDataError("experiment_summary.csv is missing its assignment timing limitation text.")
    timing_notes = {str(row["timing_limitation"]) for row in (free, control, lift)}
    if len(timing_notes) != 1 or "2026-09-28" not in next(iter(timing_notes)):
        raise DashboardDataError("KPI 12 rows must share the approved 2026-09-28 date-only timing limitation.")
    if number(free, "free_delivery_assigned_users", "experiment_summary.csv") != expected_counts["free_delivery"][1]:
        raise DashboardDataError("Free-delivery group metadata does not match its assigned-user denominator.")
    if number(control, "control_assigned_users", "experiment_summary.csv") != expected_counts["control"][1]:
        raise DashboardDataError("Control group metadata does not match its assigned-user denominator.")
    if free["unit"] != "orders/user" or control["unit"] != "orders/user" or lift["unit"] != "%":
        raise DashboardDataError("KPI 12 rows have unexpected units in experiment_summary.csv.")
    return free, control, lift


def make_experiment_chart(free, control):
    """Chart approved KPI 12 rates, including group numerator and denominator."""
    chart_data = pd.DataFrame([
        {
            "group": "Free delivery",
            "night_orders": number(free, "numerator", "experiment_summary.csv"),
            "assigned_users": number(free, "denominator", "experiment_summary.csv"),
            "result": number(free, "result", "experiment_summary.csv"),
        },
        {
            "group": "Control",
            "night_orders": number(control, "numerator", "experiment_summary.csv"),
            "assigned_users": number(control, "denominator", "experiment_summary.csv"),
            "result": number(control, "result", "experiment_summary.csv"),
        },
    ])
    bars = alt.Chart(chart_data).mark_bar(size=48, cornerRadiusEnd=4).encode(
        x=alt.X("group:N", title=None, sort=["Free delivery", "Control"]),
        y=alt.Y("result:Q", title="Night orders per assigned user", scale=alt.Scale(domainMin=0)),
        color=alt.Color(
            "group:N",
            scale=alt.Scale(domain=["Free delivery", "Control"], range=["#55C9F0", "#7794A2"]),
            legend=None,
        ),
        tooltip=[
            alt.Tooltip("group:N", title="Group"),
            alt.Tooltip("result:Q", title="Night orders per assigned user", format=".6f"),
            alt.Tooltip("night_orders:Q", title="Night orders", format=",.0f"),
            alt.Tooltip("assigned_users:Q", title="Assigned users", format=",.0f"),
        ],
    )
    labels = bars.mark_text(dy=-8, color="#1D2939", fontSize=12).encode(
        text=alt.Text("result:Q", format=".6f")
    )
    return (bars + labels).properties(title="Observed night orders per assigned user", height=270).configure(background="rgba(18,65,77,0.55)").configure_view(stroke=None).configure_axis(labelColor="#7794A2", titleColor="#A7C1CC", gridColor="#29364C", domainColor="#526079", tickColor="#526079").configure_title(color="#F1F5F9")


def prepare_store_night_summary(store_summary, expected_night_orders):
    """Validate and sort the already-aggregated daily store-night export."""
    if len(store_summary) != 57:
        raise DashboardDataError(
            f"store_night_summary.csv must contain 57 daily rows; found {len(store_summary)}."
        )
    daily = store_summary.copy()
    daily["parsed_date"] = pd.to_datetime(
        daily["night_date"], format="%Y-%m-%d", errors="coerce"
    )
    if daily["parsed_date"].isna().any():
        bad_rows = daily.index[daily["parsed_date"].isna()].tolist()[:5]
        raise DashboardDataError(f"store_night_summary.csv has invalid night_date values at rows {bad_rows}.")
    if daily["parsed_date"].duplicated().any():
        raise DashboardDataError("store_night_summary.csv contains duplicate daily dates.")
    for column in (
        "enabled_store_nights", "zero_order_store_nights",
        "night_delivered_orders", "fixed_store_night_cost_inr",
    ):
        daily[column] = numeric_series(daily, column, "store_night_summary.csv")
    for column in ("enabled_store_nights", "zero_order_store_nights", "night_delivered_orders"):
        if (daily[column] < 0).any() or not daily[column].mod(1).eq(0).all():
            raise DashboardDataError(
                f"store_night_summary.csv column '{column}' must contain non-negative whole-number counts."
            )
    if not daily["enabled_store_nights"].eq(16).all():
        raise DashboardDataError("Every date must contain exactly 16 enabled store-night records.")
    if not daily["fixed_store_night_cost_inr"].eq(36800).all():
        raise DashboardDataError("Each date must retain the approved ₹36,800 fixed night-store cost.")
    if daily["parsed_date"].min().strftime("%Y-%m-%d") != "2026-09-28" or daily["parsed_date"].max().strftime("%Y-%m-%d") != "2026-11-23":
        raise DashboardDataError("The approved 57-date store-night range no longer matches 2026-09-28 through 2026-11-23.")

    total_store_nights = int(daily["enabled_store_nights"].sum())
    total_fixed_cost = float(daily["fixed_store_night_cost_inr"].sum())
    total_zero_order_nights = int(daily["zero_order_store_nights"].sum())
    zero_dates = set(daily.loc[daily["zero_order_store_nights"].gt(0), "parsed_date"].dt.strftime("%Y-%m-%d"))
    if total_store_nights != 912:
        raise DashboardDataError(f"Expected 912 store-night records; found {total_store_nights}.")
    if not math.isclose(total_fixed_cost, 2097600.0, rel_tol=0, abs_tol=1e-7):
        raise DashboardDataError(f"Expected total fixed cost ₹2,097,600; found ₹{total_fixed_cost:,.2f}.")
    if total_zero_order_nights != 16 or zero_dates != {"2026-11-23"}:
        raise DashboardDataError(
            "Expected 16 zero-order store-night records, all on 2026-11-23; "
            f"found {total_zero_order_nights} on {sorted(zero_dates)}."
        )
    if int(daily["night_delivered_orders"].sum()) != int(expected_night_orders):
        raise DashboardDataError("Daily store-night orders do not reconcile with the approved KPI 3 numerator.")

    daily = daily.sort_values("parsed_date").reset_index(drop=True)
    daily["night_date"] = daily["parsed_date"].dt.strftime("%Y-%m-%d")
    return daily, {
        "dates": len(daily),
        "store_nights": total_store_nights,
        "fixed_cost": total_fixed_cost,
        "zero_order_nights": total_zero_order_nights,
    }


def make_store_night_chart(daily):
    """Plot daily orders in date order and expose approved daily cost/counts in tooltips."""
    chart_data = daily[[
        "parsed_date", "night_delivered_orders", "enabled_store_nights",
        "fixed_store_night_cost_inr", "zero_order_store_nights",
    ]].copy()
    bars = alt.Chart(chart_data).mark_line(color="#55C9F0", strokeWidth=2.5, point=True).encode(
        x=alt.X("parsed_date:T", title="Night date", sort="ascending", axis=alt.Axis(format="%d %b", tickCount=8, labelAngle=-35)),
        y=alt.Y("night_delivered_orders:Q", title="Delivered night orders (orders)"),
        tooltip=[
            alt.Tooltip("parsed_date:T", title="Night date", format="%Y-%m-%d"),
            alt.Tooltip("night_delivered_orders:Q", title="Delivered night orders", format=",.0f"),
            alt.Tooltip("enabled_store_nights:Q", title="Enabled store-night records", format=",.0f"),
            alt.Tooltip("fixed_store_night_cost_inr:Q", title="Fixed cost (₹)", format=",.2f"),
            alt.Tooltip("zero_order_store_nights:Q", title="Zero-order store-night records", format=",.0f"),
        ],
    )
    return bars.properties(title="Daily night orders and store-night context", height=380).configure(background="rgba(18,65,77,0.55)").configure_view(stroke=None).configure_axis(labelColor="#7794A2", titleColor="#A7C1CC", gridColor="#29364C", domainColor="#526079", tickColor="#526079").configure_title(color="#F1F5F9")


def metric_value(row, source_name):
    return number(row, "result", source_name)


def apply_dashboard_theme():
    """Apply the shared midnight teal glass design system."""
    st.markdown(
        """
        <style>
        :root {
          --night-bg:#07131E;
          --night-bg-2:#0A1C29;
          --night-sidebar:#0D2635;
          --night-panel:rgba(18,65,77,.55);
          --night-panel-2:rgba(16,53,69,.65);
          --night-card:rgba(21,73,83,.72);
          --night-teal:#42E6D0;
          --night-cyan:#55C9F0;
          --night-soft:#1FAEAA;
          --night-positive:#40D6A1;
          --night-negative:#FF7C85;
          --night-text:#F1FAFC;
          --night-secondary:#A7C1CC;
          --night-muted:#7794A2;
          --night-border:rgba(85,201,240,.18);
        }
        html{color-scheme:dark}
        .stApp{
          color:var(--night-text);
          background:
            radial-gradient(ellipse at 82% 0%,rgba(31,174,170,.13),transparent 31rem),
            radial-gradient(ellipse at 12% 78%,rgba(85,201,240,.06),transparent 35rem),
            linear-gradient(145deg,var(--night-bg),var(--night-bg-2));
          background-attachment:fixed;
        }
        [data-testid="stHeader"]{background:rgba(7,19,30,.78)}
        [data-testid="stSidebar"]{background:rgba(13,38,53,.92);border-right:1px solid rgba(66,230,208,.16)}
        .block-container{max-width:1480px;padding-top:1.7rem;padding-bottom:3rem}
        h1{color:var(--night-text);letter-spacing:-.035em;font-weight:680}
        h2,h3{color:#E5F4F7;letter-spacing:-.02em}
        p,li,label{color:#D4E4E9}
        [data-testid="stCaptionContainer"]{color:var(--night-secondary)}
        div[data-testid="stMetric"]{
          background:transparent;
          border:0;
          border-radius:0;
          padding:.2rem .1rem;
          min-height:98px;
          box-shadow:none;
          backdrop-filter:none;
        }
        div[data-testid="stMetricLabel"]{color:var(--night-secondary)}
        div[data-testid="stMetricValue"]{color:var(--night-text);font-weight:680;font-size:clamp(1.3rem,2.1vw,2rem)}
        div[data-testid="stVerticalBlockBorderWrapper"]{
          background:var(--night-panel);
          border:1px solid var(--night-border);
          border-radius:18px;
          box-shadow:0 14px 34px rgba(0,8,16,.19),inset 0 1px rgba(255,255,255,.025);
          backdrop-filter:blur(12px);
          transition:border-color .18s ease,box-shadow .18s ease,transform .18s ease;
        }
        div[data-testid="stVerticalBlockBorderWrapper"]:hover{border-color:rgba(66,230,208,.28);box-shadow:0 16px 38px rgba(0,8,16,.23),0 0 20px rgba(66,230,208,.035)}
        div[data-testid="stDataFrame"]{
          background:var(--night-panel-2);
          border:1px solid var(--night-border);
          border-radius:14px;
          overflow:hidden;
          box-shadow:0 10px 26px rgba(0,8,16,.16);
        }
        [data-testid="stVegaLiteChart"]{
          border:1px solid var(--night-border);
          border-radius:16px;
          padding:.45rem .55rem;
          background:var(--night-panel);
          box-shadow:0 12px 28px rgba(0,8,16,.16);
          overflow:hidden;
        }
        [data-testid="stAlert"]{border-radius:14px;border:1px solid rgba(85,201,240,.19)}
        [data-testid="stSidebar"] [data-testid="stButton"] button{
          min-height:45px;
          justify-content:flex-start;
          text-align:left;
          border-radius:12px;
          color:var(--night-secondary);
          background:rgba(16,53,69,.35);
          border:1px solid transparent;
          transition:background-color .16s ease,border-color .16s ease,box-shadow .16s ease;
        }
        [data-testid="stSidebar"] [data-testid="stButton"] button:hover{
          color:var(--night-text);
          background:rgba(31,174,170,.13);
          border-color:rgba(66,230,208,.22);
        }
        [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"]{
          color:#F1FAFC;
          background:rgba(66,230,208,.14);
          border:1px solid rgba(66,230,208,.42);
          box-shadow:0 0 18px rgba(66,230,208,.10);
        }
        [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"]::after{
          content:"";width:6px;height:6px;flex:0 0 6px;margin-left:auto;border-radius:50%;
          background:var(--night-teal);box-shadow:0 0 10px rgba(66,230,208,.7);
        }
        .zippto-brand{display:flex;align-items:center;gap:.85rem;padding:.4rem .15rem 1rem}
        .zippto-mark{width:2.7rem;height:2.7rem;flex:0 0 auto;color:var(--night-teal)}
        .zippto-word{font-size:1.08rem;font-weight:760;letter-spacing:.13em;color:var(--night-text);line-height:1.2}
        .zippto-product{font-size:.78rem;font-weight:700;letter-spacing:.16em;color:var(--night-teal);margin-top:.12rem}
        .zippto-tagline{font-size:.64rem;color:var(--night-muted);margin-top:.28rem;letter-spacing:.04em}
        .nav-kicker{font-size:.62rem;letter-spacing:.18em;font-weight:700;color:var(--night-muted);padding:.7rem .15rem .55rem}
        .zippto-main-brand{font-size:.65rem;letter-spacing:.17em;font-weight:720;color:var(--night-teal);margin:.1rem 0 .28rem}
        .night-hero-overline{display:flex;align-items:center;gap:.55rem;color:var(--night-teal);font-size:.64rem;letter-spacing:.16em;font-weight:720;margin-bottom:.35rem}
        .night-signal{width:7px;height:7px;border-radius:50%;background:var(--night-teal);box-shadow:0 0 11px rgba(66,230,208,.6)}
        .night-hero-meta{display:inline-flex;align-items:center;gap:.45rem;margin-top:.55rem;padding:.38rem .62rem;border:1px solid rgba(85,201,240,.16);border-radius:999px;background:rgba(16,53,69,.38);color:var(--night-secondary);font-size:.66rem;letter-spacing:.04em}
        .night-hero-meta strong{color:var(--night-text);font-weight:650}
        .night-hero-art{display:flex;align-items:center;justify-content:center;min-height:10rem;color:var(--page-accent,var(--night-teal));filter:drop-shadow(0 0 18px rgba(66,230,208,.16))}
        .night-hero-art svg{width:min(100%,13.5rem);height:auto;overflow:visible}
        .kpi-accent{height:3px;width:2.15rem;border-radius:999px;margin:.1rem 0 .42rem;background:var(--night-teal);box-shadow:0 0 12px rgba(66,230,208,.30)}
        .kpi-accent.negative{background:var(--night-negative);box-shadow:0 0 12px rgba(255,124,133,.24)}
        .kpi-accent.positive{background:var(--night-positive);box-shadow:0 0 12px rgba(64,214,161,.24)}
        .zippto-footer{border-top:1px solid rgba(167,193,204,.13);margin-top:1.35rem;padding-top:.8rem;color:var(--night-muted);font-size:.64rem;letter-spacing:.045em;line-height:1.75}
        hr{border-color:rgba(167,193,204,.13)}
        @media(max-width:768px){
          .block-container{padding:1.1rem 1rem 2rem}
          h1{font-size:1.9rem}
          h2{font-size:1.32rem}
          div[data-testid="stMetric"]{min-height:96px;padding:.82rem}
          .night-hero-art{min-height:7rem}
          .night-hero-art svg{width:9rem}
          [data-testid="stSidebar"] [data-testid="stButton"] button{min-height:42px}
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

def render_metric_cards(cards, columns_per_row=3):
    """Render dynamic KPI rows in balanced, reusable cards."""
    for start in range(0, len(cards), columns_per_row):
        group = cards[start:start + columns_per_row]
        columns = st.columns(len(group), gap="small")
        for column, (label, value, caption) in zip(columns, group):
            with column:
                tone = "negative" if value.startswith("-") else "positive" if value.startswith("+") else "neutral"
                with st.container(border=True):
                    st.markdown(f'<div class="kpi-accent {tone}"></div>', unsafe_allow_html=True)
                    st.metric(label, value)
                    st.caption(caption)


def set_active_page(page):
    """Store the selected sidebar page before Streamlit reruns the app."""
    st.session_state["zippto_active_page"] = page


def render_dashboard(data):
    """Render one navigable dashboard section using approved aggregate data."""
    validate_expected_rows(data)
    executive = data["executive_kpis.csv"]
    comparison = data["night_day_comparison.csv"]
    cities = data["city_performance.csv"]
    operations = data["customer_operations.csv"]
    experiment = data["experiment_summary.csv"]
    store_summary = data["store_night_summary.csv"]

    share = select_one(executive, "executive_kpis.csv", record_type="approved_kpi_result", kpi_id=3, dimension="overall", dimension_value="since launch")
    total_orders = select_one(executive, "executive_kpis.csv", record_type="approved_kpi_result", kpi_id=1, dimension="overall", dimension_value="all weeks")
    night_cm = select_one(comparison, "night_day_comparison.csv", kpi_id=6, dimension_value="night")
    day_cm = select_one(comparison, "night_day_comparison.csv", kpi_id=6, dimension_value="day")
    night_aov = select_one(comparison, "night_day_comparison.csv", kpi_id=4, dimension_value="night")
    day_aov = select_one(comparison, "night_day_comparison.csv", kpi_id=4, dimension_value="day")

    city_rows = cities.loc[cities.record_type.eq("city_result") & cities.kpi_id.eq(7)].copy()
    if len(city_rows) != 4 or set(city_rows.dimension_value) != {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}:
        raise DashboardDataError("city_performance.csv must contain KPI 7 results for the four approved cities.")
    city_gmv = cities.loc[cities.record_type.eq("city_result") & cities.kpi_id.eq(2)].copy()
    if len(city_gmv) != 4 or set(city_gmv.dimension_value) != set(city_rows.dimension_value):
        raise DashboardDataError("city_performance.csv must contain KPI 2 net-GMV rows for the same four approved cities.")
    city_gmv["result"] = numeric_series(city_gmv, "result", "city_performance.csv")
    weakest = select_one(cities, "city_performance.csv", record_type="ranking_summary", kpi_id=7, dimension="most_negative_city")
    weakest_city = str(weakest.dimension_value)
    city_values = numeric_series(city_rows, "result", "city_performance.csv")
    if weakest_city != str(city_rows.loc[city_values.idxmin(), "dimension_value"]):
        raise DashboardDataError("Approved weakest-city summary does not match the lowest KPI 7 city row.")

    night_ontime = select_one(operations, "customer_operations.csv", kpi_id=5, dimension_value="night")
    day_ontime = select_one(operations, "customer_operations.csv", kpi_id=5, dimension_value="day")
    repeat = select_one(operations, "customer_operations.csv", kpi_id=8, dimension="overall", dimension_value="since launch")
    night_refund = select_one(operations, "customer_operations.csv", kpi_id=9, dimension_value="night")
    day_refund = select_one(operations, "customer_operations.csv", kpi_id=9, dimension_value="day")
    free, control, lift = get_experiment_rows(experiment)
    daily, store_stats = prepare_store_night_summary(store_summary, number(share, "numerator", "executive_kpis.csv"))
    dates = pd.to_datetime(store_summary.night_date, format="%Y-%m-%d", errors="coerce")
    if dates.isna().any():
        raise DashboardDataError("store_night_summary.csv contains an invalid night_date.")

    apply_dashboard_theme()
    if "zippto_active_page" not in st.session_state:
        st.session_state["zippto_active_page"] = "Executive Overview"
    pages = [
        ("Executive Overview", ":material/space_dashboard:"),
        ("Profitability & Cities", ":material/monitoring:"),
        ("Customer & Operations", ":material/support_agent:"),
        ("Experiment Analysis", ":material/science:"),
        ("Store-Night Utilization", ":material/storefront:"),
    ]
    with st.sidebar:
        with st.container(border=True):
            st.markdown(
                """
                <div class="zippto-brand" aria-label="ZIPTTO NIGHT OWL">
                  <svg class="zippto-mark" viewBox="0 0 52 52" role="img" aria-label="Minimal owl mark">
                    <path d="M8 10 20 17h12l12-7-2 24c-4 8-11 12-16 12S14 42 10 34L8 10Z" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linejoin="round"/>
                    <circle cx="19" cy="28" r="5.2" fill="none" stroke="currentColor" stroke-width="2.2"/>
                    <circle cx="33" cy="28" r="5.2" fill="none" stroke="currentColor" stroke-width="2.2"/>
                    <path d="m24 34 2 3 2-3" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
                  </svg>
                  <div><div class="zippto-word">ZIPTTO</div><div class="zippto-product">NIGHT OWL</div><div class="zippto-tagline">NIGHT OPERATIONS INTELLIGENCE</div></div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.markdown("<div class='nav-kicker'>WORKSPACE</div>", unsafe_allow_html=True)
            section = st.session_state["zippto_active_page"]
            for page, icon in pages:
                st.button(
                    page,
                    key=f"zippto_nav_{page.lower().replace(' ', '_').replace('&', 'and')}",
                    type="primary" if page == section else "secondary",
                    icon=icon,
                    use_container_width=True,
                    on_click=set_active_page,
                    args=(page,),
                )
            st.markdown(
                """<div class="zippto-footer"><strong>ZIPTTO NIGHT OWL</strong><br>
                NIGHT OPERATIONS INTELLIGENCE<br><span>28 Sep – 23 Nov 2026</span><br>VERSION 1.0</div>""",
                unsafe_allow_html=True,
            )

    page_descriptions = {
        "Executive Overview": "A business intelligence platform for understanding late-night delivery profitability, customer behaviour, operational performance, and store utilization.",
        "Profitability & Cities": "Contribution margin, city economics, and GMV context under the approved cost model.",
        "Customer & Operations": "Delivery performance, refund rates, and observed night repeat behaviour.",
        "Experiment Analysis": "Observed night order rates by assigned group, with timing limitations kept in view.",
        "Store-Night Utilization": "Daily night orders, enabled store-night coverage, and fixed-cost context.",
    }
    page_modules = {
        "Executive Overview": ("COMMAND VIEW", "#42E6D0"),
        "Profitability & Cities": ("FINANCIAL INTELLIGENCE", "#FF7C85"),
        "Customer & Operations": ("SERVICE INTELLIGENCE", "#55C9F0"),
        "Experiment Analysis": ("EXPERIMENT WORKSPACE", "#1FAEAA"),
        "Store-Night Utilization": ("NIGHT OPERATIONS", "#42E6D0"),
    }
    module_name, module_accent = page_modules[section]
    with st.container(border=True):
        hero_content, hero_art = st.columns([1, .28], gap="small", vertical_alignment="center")
        with hero_content:
            st.markdown(
                f'<div class="night-hero-overline" style="--page-accent:{module_accent}"><span class="night-signal"></span> ZIPTTO NIGHT OWL <span>·</span> {module_name}</div>',
                unsafe_allow_html=True,
            )
            st.title(section)
            st.caption(page_descriptions[section])
            st.markdown(
                f'<div class="night-hero-meta"><span>REPORTING WINDOW</span><strong>28 Sep – 23 Nov 2026</strong><span>·</span><span>Coverage: {dates.min():%d %b %Y}–{dates.max():%d %b %Y} · IST</span></div>',
                unsafe_allow_html=True,
            )
        with hero_art:
            st.markdown(
                f"""
                <div class="night-hero-art" style="--page-accent:{module_accent}" role="img" aria-label="Abstract moonlit owl orbit motif">
                  <svg viewBox="0 0 240 200" aria-hidden="true">
                    <defs>
                      <radialGradient id="owlMoonGlow"><stop offset="0" stop-color="currentColor" stop-opacity=".16"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></radialGradient>
                    </defs>
                    <circle cx="126" cy="99" r="91" fill="url(#owlMoonGlow)"/>
                    <circle cx="126" cy="99" r="72" fill="none" stroke="currentColor" stroke-opacity=".17" stroke-width="1"/>
                    <ellipse cx="126" cy="99" rx="99" ry="43" transform="rotate(-24 126 99)" fill="none" stroke="currentColor" stroke-opacity=".25" stroke-width="1.2" stroke-dasharray="3 7"/>
                    <path d="M76 76 93 88h66l17-12-5 53c-7 20-22 31-45 31s-38-11-45-31l-5-53Z" fill="rgba(16,53,69,.72)" stroke="currentColor" stroke-opacity=".72" stroke-width="2" stroke-linejoin="round"/>
                    <path d="M83 83 77 61l27 17m66 5 6-22-27 17" fill="none" stroke="currentColor" stroke-opacity=".65" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
                    <circle cx="108" cy="111" r="13" fill="#07131E" fill-opacity=".55" stroke="currentColor" stroke-width="1.7"/>
                    <circle cx="144" cy="111" r="13" fill="#07131E" fill-opacity=".55" stroke="currentColor" stroke-width="1.7"/>
                    <circle cx="108" cy="111" r="3" fill="currentColor"/><circle cx="144" cy="111" r="3" fill="currentColor"/>
                    <path d="m121 123 5 7 5-7" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
                    <circle cx="43" cy="111" r="2" fill="currentColor" opacity=".75"/><circle cx="199" cy="47" r="1.6" fill="currentColor" opacity=".7"/><circle cx="191" cy="153" r="1.4" fill="currentColor" opacity=".55"/>
                  </svg>
                </div>
                """,
                unsafe_allow_html=True,
            )

    if section == "Executive Overview":
        st.markdown("### Executive overview")
        cards = [
            ("Night contribution margin / order", format_currency(number(night_cm, "result", "night_day_comparison.csv"), signed=True), "Approved contribution margin · INR/order"),
            ("Day contribution margin / order", format_currency(number(day_cm, "result", "night_day_comparison.csv"), signed=True), "Approved contribution margin · INR/order"),
            ("Night order share", format_percent(number(share, "result", "executive_kpis.csv")), f"{number(share, 'numerator', 'executive_kpis.csv'):,.0f} / {number(share, 'denominator', 'executive_kpis.csv'):,.0f} delivered orders"),
            ("Night average order value", format_currency(number(night_aov, "result", "night_day_comparison.csv")), "Delivered GMV · INR/order"),
            ("Day average order value", format_currency(number(day_aov, "result", "night_day_comparison.csv")), "Delivered GMV · INR/order"),
        ]
        render_metric_cards(cards)
        st.markdown("### Executive insight")
        with st.container(border=True):
            st.markdown(f"**Observed:** Night contribution margin is {format_currency(number(night_cm, 'result', 'night_day_comparison.csv'), signed=True)} per delivered order; day contribution margin is {format_currency(number(day_cm, 'result', 'night_day_comparison.csv'), signed=True)}. Night orders account for {format_percent(number(share, 'result', 'executive_kpis.csv'))} of since-launch delivered orders.")
            st.markdown(f"**City context:** {weakest_city} is the weakest city by night contribution margin per order. This ranking identifies an area to investigate; it does not establish the cause.")
        st.caption(f"Approved canonical delivered orders: {number(total_orders, 'result', 'executive_kpis.csv'):,.0f}.")
        left, right = st.columns(2, gap="medium")
        with left: st.altair_chart(make_profitability_chart(comparison), width="stretch")
        with right: st.altair_chart(make_city_chart(city_rows, weakest_city), width="stretch")
        with st.expander("Methodology and limitations"):
            st.markdown("- Night = 00:00–04:00 IST; day = 04:00–24:00 IST. Since launch begins 28 September 2026, inclusive.\n- Order metrics use canonical, non-test delivered orders unless the KPI definition says otherwise.\n- Contribution margin uses the approved revenue and cost model; it is not full-company net profit, and KPI 6 is not refund-inclusive.\n- Every enabled store-night row is included, including zero-order rows.\n- Refunds are tracked separately and attributed by parent-order period.\n- Experiment assignment timestamps have date-only precision; within-day sequence is unknown. The observed group difference must not be described as causal.\n- City allocation does not establish avoidable cost or that a city causes overall losses.")

    elif section == "Profitability & Cities":
        st.markdown("### Profitability and city analysis")
        left, right = st.columns([1.05, .95], gap="large")
        with left:
            st.markdown("### Night versus day contribution margin")
            st.altair_chart(make_profitability_chart(comparison), width="stretch")
        with right:
            rows = []
            for label, row in (("Night", night_cm), ("Day", day_cm)):
                rows.append({"Period": label, "CM/order (₹)": format_currency(number(row, "result", "night_day_comparison.csv"), signed=True), "Contribution (₹)": format_currency(number(row, "numerator", "night_day_comparison.csv"), signed=True), "Delivered orders": f"{number(row, 'denominator', 'night_day_comparison.csv'):,.0f}"})
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.info("Night operations have negative contribution margin per delivered order under the approved cost model. This is contribution margin, not full-company net profit.")
        st.markdown("### City night contribution margin")
        st.caption(f"Sorted from lowest to highest · {weakest_city} is highlighted using the approved ranking summary.")
        st.altair_chart(make_city_chart(city_rows, weakest_city), width="stretch")
        city_sorted = city_rows.assign(result=city_values).sort_values("result")
        st.dataframe(pd.DataFrame({"City": city_sorted.dimension_value.tolist(), "Night CM/order (₹)": [format_currency(x, signed=True) for x in city_sorted.result], "Night delivered orders": [f"{x:,.0f}" for x in numeric_series(city_sorted, "denominator", "city_performance.csv")]}), hide_index=True, width="stretch")
        st.markdown("### City net GMV context")
        st.altair_chart(make_city_gmv_chart(city_gmv), width="stretch")
        st.dataframe(pd.DataFrame({"City": city_gmv.sort_values("result", ascending=False).dimension_value.tolist(), "Net GMV (₹)": [format_currency(x) for x in city_gmv.sort_values("result", ascending=False).result]}), hide_index=True, width="stretch")
        st.caption("Net GMV is business-volume context; it is not contribution profit.")
        st.markdown("### Approved contribution cost model")
        cost_left, cost_right = st.columns(2, gap="small")
        for column, entries in ((cost_left, [("Revenue component", "22% × (GMV − discount) + delivery fee"), ("Rider cost", "Delivery-hour rate from the approved 24-hour rider cost sheet.")]), (cost_right, [("Per-order packaging", "₹7 per delivered order"), ("Night fixed store cost", "₹2,300 per enabled store per night, including enabled store-nights with zero orders.")])):
            with column:
                for title, text in entries:
                    with st.container(border=True): st.markdown(f"**{title}**\n\n{text}")
        st.caption("Day contribution does not include the night store fixed cost.")

    elif section == "Customer & Operations":
        st.markdown("### Customer and operational analysis")
        st.caption("These indicators add customer and service context; they do not replace the profitability result.")
        cards = []
        for label, row, context in (("Night on-time delivery", night_ontime, "On-time / eligible delivered orders"), ("Day on-time delivery", day_ontime, "On-time / eligible delivered orders"), ("Night repeat rate", repeat, "Customers with 2+ night orders / customers with 1+"), ("Night refund rate", night_refund, "Associated refund GMV / delivered-order GMV"), ("Day refund rate", day_refund, "Associated refund GMV / delivered-order GMV")):
            numerator, denominator = number(row, "numerator", "customer_operations.csv"), number(row, "denominator", "customer_operations.csv")
            detail = f"{context}: {numerator:,.0f} / {denominator:,.0f}"
            if "refund" in label.lower(): detail = f"{context}: {format_currency(numerator)} / {format_currency(denominator)}"
            cards.append((label, format_percent(number(row, "result", "customer_operations.csv")), detail))
        render_metric_cards(cards)
        left, right = st.columns(2, gap="large")
        with left: st.altair_chart(make_period_rate_chart(operations, 5, "On-time delivery rate by period", "customer_operations.csv", "#2DD4BF"), width="stretch")
        with right: st.altair_chart(make_period_rate_chart(operations, 9, "Refund rate by parent-order period", "customer_operations.csv", "#60A5FA"), width="stretch")
        st.info("Refunds are attributed to the night/day period of their parent delivered order, as defined by the approved methodology. KPI 6 contribution margin is not refund-inclusive; refund rates are shown separately.")
        st.caption(f"Observed: night on-time delivery ({format_percent(number(night_ontime, 'result', 'customer_operations.csv'))}) is higher than day ({format_percent(number(day_ontime, 'result', 'customer_operations.csv'))}); night repeat rate is {format_percent(number(repeat, 'result', 'customer_operations.csv'))}; night refunds ({format_percent(number(night_refund, 'result', 'customer_operations.csv'))}) exceed day refunds ({format_percent(number(day_refund, 'result', 'customer_operations.csv'))}). Night CM/order remains {format_currency(number(night_cm, 'result', 'night_day_comparison.csv'), signed=True)}. These observations do not prove loyalty or explain the profitability difference.")

    elif section == "Experiment Analysis":
        st.markdown("### Experiment analysis")
        st.caption("Night delivered orders per assigned user; every assigned user remains in the denominator, including users with zero qualifying orders.")
        render_metric_cards([("Free-delivery assigned users", f"{number(free, 'denominator', 'experiment_summary.csv'):,.0f}", "Assigned customers in experiment group"), ("Free-delivery night orders", f"{number(free, 'numerator', 'experiment_summary.csv'):,.0f}", "Canonical since-launch night orders"), ("Control assigned users", f"{number(control, 'denominator', 'experiment_summary.csv'):,.0f}", "Assigned customers in control group"), ("Control night orders", f"{number(control, 'numerator', 'experiment_summary.csv'):,.0f}", "Canonical since-launch night orders"), ("Observed relative lift", format_percent(number(lift, "result", "experiment_summary.csv")), "Observed group-rate difference; not a causal estimate")])
        left, right = st.columns([1.05, .95], gap="large")
        with left: st.altair_chart(make_experiment_chart(free, control), width="stretch")
        with right:
            st.dataframe(pd.DataFrame([{"Group": "Free delivery", "Assigned users": f"{number(free, 'denominator', 'experiment_summary.csv'):,.0f}", "Night orders": f"{number(free, 'numerator', 'experiment_summary.csv'):,.0f}", "Orders / assigned user": f"{number(free, 'result', 'experiment_summary.csv'):.6f}"}, {"Group": "Control", "Assigned users": f"{number(control, 'denominator', 'experiment_summary.csv'):,.0f}", "Night orders": f"{number(control, 'numerator', 'experiment_summary.csv'):,.0f}", "Orders / assigned user": f"{number(control, 'result', 'experiment_summary.csv'):.6f}"}]), hide_index=True, width="stretch")
        st.warning("Timing limitation: all 42,000 assignments have date-only assigned_at values of 2026-09-28, with no assignment time or timezone. Assignment and order sequence on launch day is unknown. The observed difference is not a causal effect.")

    else:
        st.markdown("### Store-night utilization")
        st.caption("Daily aggregate view. No store-level or customer-level records are displayed.")
        render_metric_cards([("Total store-night records", f"{store_stats['store_nights']:,}", "57 dates × enabled stores"), ("Total fixed night cost", format_currency(store_stats["fixed_cost"]), "All enabled store-night rows"), ("Zero-order store-night records", f"{store_stats['zero_order_nights']:,}", "All observed on 23 November 2026")])
        st.altair_chart(make_store_night_chart(daily), width="stretch", theme=None)
        st.markdown("### Daily detail")
        st.caption("All 16 zero-order rows occur on 2026-11-23. This is one observed date, not evidence of a recurring trend.")
        table = pd.DataFrame({"Night date": daily.night_date, "Enabled store-night records": [f"{x:,.0f}" for x in daily.enabled_store_nights], "Delivered night orders": [f"{x:,.0f}" for x in daily.night_delivered_orders], "Night fixed cost (₹)": [format_currency(x) for x in daily.fixed_store_night_cost_inr], "Zero-order store-night records": [f"{x:,.0f}" for x in daily.zero_order_store_nights]})
        def shade_zero_order_rows(row):
            color = "background-color:#30222B;color:#FFD6DC;font-weight:600" if row["Zero-order store-night records"] != "0" else ""
            return [color] * len(row)
        st.dataframe(table.style.apply(shade_zero_order_rows, axis=1), hide_index=True, width="stretch", height=470)
        st.info("Fixed store-night costs remain included in approved night contribution margin even when a store-night has zero orders. Those fixed charges are distinct from variable order-level costs.")

    st.caption("Source: approved Phase 4.1 aggregate exports. No customer, order, rider, refund-transaction, or store-level records are shown.")
def main():
    st.set_page_config(page_title="ZIPTTO NIGHT OWL", page_icon="🌙", layout="wide")
    try:
        data = load_dashboard_data()
        render_dashboard(data)
    except DashboardDataError as error:
        st.error(f"Dashboard data validation failed: {error}")
        st.stop()


if __name__ == "__main__":
    main()
