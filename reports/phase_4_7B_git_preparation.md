# Phase 4.7B — Local Git Preparation

**Project:** Zippto Night Owl
**Date:** 26 December 2026
**Scope:** Initialize a local repository, stage a conservative source/documentation set, and verify the index. No commit, push, GitHub repository, or deployment was created.

## Git and identity

- Git version: `git version 2.56.1.windows.2`.
- Repository: initialized with `git init`; `.git` is now present.
- Identity: **not configured**. Neither `user.name` nor `user.email` was found in local or global Git configuration. No configuration was changed. Configure both manually before making a commit.
- Git reports that the workspace owner differs from the current Windows account. Git operations used a per-command `-c safe.directory=C:/Users/ADMIN/Downloads/zippto-night-owl` override. No global safe-directory exception was added.
- No commit has been made.

## Staged files

The index contains the following **36 files**. The new Phase 4.7B report is staged along with the reviewed initial set.

```text
.gitignore
.streamlit/config.toml
README.md
dashboard/app.py
dashboard/requirements.txt
reports/business_insights.md
reports/cfo_memo.md
reports/dashboard_requirements.md
reports/decision_recommendation.md
reports/kpi_methodology.md
reports/phase_4_7A_github_readiness.md
reports/phase_4_7B_git_preparation.md
requirements.txt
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
```

The exact staged list was checked with `git diff --cached --name-only`. Every staged path is source code, SQL, dependency/configuration, README, or selected narrative documentation. No binary or file larger than 5 MiB is staged.

## Excluded files and reasons

### Data and dashboard exports

- `data/raw/**`: original ZIP and extracted source data; excluded by `.gitignore` because redistribution permission has not been established.
- `data/processed/**`: processed datasets, analytical outputs, and SQLite database; excluded from this initial stage.
- These six required dashboard CSVs remain available locally and are **not staged**: `dashboard/data/city_performance.csv`, `customer_operations.csv`, `executive_kpis.csv`, `experiment_summary.csv`, `night_day_comparison.csv`, and `store_night_summary.csv`. They remain visible as untracked dashboard data. Keep them out until privacy and redistribution permission are explicitly resolved.

### Identifier-bearing reports

All five requested report exclusions were verified with `git check-ignore -v`:

- `reports/city_mismatch_samples.csv`
- `reports/duplicate_order_samples.csv`
- `reports/refund_investigation_samples.csv`
- `reports/repeated_order_business_field_samples.csv`
- `reports/data_quality_issues.csv`

They are ignored due to possible row-level order, customer, store, or rider identifiers.

### Other exclusions

- `scripts/validate_data_quality.py` was not staged because its source contains a documented test-customer reference identifier. This is not a credential or evidence of a real person, but the script is omitted to keep the first stage free of row-level identifier literals.
- Other reports, profile/summary CSVs, and files not in the explicit staged allowlist remain unstaged. The six dashboard CSVs are the only files under `dashboard/data/`; none are staged.
- `.env`/`.env.*`, `.streamlit/secrets.toml`, key/credential files, virtual environments, caches, temporary files, and generated database/archive formats are excluded by the reviewed `.gitignore` patterns. No matching credential files were found in the project scan.

## Ignore-rule verification

`git check-ignore -v` confirmed representative raw order data, the processed SQLite database, the source ZIP, `.venv/`, `.env`, `.streamlit/secrets.toml`, and each of the five report CSVs are ignored. The ignore rules also cover `*.db`, `*.sqlite`, `*.sqlite3`, `*.zip`, Python caches, common tool caches, and temporary/log files.

Each of the six `dashboard/data/*.csv` paths was separately checked and is **not ignored**. This keeps the local files available to Streamlit while allowing the initial stage allowlist to leave them out.

## Sensitive-data scan

Scanned the proposed source, SQL, configuration, and selected narrative documentation without printing matched values:

- API-key/secret/password/token assignments, common cloud/GitHub key patterns, and private-key blocks: **0 matches**.
- Email addresses and phone-number patterns: **0 matches**.
- Numeric order/customer/store/rider record-ID patterns and UUIDs: **0 matches in the staged candidate set**.
- The validator script listed above was omitted after a test-only customer-reference literal was detected there.
- A broad identifier-word scan also matched code/schema terms such as order field names; these are labels, not row values.
- No candidate file exceeded 5 MiB. No sensitive values or row-level identifiers are reproduced in this report.

This scan is a targeted source/documentation check, not a guarantee about any files outside the staged allowlist. Raw/processed data and the dashboard CSVs were not scanned or staged.

## Status checks

`git status --short` was run after staging. Its staged paths match the 36-file list above. Remaining untracked items include `dashboard/data/`, the excluded validation script, and other reports/artifacts not selected for the allowlist.

`git status --ignored --short` was also run. It showed the data tree and all five identifier-bearing reports as ignored. The dashboard data directory appeared as untracked rather than ignored, confirming local availability while remaining outside the index.

`git diff --cached --check` returned whitespace findings in the existing approved `dashboard/app.py`, `reports/kpi_methodology.md`, and `reports/phase_4_7A_github_readiness.md` (one trailing-space line and/or extra blank line at EOF). These files were left unchanged; the new Phase 4.7B report has no such finding. No staged binary files were reported.

## Blockers and first-commit readiness

The staged set is prepared for review, but the repository is **not ready for a first commit yet** because Git identity is missing. Configure `user.name` and `user.email` manually; this audit did not change either value. Review the exact staged list and decide whether the six dashboard CSVs can ever be redistributed under the dataset terms before any GitHub push or deployment. Dataset permission and aggregate-export privacy remain unresolved; no data was staged to bypass those restrictions.

The next safe step is user review of the staged list and manual Git identity configuration. This phase stops before commit or push.
