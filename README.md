# U.S. Jobs, Inflation, and GDP Dashboard

A Streamlit dashboard that tracks the U.S. labor market, inflation, and economic growth.
A GitHub Action checks the BLS and BEA APIs every weekday, adds any newly released month or
quarter to the CSV files in this repository, and Streamlit Community Cloud redeploys the
dashboard from the new commit. The dashboard itself never calls an API.

It answers four questions:

1. Where is the labor market strengthening or weakening?
2. What is driving inflation?
3. Does GDP growth come from most industries or only a few?
4. Are wages keeping pace with prices?

## How it works

```
BLS API ──────────────┐
FRED (DOL claims, rates) ├─> GitHub Action (twice each weekday) ─> collect_*.py ─> process.py ─> data/*.csv ─> Streamlit app
BEA API ──────────────┤
Treasury Fiscal Data ─┘          commits only when a new or revised period appears
```

| File | What it does |
| --- | --- |
| `config.py` | Every series ID, file path, industry group, and chart color, in one place |
| `collect_bls.py` | Pulls 15 monthly BLS series. First run backfills 5 years; later runs re-pull the last year so revisions replace old values |
| `collect_claims.py` | Pulls weekly initial and continuing unemployment claims (Department of Labor, seasonally adjusted) from FRED's keyless CSV download |
| `collect_tech.py` | Pulls tech job openings and tech employment from FRED and the BLS API: Indeed Hiring Lab's software development job postings index (and all postings, for comparison), BLS JOLTS openings and hires for the information sector, and BLS jobs in computer systems design and related services and in the information sector |
| `collect_rates.py` | Pulls the federal funds target range, the effective federal funds rate, and Treasury yields (1-month to 30-year, including the 20-year) from FRED |
| `fred.py` | Shared download and parsing for FRED's keyless CSV endpoint |
| `collect_bea.py` | Pulls quarterly real GDP growth (NIPA table T10101) and each industry's contribution to it (GDP by Industry, table 13) |
| `process.py` | Cleans the raw data and computes the dashboard measures |
| `app.py` | The Streamlit dashboard (twelve tabs, including Job openings) |
| `collect_valuation.py` | Pulls corporate equity market value (Fed Z.1), nominal GDP, and the S&P 500 from FRED for the Buffett Indicator |
| `collect_treasury.py` | Pulls the Treasury's daily par yield curve (all 14 maturities, 1 month to 30 years, keyless CSV) and the bill, note, and bond auction calendar from the Fiscal Data API and TreasuryDirect's announced auctions (both keyless), for the yield table on the Interest rates tab |
| `collect_debt.py` | Pulls total federal debt for every business day since 1993 from the Treasury's Debt to the Penny (keyless), and the official debt-to-GDP ratios from FRED |
| `notify.py` | Compares the data before and after each run and sends the run-report and dashboard-updated emails |
| `insights.py` | Rules that turn the data into the Insights tab's verdicts (broad or narrow GDP growth, hiring, layoffs, real wages, yield curve) |
| `d3charts.py` | D3.js line, bar, and heat map charts: dark theme, IBM colorblind-safe palette, peak and low labels |
| `.github/workflows/update_data.yml` | The scheduled workflow |
| `tests/` | Tests that use fake API responses, so they run without network access |
| `data/raw/` | Raw API data, one row per series per period |
| `data/processed/` | Analysis-ready tables the dashboard reads |

## Variables

| Topic | Variables | Source |
| --- | --- | --- |
| Jobs | Total nonfarm employment (CES0000000001), unemployment rate U-3 (LNS14000000), underemployment rate U-6 (LNS13327709), labor force participation (LNS11300000) | BLS |
| Wages | Average hourly earnings, total private (CES0500000003) | BLS |
| Stock market valuation | Market value of nonfinancial corporate equities (NCBEILQ027S), nominal GDP (GDP), S&P 500 (SP500) | Federal Reserve Z.1, BEA, S&P Dow Jones Indices, via FRED |
| Interest rates | Federal funds target range (DFEDTARU, DFEDTARL), effective federal funds rate (EFFR), Treasury constant-maturity yields (DGS1MO, DGS3MO, DGS6MO, DGS1, DGS2, DGS5, DGS10, DGS30) | Federal Reserve Board, New York Fed, and H.15, via FRED |
| Tech jobs | Software development job postings on Indeed (IHLIDXUSTPSOFTDEVE) and all postings (IHLIDXUS), daily 7-day average, Feb 1, 2020 = 100; job openings (JTS510000000000000JOL) and hires (JTS510000000000000HIL) in the information sector, from the BLS API since FRED has only the unadjusted versions; employment in computer systems design and related services (CES6054150001) and the information sector (USINFO) | Indeed Hiring Lab (CC BY 4.0) and BLS JOLTS and CES, via FRED |
| Job openings by industry | Job openings (level, thousands) for all industries and 11 supersectors, JTS000000000000000JOL and the like | BLS JOLTS API |
| Demand by job type | Indeed postings index (total and new postings) for every job type Indeed tracks, kept weekly since 2021; tech = software development, data and analytics, IT systems and solutions, IT operations and support | Indeed Hiring Lab data repository (job_postings_tracker, CC BY 4.0) |
| Unemployment claims | Weekly initial claims (ICSA) and continuing claims (CCSA), seasonally adjusted | U.S. Department of Labor, via FRED |
| Inflation | CPI-U all items (CUSR0000SA0), core (CUSR0000SA0L1E), food (CUSR0000SAF1), energy (CUSR0000SA0E) | BLS |
| Sector hiring | Manufacturing, construction, retail trade, financial activities, education and health, leisure and hospitality | BLS |
| GDP | Real GDP growth, and the contribution of each of 22 industry groups | BEA |
| Treasury yield table | Daily par yield curve rates for 1, 1.5, 2, 3, 4, and 6 months and 1, 2, 3, 5, 7, 10, 20, and 30 years; last and next announced auction for each maturity (TIPS, floating rate notes, and cash management bills left out) | U.S. Treasury, Daily Treasury Par Yield Curve Rates and Fiscal Data API (auctions_query) |
| Federal debt | Total public debt outstanding, debt held by the public, and intragovernmental holdings (daily); total debt as a percent of GDP (GFDEGDQ188S) and debt held by the public as a percent of GDP (FYGFGDQ188S), quarterly | U.S. Treasury, Fiscal Data API; Office of Management and Budget and Federal Reserve Bank of St. Louis, via FRED |

## Charts

All charts are drawn with D3.js on a dark background using the IBM colorblind-safe
palette (`#648FFF`, `#DC267F`, `#C98A00`, `#785EF0`, `#FE6100`), checked for contrast
against the background. Blue means growth or improvement and orange means decline or
pressure, so no chart depends on red versus green.

- **Heat maps** show data that forms a grid: hiring by month and year, average weekly
  jobless claims by month and year (centered on the period's typical level), sector growth by
  month, inflation by component (centered on the Fed's 2% target), real wage growth by
  month, each industry's contribution to GDP by quarter, and federal debt added by month
  (orange for borrowing, blue for months when debt fell). The highest and lowest cells
  are outlined and described under the grid. Unpublished months are hatched.
- **Line and bar charts** label the peak, the low, and the latest value directly on the
  chart, and every chart shows exact values on hover.
- Each tab has a "View the data" table for screen readers and exact lookups.

D3 loads from the jsDelivr CDN (with unpkg as a fallback). To run offline, download
`d3.min.js` (version 7.9.0) and set `D3_JS_PATH=/path/to/d3.min.js` before `streamlit run app.py`.

## Insights tab

The Insights tab turns the latest numbers into plain-language verdicts, shown side by side for
**this quarter** (compared with the quarter before) and **year to date** (compared with the
same months a year earlier). The code is in `insights.py`; the thresholds are in `config.py`.

| Topic | Verdict | Rule |
| --- | --- | --- |
| GDP growth | Broad | At least 60% of the 22 industry groups added to growth **and** the top three supplied no more than 60% of it |
| | Narrow | Fewer than 50% of industries added to growth **or** the top three supplied more than 80% |
| | Mixed | Anything in between (only breadth counts when total growth is under 0.5 points) |
| Job growth | Picking up / slowing / losing jobs | Average monthly payroll gain vs the comparison period; a negative average is "losing jobs" |
| Jobless claims | Rising / falling / steady | Average weekly initial claims vs the same span of weeks in the comparison period, with a 5% band for "steady" |
| Wages vs. inflation | Pay beating inflation / inflation outpacing pay | Average wage growth minus average CPI inflation over months with both; flags when recent months point the other way |
| Yield curve | Inverted / not inverted | 10-year Treasury yield below the 2-year; also counts inverted trading days in the period |
| Stock market valuation (Buffett Indicator) | Significantly undervalued / modestly undervalued / fair value / modestly overvalued / significantly overvalued | Market value of corporate equities as a percent of GDP, against the classic bands: up to 50%, 50 to 75%, 75 to 90% (fair value), 90 to 115%, above 115%. The card also reports the gap from the ratio's long-run exponential trend and its rank since 1950 |
| Federal debt added | Borrowing faster / at a similar pace / slower / debt paid down / held by the debt limit | Debt added from the start of the period to the latest business day, against the same number of days from the start of the previous quarter (or previous year, for year to date). More than 10% either way counts as faster or slower. A stretch of 30 business days in which debt moves less than $40 billion is treated as a debt-limit freeze and flagged |

**Buffett Indicator data.** The Fed's quarterly market value of nonfinancial corporate equities
(NCBEILQ027S, Financial Accounts Z.1) divided by nominal GDP (BEA), back to 1950. The Fed publishes
each quarter's value about ten weeks after the quarter ends, so the dashboard also shows a current
estimate: the latest official equity value moved by the S&P 500's change since that quarter ended,
divided by the latest nominal GDP. The classic bands date from a time when the ratio was far lower,
which is why the trend comparison sits alongside the verdict.

When the current quarter's data is not out yet (BEA's industry detail, or CPI for recent months),
the card uses the latest available quarter and says so.

## Federal debt tab

| Number | How it is calculated |
| --- | --- |
| Total federal debt | Total public debt outstanding on the latest business day (Debt to the Penny) |
| Debt-to-GDP today | Latest total debt divided by the latest nominal GDP (annual rate). The official quarterly ratio (GFDEGDQ188S) is shown beside it and charted back to 1966 |
| Added in the last 12 months | Debt on the latest day minus debt on the same date a year earlier (or the business day before) |
| Added per day | The 12-month increase divided by the 365 calendar days in it, and the days that pace takes to add another trillion |
| Added this fiscal year | Change since September 30; the federal fiscal year runs October to September |
| Debt added each month | End-of-month debt minus the previous month's; the latest month is partial until it ends |

Debt held by the public is owed to outside investors, including the Federal Reserve and
foreign governments; intragovernmental holdings are owed to federal trust funds such as
Social Security. Treasury reported that split only occasionally from 1997, every month from 2003, and daily from 2005; the long-run chart draws it from the first month with no gaps rather than filling them in. Flat stretches in the daily
series are periods when borrowing reached the statutory debt limit.

## Measures

| Measure | Calculation |
| --- | --- |
| Monthly payroll change (jobs created) | Nonfarm employment this month minus last month (thousands) |
| Jobs created by year | Sum of monthly payroll changes in each calendar year (partial years labeled) |
| Initial claims, 4-week average | Mean of the latest four weekly initial claims |
| Yield curve spreads | 10-year minus 2-year and 10-year minus 3-month Treasury yields (below zero = inverted curve) |
| Three-month average change | Mean of the last three payroll changes |
| Year-over-year growth | Percent change from the same month a year earlier |
| Inflation rate | Year-over-year change in each CPI index |
| Real wage growth | Wage growth minus headline inflation |
| GDP growth breadth | Share of the 22 industry groups that added to growth in the quarter |
| GDP growth concentration | Share of growth from the three largest contributors (blank when growth is below 0.5 points) |

Missing months stay blank and show as breaks in the charts. The pipeline never fills them in.

## Setup

### 1. Get the two free API keys

- BLS: register at <https://data.bls.gov/registrationEngine/>. The key raises the limit to 500 queries a day.
- BEA: register at <https://apps.bea.gov/api/signup/>. Click the activation link in the email.

### 2. Put the code on GitHub

Create a new **public** repository, then from this folder:

```bash
git init
git add .
git commit -m "Initial commit"
git branch -M main
git remote add origin https://github.com/<your-username>/<repo-name>.git
git push -u origin main
```

### 3. Add the keys as repository secrets

In the repository: **Settings > Secrets and variables > Actions > New repository secret**.
Add `BLS_API_KEY` and `BEA_API_KEY`.

### 4. Run the workflow once to load the history

**Actions > Update economic data > Run workflow.** The first run backfills five years and
commits the CSV files. After that it runs on its own twice each weekday.

## Update schedule

The workflow runs every weekday at **9:15 a.m.** and **6:05 p.m.** New York time (GitHub
adjusts for daylight saving). Each run checks every source and commits only when a new or
revised period appears; Streamlit then redeploys the dashboard from that commit within a
few minutes.

| Data | Released | Picked up by |
| --- | --- | --- |
| Jobs report (payrolls, unemployment, wages, sectors) | Monthly, usually the first Friday, 8:30 a.m. Eastern | Morning run |
| CPI inflation | Monthly, mid-month, 8:30 a.m. Eastern | Morning run |
| Initial and continuing jobless claims | Weekly, Thursdays, 8:30 a.m. Eastern | Thursday morning run |
| Fed funds target range and effective rate | Daily (the target changes only at FOMC meetings) | Morning run |
| Treasury yields | Daily; FRED posts each day's yields the next business afternoon | Evening run |
| GDP and GDP by industry | Quarterly, with revised estimates in between | Morning run |
| Federal debt (Debt to the Penny) | Every business day, for the previous business day | Both runs |
| Official debt-to-GDP | Quarterly, after GDP is published | Morning run |

Any run can also be started by hand from the Actions tab. Rates are daily official
figures, not intraday market quotes: the dashboard reads stored data rather than calling an
API on each page load.

### Outside timer and keeping the app awake

GitHub only promises to run scheduled workflows on a best-effort basis: when its servers
are busy it starts them late, sometimes by hours, or skips them. So a free outside timer,
[cron-job.org](https://cron-job.org), starts the workflows on time through GitHub's
"run workflow" API, and the GitHub schedule above stays as a backup. A backup run checks
whether the outside timer has started the workflow in the last 26 hours and stands down if
so; if the timer stops, the GitHub schedule takes over by itself. Runs from the outside
timer show as "(outside timer)" in the Actions tab.

Streamlit Community Cloud puts an app to sleep after 12 hours without a visitor, and the
data commits do not count. The **Keep the dashboard awake** workflow (`keep_awake.py`)
opens the dashboard in a headless browser every 4 hours, which counts as a visit, and
presses the wake-up button if the app is asleep.

Each cron-job.org job sends:

- `POST https://api.github.com/repos/OWNER/REPO/actions/workflows/WORKFLOW.yml/dispatches`, where WORKFLOW is `update_data` or `keep_awake`
- Headers: `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`,
  `Content-Type: application/json`, and `Authorization: Bearer <token>`
- Body: `{"ref": "main", "inputs": {"trigger": "outside-timer"}}`

The token is a fine-grained GitHub personal access token limited to this repository with
the "Actions: Read and write" permission; it lives only in cron-job.org. GitHub answers a
successful request with status 204.

### 5. Deploy the dashboard

1. Sign in at <https://share.streamlit.io> with your GitHub account.
2. Click **Create app**, choose the repository, branch `main`, and main file `app.py`.
3. Deploy. Every data commit from the workflow redeploys the app automatically.

## Email notifications

The workflow can send two emails:

| Email | When | What it says |
| --- | --- | --- |
| **Run report** ("Econ dashboard check: ...") | After every run, twice each weekday | Each source checked, its latest period, what is new, and any step that failed, with a link to the run log |
| **Dashboard updated** ("Econ dashboard updated: jobs report, ...") | Only when new data was committed | A summary of the new numbers (for example, payrolls, unemployment, claims, yields, GDP, the Buffett Indicator, federal debt), after waiting a few minutes for Streamlit to redeploy and checking the app answers |

`notify.py` builds both emails. It saves the latest values before the collectors run, compares
them afterwards, and describes each new period or revision in plain language.

### Set up email with a web service (used by this project)

`notify.py` can send through an email web service (for example, an AWS API Gateway endpoint
backed by Amazon SES) that takes `name`, `email`, `subject`, `body`, `from`, and `source` as
query parameters. It sends one request per recipient. In **Settings > Secrets and variables >
Actions > New repository secret**, add:

| Secret | Value |
| --- | --- |
| `EMAIL_API_URL` | The service URL. Keep it a secret: it sends email without a login, so anyone with the URL could use it. |
| `EMAIL_SOURCE` | The sender address the service sends from |
| `EMAIL_TO` | Recipients, separated by commas |

Optional: a repository variable `EMAIL_SENDER_NAME` (default "Econ dashboard"). When
`EMAIL_API_URL` is set, it is used instead of SMTP.

### Set up email with Gmail instead

1. Turn on 2-Step Verification for the Google account that will send the emails.
2. Create an app password at <https://myaccount.google.com/apppasswords> (name it "econ-dashboard").
   Google shows a 16-character password once.
3. In the GitHub repository: **Settings > Secrets and variables > Actions > New repository secret**.
   Add:

   | Secret | Value |
   | --- | --- |
   | `SMTP_USERNAME` | The sending Gmail address |
   | `SMTP_PASSWORD` | The app password from step 2 (not your normal password) |
   | `EMAIL_TO` | Where to send the emails; separate several addresses with commas (may also be a repository variable) |

   Optional: a repository variable `EMAIL_REPLY_TO` so replies go to another address (this
   project sends from Gmail to a university address and replies to the university address).
   University Microsoft 365 accounts usually cannot be the sender: they allow only Microsoft
   sign-in (OAuth) for sending, not a password.

   Optional: `SMTP_SERVER` and `SMTP_PORT` for another provider (defaults `smtp.gmail.com` and
   `465`; use port `587` for providers that need STARTTLS), and `EMAIL_FROM` for a different
   sender address.
4. Run the workflow once from the Actions tab to get a test email.

Until one of the two setups is complete, nothing is emailed: both messages appear on the run's
summary page instead, so you can see what the emails will say.

To get only the "dashboard updated" email, add a repository **variable** (Settings > Secrets
and variables > Actions > Variables) named `NOTIFY_RUN_REPORT` with the value `false`.

GitHub also emails you on its own when a scheduled run fails, so a failure reaches you either way.

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export BLS_API_KEY=your-key BEA_API_KEY=your-key       # Windows: set BLS_API_KEY=...
python collect_bls.py
python collect_claims.py
python collect_rates.py
python collect_valuation.py
python collect_debt.py
python collect_bea.py
python process.py
streamlit run app.py
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests check parsing, revision handling, the derived measures, idempotent reruns,
and that every dashboard tab renders.

## Troubleshooting

- **The workflow fails at "git push" with a 403.** Go to **Settings > Actions > General >
  Workflow permissions** and select **Read and write permissions**.
- **The schedule stopped running.** GitHub pauses scheduled workflows in public repositories
  after 60 days with no activity. Re-enable it on the Actions tab.
- **A series is missing.** BLS sometimes skips a month (for example, during a government
  shutdown). The chart shows a gap, and the next release fills in later months as usual.
- **GDP tab is empty.** Check that the `BEA_API_KEY` secret exists and was activated.

## Data sources

- U.S. Bureau of Labor Statistics, [Public Data API](https://www.bls.gov/developers/)
- Board of Governors of the Federal Reserve System, [Federal Funds Target Range (DFEDTARU)](https://fred.stlouisfed.org/series/DFEDTARU)
  and [Treasury constant-maturity yields, H.15 (DGS10)](https://fred.stlouisfed.org/series/DGS10); Federal Reserve
  Bank of New York, [Effective Federal Funds Rate (EFFR)](https://fred.stlouisfed.org/series/EFFR); retrieved from FRED
- U.S. Employment and Training Administration, Unemployment Insurance Weekly Claims Report,
  [Initial Claims (ICSA)](https://fred.stlouisfed.org/series/ICSA) and
  [Continued Claims (CCSA)](https://fred.stlouisfed.org/series/CCSA), retrieved from FRED
- U.S. Department of the Treasury, Bureau of the Fiscal Service,
  [Debt to the Penny](https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/) (Fiscal Data API)
- U.S. Office of Management and Budget and Federal Reserve Bank of St. Louis,
  [Federal Debt: Total Public Debt as Percent of GDP (GFDEGDQ188S)](https://fred.stlouisfed.org/series/GFDEGDQ188S)
  and [Federal Debt Held by the Public as Percent of GDP (FYGFGDQ188S)](https://fred.stlouisfed.org/series/FYGFGDQ188S), retrieved from FRED
- U.S. Bureau of Economic Analysis, [Data API](https://apps.bea.gov/api/). This product uses
  the BEA Data API but is not endorsed or certified by BEA.
