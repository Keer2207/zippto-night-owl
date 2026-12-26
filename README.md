# ZIPTTO NIGHT OWL

## Are late-night orders making or losing money?

Zippto Night Owl is an end-to-end data analytics project that evaluates the economics and operating signals of a food-delivery service during late-night hours. It includes a reproducible profiling and cleaning workflow, documented KPI methodology, Python and SQL analysis, and a five-page Streamlit dashboard for executive review.

## Business problem

Late-night ordering may bring customer activity while carrying different delivery and store costs. The project compares night and day contribution margin, studies city-level economics and customer/operational indicators, and reviews an assigned free-delivery experiment without overstating what its timing data can prove.

## Approved methodology

- **Night:** 00:00 through 03:59 IST (00:00 inclusive to 04:00 exclusive).
- **Day:** 04:00 through 23:59 IST.
- **Contribution margin:** for each delivered order, revenue is `22% × (GMV − discount) + delivery fee`. Rider cost is selected by delivery hour and packaging costs ₹7 per delivered order. Night margin also includes ₹2,300 per enabled store per calendar night, including enabled store-night rows with zero orders. Day margin does not include this night store fixed cost.
- The reported contribution margin is calculated under the approved cost model; it is not a claim about company-wide net profit. Refunds are reported separately under the approved refund KPI and are not included in contribution margin.
- All order periods use normalized IST timestamps. Orders created on or after the inclusive launch date, 28 September 2026, are included in since-launch measures as defined by each KPI.
- The free-delivery comparison uses all 42,000 assigned customers in the group denominators. Assignment dates are recorded only as 28 September 2026, without a time or timezone. The observed difference therefore does not establish causal impact, including for launch-day order sequencing.

The complete definitions, populations, formulas, and edge cases are in [`reports/kpi_methodology.md`](reports/kpi_methodology.md). The approved results and their limitations are discussed in [`reports/business_insights.md`](reports/business_insights.md) and [`reports/cfo_memo.md`](reports/cfo_memo.md).

## Key approved findings

- Night contribution margin per delivered order: **−₹22.78**; day: **+₹97.17**.
- Night orders are **16.89%** of since-launch delivered orders. Night AOV is **₹475.08**, compared with **₹575.30** during the day.
- Night contribution margin per delivered order is negative in all four cities: Bengaluru **−₹2.68**, Mumbai **−₹10.43**, Gurugram **−₹52.41**, and Hyderabad **−₹53.96**.
- Night on-time delivery is **80.31%**, versus **66.58%** by day. Night repeat rate is **85.72%**.
- Night refund rate is **2.73%**, versus **1.83%** by day.
- Night orders per assigned user are **0.746706** in free delivery and **0.650129** in control, an observed **14.85%** lift. This is an association in the available analysis, not a causal estimate.

Values above are rounded for display from the approved KPI outputs. Interpretations and limitations are documented in the reports linked above.

## Dashboard

The Streamlit dashboard has five sections:

1. Executive Overview
2. Profitability & Cities
3. Customer & Operations
4. Experiment Analysis
5. Store-Night Utilization

The app reads six approved aggregate CSVs from `dashboard/data/` using paths relative to the project. It does not need the large SQLite database or processed order-level CSVs at runtime.

## Technology

- Python, Pandas
- Streamlit and Altair
- SQLite and SQL
- PowerShell-compatible setup and run commands

## Project structure

```text
dashboard/       Streamlit app, dashboard dependencies, and six aggregate runtime CSVs
data/raw/        Original input package and extracted source files (kept out of Git by default)
data/processed/  Reproducible analytical outputs (kept out of Git by default)
notebooks/       Project notebooks
reports/         Methodology, audits, findings, and decision documents
scripts/         Profiling, investigation, cleaning, validation, and analysis scripts
sql/             Reviewed analytical SQL queries
src/             Project source folder
tests/            Project test folder
```

## Setup and run

From the project root in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r dashboard/requirements.txt
streamlit run dashboard/app.py
```

The app entry point is `dashboard/app.py`. Its six required input files must be present in `dashboard/data/`. The root `requirements.txt` contains the project’s base Pandas dependency for data-workflow scripts; `dashboard/requirements.txt` declares the dashboard runtime dependencies and is the recommended manifest for a Streamlit deployment whose entry point is inside `dashboard/`.

## Data access and publishing status

The extracted dataset documentation identifies the package as “India AI Open, Round 2, Data Analyst (Build)” but does not state a license or explicit redistribution permission. Permission to redistribute the source dataset and derived dashboard exports has not been established. Do not publish those files or deploy a public copy until the applicable rights and privacy review is complete. Raw and processed datasets are excluded by `.gitignore`; the aggregate dashboard CSVs are required by the app and need separate review before GitHub publication.

The dashboard and reports are analytical artifacts, not permission to redistribute the input dataset. A private repository also does not itself grant redistribution rights.