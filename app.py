"""Streamlit dashboard: U.S. jobs, inflation, and GDP.

The app only reads the CSV files in data/processed. It never calls an API, so it
loads fast; GitHub Actions refreshes the files when new data is released.

Run locally:  streamlit run app.py
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config

st.set_page_config(page_title="U.S. Jobs, Inflation, and GDP", layout="wide")

BLUE, PINK, GOLD, PURPLE, ORANGE, GREEN = config.PALETTE
SECTOR_COLORS = {key: config.PALETTE[i] for i, key in enumerate(config.SECTOR_KEYS)}
SECTOR_LABELS = {key: config.BLS_SERIES[key][1] for key in config.SECTOR_KEYS}


# ---------------------------------------------------------------------------
# Data loading (cached until the file on disk changes)
# ---------------------------------------------------------------------------
@st.cache_data
def _read_csv(path: str, mtime: float) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"industry_code": str})


def load(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    df = _read_csv(str(path), path.stat().st_mtime)
    if "date" in df:
        df["date"] = pd.to_datetime(df["date"])
    return df


def load_metadata() -> dict:
    if config.METADATA_FILE.exists():
        return json.loads(config.METADATA_FILE.read_text())
    return {}


# ---------------------------------------------------------------------------
# Chart helpers
# ---------------------------------------------------------------------------
def style(fig: go.Figure, y_title: str, height: int = 340, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=10, b=10),
        hovermode="x unified",
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=None),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_yaxes(title=y_title, gridcolor="rgba(128,128,128,0.18)", zeroline=False)
    fig.update_xaxes(showgrid=False)
    return fig


def line_chart(df: pd.DataFrame, series: dict[str, tuple[str, str]], y_title: str,
               value_format: str = ".1f", height: int = 340) -> go.Figure:
    """series: column -> (legend label, color). Gaps in the data stay gaps."""
    fig = go.Figure()
    for col, (label, color) in series.items():
        fig.add_trace(go.Scatter(
            x=df["date"], y=df[col], name=label, mode="lines",
            line=dict(color=color, width=2), connectgaps=False,
            hovertemplate=f"%{{y:{value_format}}}<extra>{label}</extra>",
        ))
    if df[list(series)].min().min() < 0:      # draw a zero line only when values go negative
        fig.add_hline(y=0, line_width=1, line_color="rgba(128,128,128,0.5)")
    return style(fig, y_title, height, legend=len(series) > 1)


def signed_bars(x, y, y_title: str, value_format: str, name: str, height: int = 340,
                horizontal: bool = False) -> go.Figure:
    """Bars colored by sign: blue above zero, orange below."""
    colors = [config.POSITIVE_COLOR if (v or 0) >= 0 else config.NEGATIVE_COLOR for v in y]
    if horizontal:
        bar = go.Bar(y=x, x=y, orientation="h", marker_color=colors, name=name,
                     hovertemplate=f"%{{y}}: %{{x:{value_format}}}<extra></extra>")
    else:
        bar = go.Bar(x=x, y=y, marker_color=colors, name=name,
                     hovertemplate=f"%{{y:{value_format}}}<extra>{name}</extra>")
    fig = go.Figure(bar)
    fig.update_traces(marker_line_width=0)
    fig = style(fig, "" if horizontal else y_title, height, legend=False)
    if horizontal:
        fig.update_layout(hovermode="closest")
        fig.update_xaxes(title=y_title, showgrid=True, gridcolor="rgba(128,128,128,0.18)")
        fig.update_yaxes(showgrid=False, autorange="reversed")
    return fig


def latest(df: pd.DataFrame, col: str) -> tuple[float | None, float | None, pd.Timestamp | None]:
    """Latest non-missing value, the one before it, and its date."""
    s = df[["date", col]].dropna()
    if s.empty:
        return None, None, None
    prev = s[col].iloc[-2] if len(s) > 1 else None
    return s[col].iloc[-1], prev, s["date"].iloc[-1]


def month_label(ts) -> str:
    return ts.strftime("%b %Y") if ts is not None else ""


def table_view(df: pd.DataFrame, columns: dict[str, str], key: str) -> None:
    with st.expander("View the data behind these charts"):
        view = df[["date", *columns]].rename(columns=columns)
        view["date"] = view["date"].dt.strftime("%Y-%m")
        st.dataframe(view.iloc[::-1], hide_index=True, key=key)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
monthly = load(config.MONTHLY_FILE)
gdp_q = load(config.GDP_QUARTERLY_FILE)
contrib = load(config.GDP_CONTRIB_FILE)
meta = load_metadata()

st.title("U.S. Jobs, Inflation, and GDP")
st.caption(
    "Data from the Bureau of Labor Statistics and the Bureau of Economic Analysis. "
    "Updated automatically when new data is released."
)

if monthly is None:
    st.info(
        "No data yet. Run `python collect_bls.py`, `python collect_bea.py`, and "
        "`python process.py`, or trigger the GitHub Action once."
    )
    st.stop()

# Sidebar: date range and update status --------------------------------------
with st.sidebar:
    st.header("Filters")
    first, last = monthly["date"].min().date(), monthly["date"].max().date()
    default_start = max(first, date(last.year - 3, last.month, 1))
    start, end = st.slider(
        "Date range", min_value=first, max_value=last, value=(default_start, last),
        format="MMM YYYY",
    )
    st.divider()
    st.subheader("Data status")
    for source, label in (("bls", "BLS monthly"), ("bea_gdp", "BEA GDP"),
                          ("bea_industry", "BEA GDP by industry")):
        if source in meta:
            st.caption(f"{label}: through {meta[source]['latest_period'][:7]}, "
                       f"updated {meta[source]['updated_at']}")
    st.download_button(
        "Download monthly data (CSV)", monthly.to_csv(index=False), "monthly.csv", "text/csv",
    )

in_range = (monthly["date"].dt.date >= start) & (monthly["date"].dt.date <= end)
m = monthly.loc[in_range].copy()

tab_overview, tab_sectors, tab_inflation, tab_gdp, tab_wages = st.tabs(
    ["Overview", "Sectors", "Inflation", "GDP growth", "Wages and slack"]
)

# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
with tab_overview:
    cols = st.columns(5)

    val, prev, when = latest(monthly, "payroll_change")
    avg3, _, _ = latest(monthly, "payroll_change_3mo")
    prelim = bool(monthly.loc[monthly["date"] == when, "nonfarm_preliminary"].any()) if when is not None else False
    cols[0].metric(
        f"Payroll change, {month_label(when)}", f"{val:+,.0f}K" if val is not None else "n/a",
        delta=f"3-month avg {avg3:+,.0f}K" if avg3 is not None else None, delta_color="off",
        help="Jobs added or lost in the month (thousands). "
             + ("BLS marks this month as preliminary." if prelim else ""),
    )

    val, prev, when = latest(monthly, "unemployment")
    cols[1].metric(
        f"Unemployment rate, {month_label(when)}", f"{val:.1f}%" if val is not None else "n/a",
        delta=f"{val - prev:+.1f} pts" if prev is not None else None, delta_color="inverse",
    )

    val, prev, when = latest(monthly, "cpi_yoy")
    cols[2].metric(
        f"Inflation (CPI), {month_label(when)}", f"{val:.1f}%" if val is not None else "n/a",
        delta=f"{val - prev:+.1f} pts" if prev is not None else None, delta_color="inverse",
        help="Year-over-year change in the Consumer Price Index.",
    )

    val, prev, when = latest(monthly, "ahe_yoy")
    cols[3].metric(
        f"Wage growth, {month_label(when)}", f"{val:.1f}%" if val is not None else "n/a",
        delta=f"{val - prev:+.1f} pts" if prev is not None else None,
        help="Year-over-year change in average hourly earnings, private sector.",
    )

    if gdp_q is not None and gdp_q["gdp_growth"].notna().any():
        g = gdp_q.dropna(subset=["gdp_growth"])
        val, q = g["gdp_growth"].iloc[-1], g["quarter"].iloc[-1]
        prev = g["gdp_growth"].iloc[-2] if len(g) > 1 else None
        cols[4].metric(
            f"Real GDP growth, {q}", f"{val:.1f}%",
            delta=f"{val - prev:+.1f} pts" if prev is not None else None,
            help="Quarterly change in real GDP, seasonally adjusted annual rate.",
        )
    else:
        cols[4].metric("Real GDP growth", "n/a", help="Add a BEA API key to load GDP data.")

    st.subheader("Monthly payroll change")
    st.caption("Jobs added or lost each month, in thousands. The line is the three-month average.")
    fig = signed_bars(m["date"], m["payroll_change"], "Thousands of jobs", ",.0f", "Payroll change")
    fig.add_trace(go.Scatter(
        x=m["date"], y=m["payroll_change_3mo"], name="Three-month average", mode="lines",
        line=dict(color=PURPLE, width=2), hovertemplate="%{y:,.0f}<extra>3-month avg</extra>",
    ))
    st.plotly_chart(fig, key="payroll")

    left, right = st.columns(2)
    with left:
        st.subheader("Total nonfarm employment")
        emp = m.assign(nonfarm_m=m["nonfarm"] / 1000)
        st.plotly_chart(line_chart(emp, {"nonfarm_m": ("Employment", BLUE)},
                                   "Millions of jobs", ".2f"), key="nonfarm")
    with right:
        st.subheader("Unemployment rate")
        st.plotly_chart(line_chart(m, {"unemployment": ("Unemployment rate", PINK)}, "Percent"),
                        key="unemp")
    table_view(m, {"nonfarm": "Nonfarm employment (K)", "payroll_change": "Payroll change (K)",
                   "unemployment": "Unemployment rate (%)"}, "t_overview")

# ---------------------------------------------------------------------------
# Sectors
# ---------------------------------------------------------------------------
with tab_sectors:
    st.subheader("Which sectors are hiring fastest?")
    snap = monthly.dropna(subset=[f"{k}_yoy" for k in config.SECTOR_KEYS], how="all").iloc[-1]
    ranking = (
        pd.DataFrame({
            "sector": [SECTOR_LABELS[k] for k in config.SECTOR_KEYS],
            "growth": [snap[f"{k}_yoy"] for k in config.SECTOR_KEYS],
        })
        .sort_values("growth", ascending=False)
    )
    st.caption(f"Employment growth from a year earlier, {month_label(snap['date'])}.")
    st.plotly_chart(
        signed_bars(ranking["sector"], ranking["growth"], "Percent change from a year earlier",
                    ".1f", "Growth", height=300, horizontal=True),
        key="sector_rank",
    )

    st.subheader("Compare sector trends")
    c1, c2 = st.columns([3, 2])
    chosen = c1.multiselect(
        "Sectors", options=config.SECTOR_KEYS, default=config.SECTOR_KEYS[:3],
        format_func=lambda k: SECTOR_LABELS[k],
    )
    measure = c2.radio("Measure", ["Growth from a year earlier", "Employment, start of range = 100"],
                       horizontal=True)
    if chosen:
        if measure.startswith("Growth"):
            series = {f"{k}_yoy": (SECTOR_LABELS[k], SECTOR_COLORS[k]) for k in chosen}
            st.plotly_chart(line_chart(m, series, "Percent"), key="sector_trend")
        else:
            idx = m.copy()
            for k in chosen:
                base = idx[k].dropna()
                idx[f"{k}_idx"] = idx[k] / base.iloc[0] * 100 if not base.empty else None
            series = {f"{k}_idx": (SECTOR_LABELS[k], SECTOR_COLORS[k]) for k in chosen}
            st.plotly_chart(line_chart(idx, series, "Index", ".1f"), key="sector_index")
    else:
        st.info("Pick at least one sector.")
    table_view(m, {f"{k}_yoy": f"{SECTOR_LABELS[k]} (% y/y)" for k in config.SECTOR_KEYS}, "t_sectors")

# ---------------------------------------------------------------------------
# Inflation
# ---------------------------------------------------------------------------
with tab_inflation:
    st.subheader("Headline and core inflation")
    st.caption("Year-over-year change in the Consumer Price Index. Core excludes food and energy. "
               "A break in a line marks a month BLS did not publish.")
    st.plotly_chart(line_chart(m, {"cpi_yoy": ("Headline (all items)", BLUE),
                                   "cpi_core_yoy": ("Core", PINK)}, "Percent"), key="infl")
    st.subheader("Food and energy")
    st.caption("These two components swing the most and often explain gaps between headline and core.")
    st.plotly_chart(line_chart(m, {"cpi_food_yoy": ("Food", GOLD),
                                   "cpi_energy_yoy": ("Energy", ORANGE)}, "Percent"), key="foodenergy")
    table_view(m, {"cpi_yoy": "Headline (%)", "cpi_core_yoy": "Core (%)",
                   "cpi_food_yoy": "Food (%)", "cpi_energy_yoy": "Energy (%)"}, "t_infl")

# ---------------------------------------------------------------------------
# GDP growth
# ---------------------------------------------------------------------------
with tab_gdp:
    if gdp_q is None or gdp_q.empty:
        st.info("GDP data is not loaded yet. Add a BEA_API_KEY secret and run the workflow.")
    else:
        gq = gdp_q[(gdp_q["date"].dt.date >= start) & (gdp_q["date"].dt.date <= end)]
        st.subheader("Real GDP growth")
        st.caption("Percent change from the previous quarter, seasonally adjusted annual rate.")
        st.plotly_chart(signed_bars(gq["quarter"], gq["gdp_growth"], "Percent", ".1f", "GDP growth"),
                        key="gdp")

        if contrib is None or contrib.empty:
            st.info("Industry contributions are not loaded yet.")
        else:
            st.subheader("Is growth broad or narrow?")
            quarters = sorted(contrib["quarter"].unique(), reverse=True)
            q = st.selectbox("Quarter", quarters, index=0)
            row = gdp_q.loc[gdp_q["quarter"] == q].iloc[0]
            k1, k2, k3 = st.columns(3)
            k1.metric("Growth from all industries", f"{row['industry_total']:.1f}%",
                      help="Sum of the 22 industry contributions, in percentage points.")
            k2.metric("Industries growing", f"{int(row['industries_growing'])} of {int(row['industries_reported'])}")
            k3.metric("Share of growth from top three",
                      f"{row['top3_share_pct']:.0f}%" if pd.notna(row["top3_share_pct"]) else "n/a",
                      help="Not shown when total growth is zero or negative. "
                           "Above 100% means the other industries pulled growth down.")

            qc = contrib[contrib["quarter"] == q].sort_values("contribution", ascending=False)
            st.caption(f"Each industry's contribution to real GDP growth in {q}, in percentage points.")
            st.plotly_chart(signed_bars(qc["industry"], qc["contribution"], "Percentage points",
                                        ".2f", "Contribution", height=620, horizontal=True),
                            key="contrib")

            trend = gq.dropna(subset=["breadth_pct"])
            left, right = st.columns(2)
            with left:
                st.markdown("**Breadth: share of industries growing**")
                st.plotly_chart(line_chart(trend, {"breadth_pct": ("Breadth", GREEN)}, "Percent",
                                           ".0f", height=280), key="breadth")
            with right:
                st.markdown("**Concentration: share of growth from top three**")
                st.plotly_chart(line_chart(trend, {"top3_share_pct": ("Top three", PURPLE)},
                                           "Percent", ".0f", height=280), key="conc")
            st.caption("BEA publishes industry detail later than the first GDP estimate, "
                       "so the newest quarter can appear above before its industry breakdown.")
        with st.expander("View the data behind these charts"):
            st.dataframe(gq.drop(columns=["date"]).iloc[::-1], hide_index=True, key="t_gdp")

# ---------------------------------------------------------------------------
# Wages and slack
# ---------------------------------------------------------------------------
with tab_wages:
    st.subheader("Are wages keeping pace with prices?")
    st.caption("Year-over-year change in average hourly earnings and in the CPI.")
    st.plotly_chart(line_chart(m, {"ahe_yoy": ("Wage growth", BLUE),
                                   "cpi_yoy": ("Inflation", ORANGE)}, "Percent"), key="wage_vs_cpi")
    st.subheader("Real wage growth")
    st.caption("Wage growth minus inflation. Above zero, pay is rising faster than prices.")
    st.plotly_chart(signed_bars(m["date"], m["real_wage_growth"], "Percentage points", ".1f",
                                "Real wage growth"), key="real_wage")

    left, right = st.columns(2)
    with left:
        st.subheader("Unemployment and underemployment")
        st.plotly_chart(line_chart(m, {"unemployment": ("U-3 unemployment", PINK),
                                       "u6": ("U-6 underemployment", PURPLE)}, "Percent"), key="u3u6")
    with right:
        st.subheader("Labor force participation")
        st.plotly_chart(line_chart(m, {"participation": ("Participation rate", GREEN)}, "Percent"),
                        key="lfpr")
    table_view(m, {"ahe_yoy": "Wage growth (%)", "cpi_yoy": "Inflation (%)",
                   "real_wage_growth": "Real wage growth (pts)", "u6": "U-6 (%)",
                   "participation": "Participation (%)"}, "t_wages")

st.divider()
st.caption(
    "Sources: [BLS Public Data API](https://www.bls.gov/developers/) and "
    "[BEA Data API](https://apps.bea.gov/api/). This product uses the BEA Data API "
    "but is not endorsed or certified by BEA."
)
