# Market Signal Lab

This directory contains the static GitHub Pages site that visualizes the
output of the S&P 500 options analysis pipeline.

---

## How the Codebase Works

The project is a daily-running pipeline that pulls the S&P 500 options
chain, derives a probability distribution for each ticker's future price
from the option market, assigns sentiment classifications, and publishes
the results as an interactive web dashboard.

### High-Level Data Flow

```
GitHub Actions (cron, daily 21:30 UTC / 3:30 CST)
        │
        ▼
stock_analyzer.py                           ← single combined pipeline
  ├─ 1. TRACKING            yfinance + oipd → option-implied PDFs per ticker
  ├─ 2. INDICATOR           direction / confidence / reliability per ticker
  ├─ 3. Z-SCORE ANALYSIS    calibration diagnostics (normality, tails)
  └─ 4. ACCURACY ANALYSIS   feature ↔ accuracy correlations, top/bottom lists
        │
        ▼
sp500_options_analysis.xlsx                 ← persistent log (one row per
                                              ticker × expiry × run date)
        │
        ▼
scripts/convert_excel_to_json.py            ← flatten Excel + attach summary
        │
        ▼
docs/data.json                              ← consumed by the front end
        │
        ├── scheduled runs → research/snapshots/
        ▼
scripts/generate_research_json.py           ← uses data and snapshot archives
        │
        ▼
docs/research.json                          ← consumed by the research view
        │
        ▼
docs/index.html                             ← deployed via peaceiris/actions-gh-pages
```

### Repository Layout

| Path | Purpose |
|---|---|
| `stock_analyzer.py` | The combined pipeline. Runs tracking, indicator scoring, z-score analysis, and accuracy analysis end-to-end. |
| `github_action_stock_pdf_tracking.py` | Stand-alone version of the tracking step (kept for reference / manual runs). |
| `scripts/convert_excel_to_json.py` | Reads the Excel log, sanitizes types (NaN → null, datetimes → ISO strings, floats rounded), and writes `docs/data.json` along with a `summary` block produced by the analysis routines. |
| `scripts/generate_research_json.py` | Builds the dashboard's research comparison and point-in-time coverage from `docs/data.json` and the archived signal snapshots. |
| `scripts/research_signal_study.py` | Produces the exploratory matched-universe, chronological signal comparison; it is not a portfolio backtest. |
| `research/snapshots/` | Per-run copies of newly recorded indicator data, archived by scheduled analysis runs. These are public when the repository is public. |
| `sp500_options_analysis.xlsx` | The append-only log written by the pipeline. Source of truth for everything the dashboard shows. |
| `docs/index.html` | Single-file dashboard (HTML + CSS + vanilla JS). Fetches both JSON feeds and renders the interface client-side. |
| `docs/data.json` | The data payload the front end loads (regenerated each run). |
| `docs/research.json` | Generated research results, monthly comparisons, snapshot coverage, and outcome-proxy aggregates. |
| `requirements.txt` | Python runtime dependencies, including `yfinance`, `pandas`, `scipy`, and `openpyxl` |
| `.github/workflows/python-app.yml` | The scheduled CI workflow that runs the pipeline and deploys the site. |

### Pipeline Steps (`stock_analyzer.py`)

1. **Tracking** — for every S&P 500 ticker:
   - Download recent price history (`yfinance`, with rate-limit backoff).
   - Pull the option chain for an upcoming expiration.
   - Use `oipd` to build an option-implied probability density function
     (PDF) over the underlying's price at expiry.
   - Extract metrics: expected price, expected std dev, p25/p50/p75,
     ATM IV / delta / contract cost, put-call ratios, IV skew, etc.
   - Append one row per ticker × expiration to the Excel log.
   - On subsequent runs, fill in `realized_price`, `z_score`,
     `abs_error_pct`, `landed_in_50_pct_interval`, and
     `pdf_directional_correct` for rows whose expiration has now passed.

2. **Indicator** — ranks IV skew and put/call volume cross-sectionally
   and classifies each row, with IV and expected volatility used for
   other strategy categories. The resulting direction can include
   `UP`, `DOWN`, `NEUTRAL`, or `BREAKOUT`. Confidence and reliability
   are fixed classification labels, not empirically calibrated probabilities.

3. **Z-Score Analysis** — diagnostic only (no per-row writes):
   - Bucket realized z-scores; run Shapiro-Wilk, D'Agostino K², Anderson-
     Darling, Jarque-Bera, Kolmogorov-Smirnov.
   - Compare empirical vs. normal tail mass at |z| > 2 and |z| > 3.
   - Surfaced under "Model Statistics → Normality Testing / Tail
     Behavior" in the dashboard.

4. **Accuracy Analysis** — feature ranking:
   - For each numeric feature (IV, skew, PCR, etc.), compute its
     correlation/t-test against:
     - whether the ticker's predictions are *reliable*, and
     - whether the prediction direction was *correct*.
   - Produces the two correlation tables shown under "Model Statistics".

### What the Dashboard Renders

`docs/index.html` is a single-page app (no build step, no framework). It
fetches `./data.json` and `./research.json`; displayed results are generated
from data, not embedded in the HTML:

- **Research & tracking** — snapshot and price-bar coverage; frozen HIGH UP
  snapshot observations matched to matured expiration-price proxies; and
  historical, post-split cohort and monthly matched-universe comparisons.
  Empty snapshots show an explicit waiting state.
- **Daily signals**, **Model diagnostics**, and **Stock explorer** — the
  existing signal tables, in-sample diagnostics, and searchable dataset.

The research figures are not paper-account performance. Historical signals
may have been recomputed, observations overlap, and archived expiration-price
proxies are not fills or the bot's sell rule. Signal confidence is unavailable:
no validated, forward-looking confidence model has been fitted. The HIGH label
is a rule-based classification, not a probability.
See `ALPACA_PAPER_TRADING.md` for methodology and data limitations.

- **Header cards** — in-sample proxies, record count, unique ticker count,
  and the last update.
- **Signal tables** — recent pending signals and classifications from
  the generated summary; the dates can vary by ticker.
- **Stock Detail View** — pick any ticker to see its latest realized
  z-score, abs-error %, direction-correct flag, 50%-interval hit, and
  the 10 most recent history rows. Forward-looking rows whose option
  hasn't expired yet will legitimately have `null` z-scores.
- **Model Statistics** — normality tests, tail behavior, and feature
  correlations from steps 3 and 4 of the pipeline.
- **Data Table** — full filterable / sortable / paginated view of every
  row in `data.json`. Hidden by default; revealed by selecting a stock,
  searching, filtering, or clicking *Show full dataset*.

### Important Field Conventions

These caught the dashboard out previously and are worth knowing if you
change the pipeline or the front end:

- `indicator_confidence` and `calibrated_win_rate` are unavailable (`null`);
  legacy fixed values are removed during export.
- `indicator_reliability` is a **categorical string**
  (`HIGH` / `MODERATE` / `LOW` / `INSUFFICIENT DATA`), not a number.
  Display it as-is; sort it via a rank lookup.
- `z_score`, `realized_price`, `abs_error_pct`,
  `landed_in_50_pct_interval`, and `pdf_directional_correct` are
  **only populated after the option's expiration has passed**. Forward-
  looking prediction rows will have `null` here — this is expected, not
  a bug.
- Date-like cells are serialized as `'YYYY-MM-DD HH:MM:SS'` strings by
  the converter; the front end splits on space when only the date is
  needed (e.g. expiry column).
- Sentiment uses cross-sectional ranks and imputes missing components at the
  neutral midpoint; it is not a calibrated probability. Gross option-simulation
  columns assume recorded bid/ask fills without additional slippage. Simulated
  net option P&L is unavailable because actual fees are not recorded.

---

## Local Development

### Generate / refresh `data.json`

```powershell
python scripts/convert_excel_to_json.py
```

Requires an existing `sp500_options_analysis.xlsx` in the repo root. To
generate one from scratch, run the full pipeline first:

```powershell
python stock_analyzer.py
```

After refreshing the main data or adding snapshots, regenerate the research
feed from the repository root:

```sh
python scripts/generate_research_json.py
```

The generator uses the study's configured split and illustrative cost; it
does not embed results in the HTML. If the study cannot run (for example,
because its NYSE holiday calendar needs updating), the page reports that
condition while still showing available snapshot coverage.

### Serve the dashboard locally

The page **must** be served over HTTP — opening `index.html` via
`file://` will fail because browsers block `fetch('./data.json')` under
the file protocol (the dashboard will appear stuck on "Loading...").

```powershell
cd docs
python -m http.server 8000
```

Then open <http://localhost:8000/index.html>.

The VS Code *Live Server* extension also works.

---

## Continuous Deployment

`.github/workflows/python-app.yml` runs on push to `main`, on PRs, and
on a daily cron (`30 21 * * *` UTC). Each scheduled run:

1. Installs `requirements.txt`, then installs `oipd==0.0.4` with `--no-deps`.
2. Runs `python stock_analyzer.py` (refreshes the Excel log).
3. Runs `python scripts/convert_excel_to_json.py` (regenerates
   `docs/data.json`).
4. On scheduled runs, archives the newly observed signals in
   `research/snapshots/`, then generates `docs/research.json`.
5. Commits the Excel log, generated JSON files, and snapshots back to `main`.
6. Publishes the `docs/` directory to the `gh-pages` branch via
   `peaceiris/actions-gh-pages@v3`.

Pull requests run lint and unit tests without modifying or publishing data.
For local analysis, install dependencies with `pip install -r requirements.txt`
followed by `pip install --no-deps oipd==0.0.4`. The separate install avoids
`oipd`'s obsolete application-wide pins forcing an old yfinance release.
Yahoo can still rate-limit GitHub-hosted runners; in that case analysis fails
without publishing old signals, and paper trading rejects stale data.

---

## Troubleshooting

| Symptom | Likely Cause / Fix |
|---|---|
| Dashboard stuck on "Loading data..." | Page opened via `file://`. Serve over HTTP (see *Local Development*). |
| All header cards show `-` | `fetch('./data.json')` failed. Check the browser console; confirm `data.json` exists next to `index.html`. |
| Signal confidence is unavailable | The old fixed percentages were removed; a verified forward-looking confidence model is not yet available. |
| Reliability column is blank | `indicator_reliability` is a string, not a number. Render the string directly. |
| Detail view shows "10 historical rows, 0 z-scores" | Those rows are *forward-looking* — the option hasn't expired yet, so `z_score` / `realized_price` legitimately have not been computed. |
| GitHub Action commits but Pages doesn't update | Confirm the `gh-pages` branch was pushed. Re-check **Settings → Pages** source. |
| `data.json` not updating | Inspect the latest workflow run under the **Actions** tab. The "Generate JSON for GitHub Pages" step writes the file; subsequent `git push` deploys it. |

---

## Extending the Dashboard

- **New columns** — they flow through automatically: any column added to
  the Excel log appears in `data.json` (`columns` array + each row) and
  becomes selectable in the *Filter by column* dropdown and the full
  data table. Custom rendering in the analysis cards requires a small
  edit to the relevant `render*` function in `index.html`.
- **New summary metrics** — add them to the `summary` dict in
  `scripts/convert_excel_to_json.py`, then read them in
  `renderAnalysisSummary` / `renderStatistics` in `index.html`.
- **Styling** — all CSS lives at the top of `index.html`. The page is
  intentionally framework-free for zero-dependency hosting on GitHub
  Pages.
