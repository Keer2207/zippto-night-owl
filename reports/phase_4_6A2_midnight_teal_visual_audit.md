# Phase 4.6A.2 – Midnight Teal Glass Visual Audit

## Scope and inspected project state

Applied the visual-only “Midnight Teal Glass” direction to the existing ZIPTTO NIGHT OWL Streamlit dashboard. Inspected `dashboard/app.py`, `dashboard/requirements.txt`, all six dashboard CSV schemas, the Phase 4.6A.1 brand audit, and existing dashboard structure.

The brief’s referenced file `reports/phase_4_6A_brand_identity_audit.md` was not present under that name. The prior audit available in the project is `reports/phase_4_6A1_brand_identity_audit.md`. No reference screenshot or other dashboard screenshot asset was available in the workspace, so the supplied palette and written visual direction were used as the design guide.

The six approved CSV schemas remained:

| File | Rows × columns |
| --- | ---: |
| `executive_kpis.csv` | 7 × 10 |
| `city_performance.csv` | 9 × 10 |
| `night_day_comparison.csv` | 4 × 9 |
| `customer_operations.csv` | 5 × 9 |
| `experiment_summary.csv` | 3 × 13 |
| `store_night_summary.csv` | 57 × 5 |

## Design system

The application now uses the requested midnight palette consistently:

| Purpose | Colour |
| --- | --- |
| Main background | `#07131E` |
| Secondary background | `#0A1C29` |
| Sidebar background | `#0D2635` |
| Main glass panel | `rgba(18, 65, 77, 0.55)` |
| Secondary glass panel | `rgba(16, 53, 69, 0.65)` |
| Elevated KPI card | `rgba(21, 73, 83, 0.72)` |
| Primary turquoise | `#42E6D0` |
| Secondary cyan | `#55C9F0` |
| Soft teal | `#1FAEAA` |
| Positive | `#40D6A1` |
| Negative | `#FF7C85` |
| Primary text | `#F1FAFC` |
| Secondary text | `#A7C1CC` |
| Muted text | `#7794A2` |

The page background has restrained teal/cyan ambient light over a midnight gradient. Glass panels use translucent fills, thin cyan borders, rounded corners, a soft shadow, and a light blur. No starfield, external image URLs, extra packages, JavaScript, or decorative profile/system metrics were added.

## Sidebar, brand, and header

- Placed the sidebar brand, navigation, and footer in one rounded glass panel with a subtle cyan border.
- Added a lightweight inline geometric owl SVG, ZIPTTO wordmark, NIGHT OWL product name, and “NIGHT OPERATIONS INTELLIGENCE” tagline.
- Replaced the radio list with five Streamlit navigation buttons using built-in Material icons. The active button receives a turquoise glass fill, border, glow, and small indicator. Inactive buttons stay quieter and gain a restrained hover state.
- Added the requested footer text: ZIPTTO NIGHT OWL, NIGHT OPERATIONS INTELLIGENCE, reporting period 28 Sep–23 Nov 2026, and version 1.0.
- Added a glass main header on every page with the current page name, concise page description, brand indicator, and reporting coverage. The Executive Overview retains the full supporting product description.
- Added root `.streamlit/config.toml` so Streamlit’s native controls and dataframe surfaces use a matching dark theme and turquoise primary color.

## KPI cards, charts, tables, and page treatment

- KPI cards use elevated translucent surfaces, larger values, clear labels, rounded cyan borders, and subtle depth. Existing signs and displayed values remain unchanged.
- Contribution-margin bars continue to distinguish negative and positive values with financial colors and retain the zero-reference line. City margin bars use a consistent negative palette and retain the weakest-city highlight.
- GMV bars use cyan and remain explicitly labeled as business-volume context. Rate, experiment, and store-night charts use the shared teal/cyan palette, readable light axes, and dark glass surfaces.
- Tables retain their existing values and formatting. Their containers use dark teal surfaces and light borders. Zero-order store-night rows keep their existing highlight.
- All five existing pages remain accessible: Executive Overview; Profitability & Cities; Customer & Operations; Experiment Analysis; and Store-Night Utilization. Existing refund, experiment, cost-model, and zero-order caveats remain.

## Files and dependencies

Modified or created:

- `dashboard/app.py` — theme, sidebar, page header, button navigation, and component styling.
- `.streamlit/config.toml` — native Streamlit dark palette and primary accent.
- `reports/phase_4_6A2_midnight_teal_visual_audit.md` — this report.

No package was added. `dashboard/requirements.txt` remains unchanged (`streamlit`, `pandas`, `altair`). No analytical code, SQL, approved KPI data, source data, or dashboard CSV was modified.

## Functional validation

Streamlit AppTest exercised each navigation button and confirmed the matching page rendered. Every route had zero application exceptions:

| Page | KPI metrics | Tables | Charts | Result |
| --- | ---: | ---: | ---: | --- |
| Executive Overview | 5 | 0 | 2 | PASS |
| Profitability & Cities | 0 | 3 | 3 | PASS |
| Customer & Operations | 5 | 0 | 2 | PASS |
| Experiment Analysis | 5 | 1 | 1 | PASS |
| Store-Night Utilization | 3 | 1 | 1 | PASS |

AppTest verified all approved executive, customer/operations, experiment, and store-night card values. It also confirmed no unsupported Day repeat rate appears. For each route, exactly its corresponding button used the primary active state. The sidebar brand/footer and main reporting-period header appeared consistently. Existing methodology, refund attribution, date-only/non-causal experiment, and zero-order trend caveats were verified in their respective pages.

Started Streamlit bound to `127.0.0.1`; `/_stcore/health` returned **HTTP 200**, and `/` returned **HTTP 200**. The server was stopped after the check.

## Hash verification

Compared against the available approved hash evidence covering 94 prior files. **93 files matched exactly**, none were missing, and all six dashboard CSV hashes matched. The only difference was `.gitignore`, the intentional raw ZIP ignore-rule correction already documented in Phase 4.6. No approved analytical artifact changed in this phase. The new app code, Streamlit config, and this report were additions/changes outside that prior baseline set.

## Visual testing and remaining limitations

No screenshot was available, and browser automation/browser executables are unavailable in the environment. AppTest and the HTTP smoke test confirm app structure, routes, values, and server response; they do not prove browser rendering, responsive layout, component contrast, clipping, or SVG appearance. No screenshot was captured and no visual approval is claimed.

Manual browser review remains required at desktop, laptop, tablet, and mobile widths. Check the sidebar panel and active state, card spacing, chart/table legibility, text contrast, and horizontal overflow. No deployment or GitHub publication was performed.
