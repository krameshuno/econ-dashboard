"""Shared settings for the data pipeline and the dashboard.

Every series the project tracks is listed here once, so adding or removing a
variable means editing this file only.
"""

from pathlib import Path
import os

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
# DATA_DIR can be overridden (the tests point it at a temporary folder).
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"

BLS_RAW_FILE = RAW_DIR / "bls_raw.csv"
CLAIMS_RAW_FILE = RAW_DIR / "claims_raw.csv"
RATES_RAW_FILE = RAW_DIR / "rates_raw.csv"
VALUATION_RAW_FILE = RAW_DIR / "valuation_raw.csv"
BEA_GDP_RAW_FILE = RAW_DIR / "bea_gdp_raw.csv"
BEA_INDUSTRY_RAW_FILE = RAW_DIR / "bea_industry_raw.csv"
DEBT_RAW_FILE = RAW_DIR / "debt_raw.csv"
DEBT_GDP_RAW_FILE = RAW_DIR / "debt_gdp_raw.csv"
TECH_RAW_FILE = RAW_DIR / "tech_raw.csv"
JOB_TYPES_RAW_FILE = RAW_DIR / "job_types_raw.csv"
JOLTS_RAW_FILE = RAW_DIR / "jolts_raw.csv"
METADATA_FILE = DATA_DIR / "metadata.json"
DASHBOARD_URL = "https://us-jobs-inflation-gdp.streamlit.app"

MONTHLY_FILE = PROCESSED_DIR / "monthly.csv"
GDP_QUARTERLY_FILE = PROCESSED_DIR / "gdp_quarterly.csv"
GDP_CONTRIB_FILE = PROCESSED_DIR / "gdp_contributions.csv"
CLAIMS_FILE = PROCESSED_DIR / "claims_weekly.csv"
RATES_FILE = PROCESSED_DIR / "rates_daily.csv"
VALUATION_FILE = PROCESSED_DIR / "buffett_quarterly.csv"
VALUATION_ESTIMATE_FILE = PROCESSED_DIR / "buffett_estimate.csv"
DEBT_DAILY_FILE = PROCESSED_DIR / "debt_daily.csv"
DEBT_MONTHLY_FILE = PROCESSED_DIR / "debt_monthly.csv"
DEBT_GDP_FILE = PROCESSED_DIR / "debt_gdp_quarterly.csv"
DEBT_SUMMARY_FILE = PROCESSED_DIR / "debt_summary.csv"
TECH_MONTHLY_FILE = PROCESSED_DIR / "tech_monthly.csv"
TECH_POSTINGS_FILE = PROCESSED_DIR / "tech_postings_daily.csv"
JOB_TYPES_FILE = PROCESSED_DIR / "job_types_monthly.csv"
JOB_TYPES_LATEST_FILE = PROCESSED_DIR / "job_types_latest.csv"
JOLTS_FILE = PROCESSED_DIR / "jolts_industry_monthly.csv"

# ---------------------------------------------------------------------------
# History to keep
# ---------------------------------------------------------------------------
BACKFILL_YEARS = 5      # first run pulls this many years before the current one
REFRESH_YEARS = 1       # later runs re-pull this many past years to catch revisions

# ---------------------------------------------------------------------------
# BLS series (monthly, seasonally adjusted)
# key -> (series_id, label, group)
# ---------------------------------------------------------------------------
BLS_SERIES = {
    "nonfarm": ("CES0000000001", "Total nonfarm employment (thousands)", "jobs"),
    "unemployment": ("LNS14000000", "Unemployment rate, U-3 (%)", "jobs"),
    "u6": ("LNS13327709", "Underemployment rate, U-6 (%)", "jobs"),
    "participation": ("LNS11300000", "Labor force participation rate (%)", "jobs"),
    "ahe": ("CES0500000003", "Average hourly earnings, total private ($)", "wages"),
    "cpi": ("CUSR0000SA0", "CPI-U, all items (index)", "inflation"),
    "cpi_core": ("CUSR0000SA0L1E", "CPI-U, less food and energy (index)", "inflation"),
    "cpi_food": ("CUSR0000SAF1", "CPI-U, food (index)", "inflation"),
    "cpi_energy": ("CUSR0000SA0E", "CPI-U, energy (index)", "inflation"),
    "emp_manufacturing": ("CES3000000001", "Manufacturing", "sector"),
    "emp_construction": ("CES2000000001", "Construction", "sector"),
    "emp_retail": ("CES4200000001", "Retail trade", "sector"),
    "emp_financial": ("CES5500000001", "Financial activities", "sector"),
    "emp_eduhealth": ("CES6500000001", "Education and health services", "sector"),
    "emp_leisure": ("CES7000000001", "Leisure and hospitality", "sector"),
}

SERIES_ID_TO_KEY = {sid: key for key, (sid, _, _) in BLS_SERIES.items()}
SECTOR_KEYS = [k for k, (_, _, g) in BLS_SERIES.items() if g == "sector"]
CPI_KEYS = ["cpi", "cpi_core", "cpi_food", "cpi_energy"]

BLS_API_URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"

# ---------------------------------------------------------------------------
# Weekly unemployment insurance claims (U.S. Department of Labor, ETA).
# BLS does not publish them; FRED republishes the seasonally adjusted series
# as a keyless CSV download. key -> (FRED series id, label)
# ---------------------------------------------------------------------------
CLAIMS_SERIES = {
    "initial_claims": ("ICSA", "Initial claims"),
    "continued_claims": ("CCSA", "Continuing claims"),
}
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"

# ---------------------------------------------------------------------------
# Interest rates (daily, from FRED). key -> (FRED series id, label)
#   Federal funds target range: FOMC press releases (Federal Reserve Board)
#   Effective federal funds rate: Federal Reserve Bank of New York
#   Treasury constant-maturity yields: H.15 Selected Interest Rates
# ---------------------------------------------------------------------------
FED_SERIES = {
    "fed_upper": ("DFEDTARU", "Target range, upper limit"),
    "fed_lower": ("DFEDTARL", "Target range, lower limit"),
    "effr": ("EFFR", "Effective federal funds rate"),
}
TREASURY_SERIES = {
    "y1m": ("DGS1MO", "1-month"),
    "y3m": ("DGS3MO", "3-month"),
    "y6m": ("DGS6MO", "6-month"),
    "y1": ("DGS1", "1-year"),
    "y2": ("DGS2", "2-year"),
    "y5": ("DGS5", "5-year"),
    "y10": ("DGS10", "10-year"),
    "y20": ("DGS20", "20-year"),
    "y30": ("DGS30", "30-year"),
}
RATE_SERIES = {**FED_SERIES, **TREASURY_SERIES}

# ---------------------------------------------------------------------------
# Job openings tab: broad openings and demand by job type, with a Tech section.
#   Openings posted:  Indeed Hiring Lab job postings indexes (Feb 1, 2020 = 100, 7-day average,
#                     seasonally adjusted, updated weekly; CC BY 4.0, credit Indeed Hiring Lab)
#   Openings, hires:  BLS JOLTS, information sector (thousands, monthly, seasonally adjusted). FRED
#                     carries only the unadjusted series for this sector, so these come from the
#                     BLS API (TECH_BLS_SERIES).
#   New jobs:         BLS CES employment in computer systems design and related services
#                     (NAICS 5415) and the information sector (thousands, seasonally adjusted)
# key -> (FRED series id, label)
# ---------------------------------------------------------------------------
TECH_SERIES = {
    "softdev_postings": ("IHLIDXUSTPSOFTDEVE", "Software development job postings on Indeed (index)"),
    "all_postings": ("IHLIDXUS", "All job postings on Indeed (index)"),
    "emp_compsys": ("CES6054150001", "Employment, computer systems design and related services (thousands)"),
    "emp_info": ("USINFO", "Employment, information sector (thousands)"),
}
# BLS JOLTS series ids: JT + S (seasonally adjusted) + industry 510000 (information) + all
# states, areas, and size classes + JO (openings) or HI (hires) + L (level, thousands).
TECH_BLS_SERIES = {
    "info_openings": ("JTS510000000000000JOL", "Job openings, information sector (thousands)"),
    "info_hires": ("JTS510000000000000HIL", "Hires, information sector (thousands)"),
}
TECH_DAILY_KEYS = ["softdev_postings", "all_postings"]
TECH_MONTHLY_KEYS = ["info_openings", "info_hires", "emp_compsys", "emp_info"]
TECH_ALL_KEYS = [*TECH_SERIES, *TECH_BLS_SERIES]
TECH_HISTORY_START = "2019-01-01"
# Indeed Hiring Lab's postings index for every job type (occupational category) it tracks, from
# its public data repository (CC BY 4.0; refreshed weekly). "total postings" counts every open
# posting, "new postings" only those first seen in the last 7 days. Kept once a week, since 2021.
JOB_TYPES_URL = ("https://raw.githubusercontent.com/hiring-lab/job_postings_tracker/master/US/"
                 "job_postings_by_sector_US.csv")
JOB_TYPES_START = "2021-01-01"
# The job types counted as tech (Indeed category -> short label on the dashboard).
TECH_TYPES = {
    "Software Development": "Software development",
    "Data & Analytics": "Data and analytics",
    "IT Systems & Solutions": "IT systems and solutions",
    "IT Infrastructure, Operations & Support": "IT operations and support",
}

# BLS JOLTS job openings (level, thousands, seasonally adjusted) by industry, from the BLS API.
# key -> (series id, label). JT + S + industry code + all areas and sizes + JO + L.
JOLTS_INDUSTRIES = {
    "total": ("JTS000000000000000JOL", "All industries"),
    "mining": ("JTS110099000000000JOL", "Mining and logging"),
    "construction": ("JTS230000000000000JOL", "Construction"),
    "manufacturing": ("JTS300000000000000JOL", "Manufacturing"),
    "trade": ("JTS400000000000000JOL", "Trade, transportation, utilities"),
    "information": ("JTS510000000000000JOL", "Information (tech and media)"),
    "financial": ("JTS510099000000000JOL", "Financial activities"),
    "professional": ("JTS540099000000000JOL", "Professional and business services"),
    "eduhealth": ("JTS600000000000000JOL", "Private education and health"),
    "leisure": ("JTS700000000000000JOL", "Leisure and hospitality"),
    "other": ("JTS810000000000000JOL", "Other services"),
    "government": ("JTS900000000000000JOL", "Government"),
}

# ---------------------------------------------------------------------------
# BEA (quarterly)
# ---------------------------------------------------------------------------
BEA_API_URL = "https://apps.bea.gov/api/data/"
BEA_GDP_TABLE = "T10101"          # NIPA 1.1.1: percent change in real GDP
BEA_GDP_LINE = 1                  # line 1 = gross domestic product
BEA_INDUSTRY_TABLE_ID = 13        # GDPbyIndustry: contributions to % change in real GDP

# The 22 industry groups BEA uses in its GDP by Industry releases.
# code -> (short label, description prefix used as a fallback match)
INDUSTRY_GROUPS = {
    "11": ("Agriculture", "agriculture, forestry, fishing"),
    "21": ("Mining", "mining"),
    "22": ("Utilities", "utilities"),
    "23": ("Construction", "construction"),
    "33DG": ("Durable goods mfg.", "durable goods"),
    "31ND": ("Nondurable goods mfg.", "nondurable goods"),
    "42": ("Wholesale trade", "wholesale trade"),
    "44RT": ("Retail trade", "retail trade"),
    "48TW": ("Transportation", "transportation and warehousing"),
    "51": ("Information", "information"),
    "52": ("Finance and insurance", "finance and insurance"),
    "53": ("Real estate", "real estate and rental"),
    "54": ("Professional services", "professional, scientific"),
    "55": ("Management of companies", "management of companies"),
    "56": ("Administrative services", "administrative and waste"),
    "61": ("Educational services", "educational services"),
    "62": ("Health care", "health care and social assistance"),
    "71": ("Arts and recreation", "arts, entertainment"),
    "72": ("Accommodation and food", "accommodation and food"),
    "81": ("Other services", "other services"),
    "GF": ("Federal government", "federal"),
    "GSL": ("State and local government", "state and local"),
}
GDP_TOTAL_CODE = "GDP"

# ---------------------------------------------------------------------------
# Chart colors live in d3charts.py (IBM colorblind-safe palette, dark theme).
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Insights: rules that turn the numbers into plain-language verdicts.
# Change a threshold here and the Insights tab and its "How we decide" notes follow.
# ---------------------------------------------------------------------------
# GDP growth is BROAD when at least BROAD_MIN_BREADTH percent of the 22 industry groups
# add to growth AND the three biggest contributors supply at most BROAD_MAX_TOP3 percent
# of it. It is NARROW when fewer than NARROW_MAX_BREADTH percent add to growth OR the top
# three supply more than NARROW_MIN_TOP3 percent. Anything in between is MIXED.
BROAD_MIN_BREADTH = 60      # 14 or more of 22 industries
BROAD_MAX_TOP3 = 60
NARROW_MAX_BREADTH = 50     # 10 or fewer of 22 industries
NARROW_MIN_TOP3 = 80
# Claims are "rising" or "falling" when the average moves by more than this percent.
CLAIMS_CHANGE_PCT = 5

# ---------------------------------------------------------------------------
# Buffett Indicator: market value of U.S. corporate equities / nominal GDP.
#   NCBEILQ027S  nonfinancial corporate business; corporate equities; liability, level
#                (Fed Financial Accounts, Z.1; quarterly, millions of dollars)
#   GDP          nominal GDP (BEA; quarterly, billions of dollars, annual rate)
#   SP500        S&P 500 index (daily), used only to carry the latest quarterly value
#                forward to today as an estimate
# ---------------------------------------------------------------------------
VALUATION_SERIES = {
    "equities": ("NCBEILQ027S", "Market value of corporate equities"),
    "gdp_nominal": ("GDP", "Nominal GDP"),
}
MARKET_INDEX = ("SP500", "S&P 500 index")
VALUATION_HISTORY_START = "1950-01-01"
# Rule-of-thumb bands (upper bound in percent, verdict, color). The classic cutoffs
# are often traced to Buffett's 2001 Fortune remarks.
BUFFETT_BANDS = [
    (50, "Significantly undervalued", "blue"),
    (75, "Modestly undervalued", "blue"),
    (90, "Fair value", "gray"),
    (115, "Modestly overvalued", "orange"),
    (float("inf"), "Significantly overvalued", "orange"),
]

# ---------------------------------------------------------------------------
# Federal debt
#   Debt to the Penny (U.S. Treasury, Fiscal Data API; daily, every business day since
#   April 1993; keyless). Total public debt outstanding, split since September 1997 into debt held
#   by the public and intragovernmental holdings (money the government owes its own
#   trust funds, such as Social Security).
#   GFDEGDQ188S  total public debt as a percent of GDP (quarterly, from FRED)
#   FYGFGDQ188S  federal debt held by the public as a percent of GDP (quarterly, from FRED)
# Today's debt-to-GDP is an estimate: the latest daily debt divided by the latest
# nominal GDP (the GDP series the Buffett Indicator collector already downloads).
# ---------------------------------------------------------------------------
DEBT_API_URL = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
                "v2/accounting/od/debt_to_penny")
DEBT_FIELDS = {          # API field -> column in debt_raw.csv (whole millions of dollars)
    "tot_pub_debt_out_amt": "total_m",
    "debt_held_public_amt": "public_m",
    "intragov_hold_amt": "intragov_m",
}
DEBT_GDP_SERIES = {
    "debt_gdp_total": ("GFDEGDQ188S", "Total public debt, percent of GDP"),
    "debt_gdp_public": ("FYGFGDQ188S", "Debt held by the public, percent of GDP"),
}
DEBT_GDP_HISTORY_START = "1966-01-01"
# Insights: debt added in a period is "faster" or "slower" than the comparison period when
# it differs by more than DEBT_CHANGE_PCT percent; anything smaller is "about the same".
DEBT_CHANGE_PCT = 10
# A stretch of DEBT_LIMIT_DAYS business days in which total debt moves less than
# DEBT_LIMIT_RANGE_B billion dollars is treated as a debt-limit freeze (borrowing held down
# by law), so the card can flag comparisons that a freeze distorts.
DEBT_LIMIT_DAYS = 30
DEBT_LIMIT_RANGE_B = 40


# ---------------------------------------------------------------------------
# Treasury yield table (Interest rates tab): the Treasury's own daily par yield curve,
# which has every maturity it publishes (14, from 1 month to 30 years, including the
# 1.5-, 2-, and 4-month bills FRED does not carry), and the auction calendar from the
# Fiscal Data API. Both are keyless.
# ---------------------------------------------------------------------------
TREASURY_CURVE_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                      "daily-treasury-rates.csv/{year}/all")
TREASURY_AUCTIONS_URL = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
                         "v1/accounting/od/auctions_query")
TREASURY_UPCOMING_URL = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
                         "v1/accounting/od/upcoming_auctions")
TREASURY_ANNOUNCED_URL = "https://www.treasurydirect.gov/TA_WS/securities/announced"
TREASURY_CURVE_RAW_FILE = RAW_DIR / "treasury_curve_raw.csv"
TREASURY_AUCTIONS_RAW_FILE = RAW_DIR / "treasury_auctions_raw.csv"
TREASURY_AUCTION_LOOKBACK_DAYS = 120
# Column in the Treasury CSV -> (maturity in years, how the Treasury sells it).
# Bills are auctioned by weeks; the yield curve labels them by months.
TREASURY_MATURITIES = {
    "1 Mo": (4 / 52, "4-week bill"),
    "1.5 Mo": (6 / 52, "6-week bill"),
    "2 Mo": (8 / 52, "8-week bill"),
    "3 Mo": (13 / 52, "13-week bill"),
    "4 Mo": (17 / 52, "17-week bill"),
    "6 Mo": (26 / 52, "26-week bill"),
    "1 Yr": (52 / 52, "52-week bill"),
    "2 Yr": (2, "2-year note"),
    "3 Yr": (3, "3-year note"),
    "5 Yr": (5, "5-year note"),
    "7 Yr": (7, "7-year note"),
    "10 Yr": (10, "10-year note"),
    "20 Yr": (20, "20-year bond"),
    "30 Yr": (30, "30-year bond"),
}
# How often each maturity is auctioned: ("weeks", n) every n weeks, ("months", 1) monthly.
# Used to estimate the next auction when the Treasury has not announced it yet.
TREASURY_CADENCE = {
    "1 Mo": ("weeks", 1), "1.5 Mo": ("weeks", 1), "2 Mo": ("weeks", 1), "3 Mo": ("weeks", 1),
    "4 Mo": ("weeks", 1), "6 Mo": ("weeks", 1), "1 Yr": ("weeks", 4),
    "2 Yr": ("months", 1), "3 Yr": ("months", 1), "5 Yr": ("months", 1), "7 Yr": ("months", 1),
    "10 Yr": ("months", 1), "20 Yr": ("months", 1), "30 Yr": ("months", 1),
}

# ---------------------------------------------------------------------------
# ADP National Employment Report (Automatic Data Processing, Inc.): private-sector payroll
# employment from ADP's payroll records, published the Wednesday before the BLS jobs report,
# with a weekly preliminary series. ADP's own site has no downloadable data file, so these come
# from FRED, which republishes the ADP series (release 194) as a keyless CSV download.
# Persons, seasonally adjusted. key -> (FRED series id, label)
#   Only the totals are required; an industry or size series that FRED stops carrying is skipped.
# ---------------------------------------------------------------------------
ADP_RAW_FILE = RAW_DIR / "adp_raw.csv"
ADP_TOTAL_MONTHLY = ("ADPMNUSNERSA", "Private payroll employment (ADP, monthly)")
ADP_TOTAL_WEEKLY = ("ADPWNUSNERSA", "Private payroll employment (ADP, weekly)")
ADP_INDUSTRIES = {
    "adp_nrmin": ("ADPMINDNRMINNERSA", "Natural resources and mining"),
    "adp_con": ("ADPMINDCONNERSA", "Construction"),
    "adp_man": ("ADPMINDMANNERSA", "Manufacturing"),
    "adp_ttu": ("ADPMINDTTUNERSA", "Trade, transportation and utilities"),
    "adp_info": ("ADPMINDINFONERSA", "Information"),
    "adp_fin": ("ADPMINDFINNERSA", "Financial activities"),
    "adp_probus": ("ADPMINDPROBUSNERSA", "Professional and business services"),
    "adp_edhlt": ("ADPMINDEDHLTNERSA", "Education and health services"),
    "adp_lshp": ("ADPMINDLSHPNERSA", "Leisure and hospitality"),
    "adp_oth": ("ADPMINDOTHSRVNERSA", "Other services"),
}
ADP_SIZES = {
    "adp_es1": ("ADPMES1T19ENERSA", "1 to 19 employees"),
    "adp_es20": ("ADPMES20T49ENERSA", "20 to 49 employees"),
    "adp_es50": ("ADPMES50T249ENERSA", "50 to 249 employees"),
    "adp_es250": ("ADPMES250T499ENERSA", "250 to 499 employees"),
    "adp_es500": ("ADPMES500PENERSA", "500 or more employees"),
}
ADP_HISTORY_START = "2018-01-01"
