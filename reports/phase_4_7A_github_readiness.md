# Phase 4.7A — GitHub and Deployment Readiness Audit

**Project:** Zippto Night Owl
**Audit date:** 26 December 2026
**Scope:** Git/environment inspection, documentation and ignore-rule preparation, runtime dependency review, dataset permission review, and local dashboard validation. No Git repository was initialized and nothing was staged, committed, pushed, or publicly deployed.

## Status summary

| Check | Status | Evidence |
|---|---|---|
| Git executable available | **BLOCKED** | PowerShell did not resolve `git`; `git --version` cannot run. The evidence cannot distinguish an absent installation from an executable missing from PATH. |
| Existing Git repository | **PASS** | No project `.git` directory exists. Git status, tracking, ignored-file enumeration, and repository-local configuration are therefore not applicable. |
| Global Git configuration unchanged | **PASS** | No Git configuration command was run and no global setting was changed. |
| README refreshed | **PASS** | `README.md` now describes the completed project, approved findings and methodology, dashboard, setup, structure, and caveats. |
| Dashboard runtime files and relative paths | **PASS** | `dashboard/app.py` resolves the project root from its own location and loads all six CSVs from `dashboard/data/`; all six files are present. |
| Dashboard dependency manifest | **PASS** | The app imports Streamlit, Pandas, and Altair; these are all present in `dashboard/requirements.txt`. |
| Sensitive and large-file ignore rules | **PASS** | `.gitignore` preserves raw/processed dataset exclusions and now also excludes SQLite files, ZIP archives, caches, secrets, and the five identifier-bearing report CSVs listed below. |
| Source dataset redistribution permission | **BLOCKED** | `data/raw/source_files/README.md` identifies the dataset package but states no license or explicit redistribution permission. No permission was inferred. |
| Six aggregate dashboard CSV redistribution/privacy review | **BLOCKED** | Required runtime files are present and untouched, but permission and privacy review for GitHub/public deployment is still required. |
| Five dashboard routes | **PASS** | Streamlit AppTest selected all five routes; each rendered its expected title with zero exceptions. |
| Dashboard KPI export reconciliation | **PASS** | All 27 exported result rows across the five KPI exports matched approved `kpi_results.csv` rows by KPI/name/dimensions/unit and numeric fields (tolerance `1e-8`). The repeated KPI 4 and 6 rows in overview and comparison exports are intentional. |
| Aggregate CSV integrity | **PASS** | All six SHA-256 hashes match the approved Phase 4.6C evidence. |
| Local HTTP health and app root | **PASS** | A temporary localhost run returned HTTP 200 from `/_stcore/health` and `/`; the server was stopped after the check. |
| Public publishing readiness | **BLOCKED** | Dataset rights and dashboard aggregate redistribution/privacy review remain unresolved; Git is also unavailable in PATH. |

## Git availability and environment

`Get-Command git` returned no executable, and `git --version` was consequently unavailable. No `.git` directory is present at the project root. This is an environment/PATH finding, not evidence that Git is absent from the machine entirely. No installation was attempted. Since there is no repository, `git status`, tracked-file listings, ignored-file listings, and repository configuration could not be inspected. No global Git settings were read or changed.

## Dashboard runtime and deployment dependencies

The local command is:

```powershell
streamlit run dashboard/app.py
```

The app uses `Path(__file__).resolve().parents[1]` and reads these six runtime files using a path rooted at the project:

| Required file | Present | SHA-256 |
|---|---:|---|
| `dashboard/data/city_performance.csv` | Yes | `909ffda243a67523c81dd81def61b996884430555a6675177c3abf82ec4065c7` |
| `dashboard/data/customer_operations.csv` | Yes | `8485ec3ad0f75d70655d29f7523110f2d82eeeadd86fe918c59b12ab38ff5ec2` |
| `dashboard/data/executive_kpis.csv` | Yes | `2036ce41d20503df34fe45243b58e0a0a51e00cac0323d67403df0ceb3462100` |
| `dashboard/data/experiment_summary.csv` | Yes | `a184be775cca05dccde45eace900600be80bc3496aa2ded9df0867646e5c44d9` |
| `dashboard/data/night_day_comparison.csv` | Yes | `9f104801f622d4374349a24fbe11d32f9ad0fafc9ac664ee70b6027defda0f39` |
| `dashboard/data/store_night_summary.csv` | Yes | `9a82895bb3a52ddb5c1f8e1fa68a24771b2ed87f707b02e00ca969f135ed13d5` |

The app imports Streamlit, Pandas, and Altair. These dependencies are already declared in `dashboard/requirements.txt`; no dependency changes were needed. The root `requirements.txt` currently declares Pandas for project data scripts. For Streamlit Community Cloud, keep `dashboard/requirements.txt` alongside the `dashboard/app.py` entry point and select that app entry point. Streamlit documents that a dependency file beside an app entry point takes precedence over a root manifest and recommends one dependency file for the app: [Streamlit app dependencies](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/app-dependencies). The root manifest remains useful for the broader project workflow; do not combine it with the dashboard manifest for deployment.

The dashboard requirements are currently unpinned (`streamlit`, `pandas`, `altair`). That matches the existing working setup and was not changed in this audit. It leaves dependency resolution open to future package releases; record the tested Python/runtime versions and consider adding compatible bounds in a separate, validated maintenance change before a production deployment.

The app does **not** read `data/processed/zippto_analytics.db` or the large processed order CSVs directly. They are not runtime dependencies of `streamlit run dashboard/app.py`.

## Large data and artifact handling

The existing ignore rules exclude `data/raw/*` and `data/processed/*`. Those directories include source files and reproducible/approved analytical intermediates such as the SQLite database; exclusion does not mean the artifacts are unnecessary to the broader analysis workflow. The ZIP is under `data/raw/` and is excluded by the directory rule. `.gitignore` also now excludes `*.db`, `*.sqlite`, `*.sqlite3`, and `*.zip` regardless of location.

The six small aggregate CSVs are different: the dashboard requires them at runtime, and they are intentionally not ignored. They must stay in place and were not modified. Do not add them to a public repository or deploy them publicly until both redistribution permission and privacy have been reviewed.

## Sensitive-file audit

The project tree was checked for common `.env`, credential/key filename patterns, Python environments, cache directories, and temporary/log artifacts. No matching credential or environment files were found in the checked project files. A text scan of source/configuration did not identify obvious credential assignment or bearer-token patterns. This is a filename and source/configuration scan; it is not a guarantee that arbitrary data contents contain no personal or sensitive information. No secret values or row-level identifiers are included in this report.

The following report CSVs are excluded because they can contain order, customer, store, rider, or sampled row identifiers:

- `reports/city_mismatch_samples.csv`
- `reports/duplicate_order_samples.csv`
- `reports/refund_investigation_samples.csv`
- `reports/repeated_order_business_field_samples.csv`
- `reports/data_quality_issues.csv`

Other row-level files under `data/raw/` and `data/processed/` are excluded by the directory rules. The new ignore patterns are preventative; no files were deleted or moved.

## Dataset license and redistribution status

The source README says “India AI Open, Round 2, Data Analyst (Build)” and describes the contents. It does not state a license, grant, or redistribution permission. Project documentation also calls for rights review. Therefore:

- Original ZIP and extracted source data: **BLOCKED for public publishing**.
- Raw and processed data in GitHub, including a private repository: **do not include without explicit authorization**. Private visibility does not grant redistribution rights.
- Six derived aggregate dashboard CSVs: **BLOCKED pending explicit permission and privacy review**. Their aggregate shape does not itself establish permission.
- Public deployment: **BLOCKED** until these rights and privacy questions are resolved.

## Recommended GitHub inclusion set

This is a proposed, reviewable code-and-documentation set, not a staging action. Before the first push, inspect the final Git status and scan each candidate. Include these exact files:

```text
README.md
.gitignore
requirements.txt
.streamlit/config.toml
dashboard/app.py
dashboard/requirements.txt
scripts/build_analysis_dataset.py
scripts/build_dashboard_data.py
scripts/build_sql_database.py
scripts/calculate_kpis.py
scripts/clean_data.py
scripts/investigate_city_consistency.py
scripts/investigate_duplicates.py
scripts/investigate_order_status.py
scripts/investigate_repeated_order_business_fields.py
scripts/profile_dataset.py
scripts/validate_data_quality.py
scripts/validate_sql_results.py
sql/01_total_delivered_orders.sql
sql/02_city_wise_net_gmv.sql
sql/03_night_order_share.sql
sql/04_night_vs_day_aov.sql
sql/05_on_time_delivery_rate.sql
sql/06_night_vs_day_contribution_margin.sql
sql/07_city_wise_night_contribution_margin.sql
sql/08_night_customer_repeat_rate.sql
sql/09_night_vs_day_refund_rate.sql
sql/10_exact_duplicate_rows_removed.sql
sql/11_utc_timestamp_rows.sql
sql/12_experiment_free_delivery_impact.sql
reports/dashboard_requirements.md
reports/kpi_methodology.md
reports/business_insights.md
reports/cfo_memo.md
reports/decision_recommendation.md
reports/phase_4_7A_github_readiness.md
```

This list is a candidate backup set only. It excludes audit/sample reports unless separately reviewed; some reports can contain row-level examples, and a Markdown extension is not a privacy guarantee. `src/`, `notebooks/`, and `tests/` currently have no files to include. The six `dashboard/data/*.csv` files are required for a runnable dashboard clone but remain excluded from the proposed first push until the permission/privacy block is cleared. If authorization is denied, the app cannot be a self-contained public deployment using these files; choose an authorized access mechanism before deployment.

## Exact exclusions

Keep these out of the proposed public GitHub backup:

```text
data/raw/**
data/processed/**
dashboard/data/*.csv                         # until redistribution/privacy review passes
reports/city_mismatch_samples.csv
reports/duplicate_order_samples.csv
reports/refund_investigation_samples.csv
reports/repeated_order_business_field_samples.csv
reports/data_quality_issues.csv
.env and .env.* (except a deliberately safe .env.example)
.streamlit/secrets.toml
*.pem, *.key, secrets.*
*.db, *.sqlite, *.sqlite3, *.zip
.venv/**, venv/**, env/**
__pycache__/**, *.py[cod], .pytest_cache/**, .mypy_cache/**, .ruff_cache/**, .cache/**
*.tmp, *.temp, *.log
```

The `.gitignore` currently covers these classes. Since Git is unavailable, actual ignore behavior could not be demonstrated with `git check-ignore`; review it again after Git becomes available and before staging.

## Remaining actions before the first push

1. Install Git or make the existing `git.exe` discoverable in this PowerShell PATH; then verify `git --version` and inspect configuration without changing global settings.
2. Obtain and document explicit redistribution terms for the original dataset and the six derived dashboard files. Complete a privacy review for the aggregate exports and any reports proposed for inclusion.
3. Decide whether the first repository is code/documentation-only or whether an authorized dashboard data delivery method is available. Do not force-add currently ignored data.
4. After Git is available, initialize only when explicitly authorized, inspect `git status`, `git check-ignore`, and the complete candidate diff/list, and verify no secrets or row-level identifiers are included before staging.
5. For any deployment, select `dashboard/app.py` and use `dashboard/requirements.txt`; keep deployment blocked until data access and privacy are approved.

## Validation details

- AppTest: **5/5 pages passed**, zero exceptions: Executive Overview, Profitability & Cities, Customer & Operations, Experiment Analysis, and Store-Night Utilization.
- KPI export reconciliation: **27/27 exported result rows passed** against `data/processed/kpi_results.csv`; exact KPI ID/name/dimension/value/unit and numerical numerator/denominator/result checks with absolute tolerance `1e-8`.
- Aggregate integrity: **6/6 hashes matched** the approved Phase 4.6C hash evidence (listed above).
- Protected-file integrity: **92/92 existing files** in the prior approved hash set, excluding the two authorized documentation/ignore files (`README.md` and `.gitignore`), matched their previous hashes. This set includes original/processed datasets, analytical scripts, SQL, approved KPI output, and existing reports.
- Local HTTP: Streamlit server started at `127.0.0.1:8765`; health and root requests each returned **200**. Server stopped after the test.
- Existing automated tests: `tests/` has no test files. AppTest was run as the relevant dashboard regression check.
- Browser visual review was not part of this audit. The Phase 4.6C report already records browser visual QA as pending.

**Final recommendation:** the code and documentation candidate set is suitable for a later private-backup review, but do not make the first push or a public deployment yet. Git is unavailable in PATH, and public publication remains **BLOCKED** until dataset redistribution and dashboard-export privacy/permission questions are answered.
