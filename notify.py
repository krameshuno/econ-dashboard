"""Email notifications for the data workflow.

The workflow calls this script three times:

    python notify.py snapshot   before collecting: save the latest values on file
    python notify.py report     after every run: email what was checked and what changed
    python notify.py update     only when new data was committed: wait for the dashboard to
                                redeploy, then email a summary of the new numbers

Email settings come from environment variables (GitHub repository secrets).

Option 1, an email web service (used when EMAIL_API_URL is set): one GET request per
recipient with name, email, subject, body, from, and source parameters.
    EMAIL_API_URL                  the service's URL (keep it secret: it sends without a login)
    EMAIL_SOURCE                   sender address the service sends from
    EMAIL_SENDER_NAME              sender name (default "Econ dashboard")
    EMAIL_TO                       recipient address(es), comma-separated (required)

Option 2, SMTP (for example Gmail with an app password):
    SMTP_USERNAME, SMTP_PASSWORD   login for the sending account
    EMAIL_TO                       recipient address(es), comma-separated
    SMTP_SERVER, SMTP_PORT         default smtp.gmail.com and 465 (use 587 for STARTTLS)
    EMAIL_FROM                     default "Econ dashboard <SMTP_USERNAME>"
    EMAIL_REPLY_TO                 optional Reply-To address
    NOTIFY_RUN_REPORT              "false" turns off the after-every-run email

Without either option configured, nothing is emailed: the message is printed and added
to the run's summary page instead.
"""

from __future__ import annotations

import hashlib
import json
import os
import smtplib
import ssl
import sys
import time
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
import requests

import config

STATE_FILE = Path(os.environ.get("NOTIFY_STATE", "/tmp/econ_dashboard_before.json"))
DASHBOARD_URL = os.environ.get("DASHBOARD_URL", config.DASHBOARD_URL)

SOURCES = {          # metadata key -> (step id in the workflow, plain name)
    "bls": ("bls", "BLS jobs, wages, and inflation"),
    "claims": ("claims", "Weekly jobless claims"),
    "rates": ("rates", "Fed funds rate and Treasury yields"),
    "valuation": ("valuation", "Buffett Indicator inputs"),
    "bea_gdp": ("bea", "BEA GDP"),
    "bea_industry": ("bea", "BEA GDP by industry"),
    "debt": ("debt", "Federal debt (Treasury, daily)"),
    "debt_gdp": ("debt", "Debt-to-GDP (quarterly)"),
    "treasury_curve": ("treasury", "Treasury yield curve and auctions"),
    "tech": ("tech", "Job openings (JOLTS, Indeed) and tech employment"),
    "adp": ("adp", "ADP private payrolls (via FRED)"),
}


# ---------------------------------------------------------------------------
# What is on file now
# ---------------------------------------------------------------------------
def _read(path: Path, **kw) -> pd.DataFrame | None:
    return pd.read_csv(path, **kw) if path.exists() else None


def _last(df: pd.DataFrame | None, col: str):
    """(date, value) of the latest non-missing value, or (None, None)."""
    if df is None or col not in df:
        return None, None
    s = df[["date", col]].dropna()
    return (None, None) if s.empty else (str(s["date"].iloc[-1]), float(s[col].iloc[-1]))


def _prev(df: pd.DataFrame | None, col: str):
    if df is None or col not in df:
        return None
    s = df[col].dropna()
    return float(s.iloc[-2]) if len(s) > 1 else None


def _hash(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.exists() else None


def current_state() -> dict:
    """The latest value of each headline number, plus a fingerprint of each data file."""
    meta = json.loads(config.METADATA_FILE.read_text()) if config.METADATA_FILE.exists() else {}
    m = _read(config.MONTHLY_FILE)
    c = _read(config.CLAIMS_FILE)
    r = _read(config.RATES_FILE)
    g = _read(config.GDP_QUARTERLY_FILE)
    e = _read(config.VALUATION_ESTIMATE_FILE)
    vq = _read(config.VALUATION_FILE)
    ds = _read(config.DEBT_SUMMARY_FILE)
    dg = _read(config.DEBT_GDP_FILE)

    state = {"latest": {k: v.get("latest_period") for k, v in meta.items()}, "values": {}, "files": {}}
    vals = state["values"]
    for col in ("payroll_change", "unemployment", "ahe_yoy", "cpi_yoy", "cpi_core_yoy"):
        d, v = _last(m, col)
        vals[col] = {"date": d, "value": v, "prev": _prev(m, col)}
    for col in ("initial_claims", "initial_claims_4wk", "continued_claims"):
        d, v = _last(c, col)
        vals[col] = {"date": d, "value": v, "prev": _prev(c, col)}
    for col in ("fed_lower", "fed_upper", "effr", "y2", "y10", "spread_10y2y"):
        d, v = _last(r, col)
        vals[col] = {"date": d, "value": v, "prev": _prev(r, col)}
    if g is not None and g["gdp_growth"].notna().any():
        gg = g.dropna(subset=["gdp_growth"])
        vals["gdp_growth"] = {"date": gg["quarter"].iloc[-1], "value": float(gg["gdp_growth"].iloc[-1]),
                              "prev": float(gg["gdp_growth"].iloc[-2]) if len(gg) > 1 else None}
    if e is not None and not e.empty:
        vals["buffett_estimate"] = {"date": str(e["as_of"].iloc[0]), "value": float(e["buffett_pct"].iloc[0]),
                                    "prev": None}
    if vq is not None and not vq.empty:
        vals["buffett_official"] = {"date": vq["quarter"].iloc[-1], "value": float(vq["buffett_pct"].iloc[-1]),
                                    "prev": None}
    if ds is not None and not ds.empty:
        row = ds.iloc[0]
        vals["debt"] = {k: (None if pd.isna(row.get(k)) else (str(row[k]) if k in ("as_of", "prev_date")
                                                                else float(row[k])))
                        for k in ("as_of", "prev_date", "total_b", "change_day_b", "added_12m_b",
                                  "per_day_b", "debt_gdp_est_pct")}
    if dg is not None and dg["debt_gdp_total"].notna().any():
        dq = dg.dropna(subset=["debt_gdp_total"]).iloc[-1]
        vals["debt_gdp"] = {"date": dq["quarter"], "value": float(dq["debt_gdp_total"]),
                            "public": None if pd.isna(dq["debt_gdp_public"]) else float(dq["debt_gdp_public"])}
    for path in sorted(config.PROCESSED_DIR.glob("*.csv")):
        state["files"][path.name] = _hash(path)
    return state


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------
def _month(d: str) -> str:
    return pd.Timestamp(d).strftime("%B %Y")


def _money(billions: float) -> str:
    """Signed $ billions as +$X.XX trillion or +$XX billion."""
    sign = "+" if billions >= 0 else "-"
    b = abs(billions)
    return f"{sign}${b / 1000:,.2f} trillion" if b >= 1000 else f"{sign}${b:,.1f} billion"


def _day(d: str) -> str:
    t = pd.Timestamp(d)
    return f"{t:%b} {t.day}, {t.year}"


def describe_changes(before: dict, after: dict) -> list[str]:
    """Plain-language lines for every new period or revision between two states."""
    lines = []
    lb, la = before.get("latest", {}), after.get("latest", {})
    v = after.get("values", {})
    vb = before.get("values", {})

    def new_period(key):
        return la.get(key) and la.get(key) != lb.get(key)

    if new_period("bls"):
        pc, u, w = v["payroll_change"], v["unemployment"], v["ahe_yoy"]
        u_chg = f" ({u['value'] - u['prev']:+.1f} pts)" if u["prev"] is not None else ""
        lines.append(f"New jobs report for {_month(la['bls'])}: payrolls {pc['value']:+,.0f}K, "
                     f"unemployment {u['value']:.1f}%{u_chg}, wage growth {w['value']:.1f}% from a year earlier.")
    cpi_b, cpi_a = (vb.get("cpi_yoy") or {}).get("date"), (v.get("cpi_yoy") or {}).get("date")
    if cpi_a and cpi_a != cpi_b:
        lines.append(f"New inflation reading for {_month(cpi_a)}: CPI {v['cpi_yoy']['value']:.1f}% from a year "
                     f"earlier, core {v['cpi_core_yoy']['value']:.1f}%.")
    if new_period("claims"):
        ic = v["initial_claims"]
        chg = f", {(ic['value'] - ic['prev']) / 1000:+,.0f}K from the week before" if ic["prev"] is not None else ""
        lines.append(f"New weekly claims (week ending {_day(la['claims'])}): {ic['value'] / 1000:,.0f}K initial "
                     f"claims{chg}; 4-week average {v['initial_claims_4wk']['value'] / 1000:,.0f}K.")
    if new_period("rates"):
        y10, y2, sp = v["y10"], v["y2"], v["spread_10y2y"]
        fed_b = ((vb.get("fed_lower") or {}).get("value"), (vb.get("fed_upper") or {}).get("value"))
        fed_a = (v["fed_lower"]["value"], v["fed_upper"]["value"])
        lines.append(f"Interest rates through {_day(la['rates'])}: 10-year {y10['value']:.2f}%, 2-year "
                     f"{y2['value']:.2f}%, spread {sp['value']:+.2f} pts "
                     f"({'inverted' if sp['value'] < 0 else 'not inverted'}).")
        if fed_b[0] is not None and fed_a != fed_b:
            move = fed_a[1] - fed_b[1]
            lines.append(f"The Fed {'raised' if move > 0 else 'cut'} its target range by {abs(move):.2f} points "
                         f"to {fed_a[0]:.2f}–{fed_a[1]:.2f}%.")
    if new_period("bea_gdp"):
        gg = v["gdp_growth"]
        lines.append(f"New GDP estimate for {gg['date']}: real GDP grew {gg['value']:.1f}% (annual rate).")
    if new_period("bea_industry"):
        lines.append(f"BEA published GDP by industry for {la['bea_industry']}; the Insights tab's "
                     f"broad-or-narrow verdict now uses it.")
    if new_period("valuation"):
        bo = v["buffett_official"]
        lines.append(f"New official Buffett Indicator for {bo['date']}: {bo['value']:.0f}% of GDP.")
    eb, ea = (vb.get("buffett_estimate") or {}).get("value"), (v.get("buffett_estimate") or {}).get("value")
    if ea is not None and eb is not None and round(ea, 1) != round(eb, 1):
        lines.append(f"Buffett Indicator estimate now {ea:.0f}% of GDP (was {eb:.0f}%).")

    if new_period("debt") and v.get("debt"):
        d = v["debt"]
        day = f", {_money(d['change_day_b'])} since {_day(d['prev_date'])}" if d.get("change_day_b") is not None else ""
        pace = (f"; {_money(d['added_12m_b'])} added over the last 12 months (about "
                f"{_money(d['per_day_b']).lstrip('+')} a day)" if d.get("added_12m_b") is not None else "")
        ratio = f". Debt-to-GDP is about {d['debt_gdp_est_pct']:.0f}%" if d.get("debt_gdp_est_pct") is not None else ""
        lines.append(f"Federal debt on {_day(d['as_of'])}: ${d['total_b'] / 1000:,.2f} trillion{day}{pace}{ratio}.")
    if new_period("tech"):
        lines.append(f"New tech job data (software postings on Indeed through {_day(la['tech'])}).")
    if new_period("debt_gdp") and v.get("debt_gdp"):
        g = v["debt_gdp"]
        pub = f" (debt held by the public {g['public']:.1f}%)" if g.get("public") is not None else ""
        lines.append(f"New official debt-to-GDP for {g['date']}: {g['value']:.1f}%{pub}.")

    # Files that changed without a new period: revisions to earlier data.
    revised = [name for name, h in after.get("files", {}).items()
               if before.get("files", {}).get(name) not in (None, h)]
    period_files = {"bls": "monthly.csv", "claims": "claims_weekly.csv", "rates": "rates_daily.csv",
                    "bea_gdp": "gdp_quarterly.csv", "bea_industry": "gdp_contributions.csv",
                    "valuation": "buffett_quarterly.csv", "debt_gdp": "debt_gdp_quarterly.csv",
                    "tech": "tech_monthly.csv"}
    explained = {f for k, f in period_files.items() if new_period(k)} | {"buffett_estimate.csv", "debt_summary.csv"}
    if new_period("debt"):
        explained |= {"debt_daily.csv", "debt_monthly.csv"}
    if new_period("bea_gdp"):
        explained.add("gdp_contributions.csv")
    if new_period("tech"):
        explained |= {"tech_postings_daily.csv", "job_types_monthly.csv", "job_types_latest.csv",
                     "jolts_industry_monthly.csv"}
    for name in revised:
        if name not in explained:
            lines.append(f"Revised earlier figures in {name} (no new period).")
    new_files = [n for n in after.get("files", {}) if n not in before.get("files", {})]
    for name in new_files:
        lines.append(f"New data file added: {name}.")
    return lines


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------
def _recipients() -> list[str]:
    return [a.strip() for a in os.environ.get("EMAIL_TO", "").split(",") if a.strip()]


def email_method() -> str | None:
    if not _recipients():
        return None
    if os.environ.get("EMAIL_API_URL") and os.environ.get("EMAIL_SOURCE"):
        return "api"
    if os.environ.get("SMTP_USERNAME") and os.environ.get("SMTP_PASSWORD"):
        return "smtp"
    return None


def email_configured() -> bool:
    return email_method() is not None


def send_via_api(subject: str, body: str) -> None:
    """Send through the email web service: one request per recipient."""
    sender = os.environ.get("EMAIL_SENDER_NAME") or "Econ dashboard"
    for address in _recipients():
        params = {
            "name": sender,
            "email": address,
            "subject": subject,
            "body": body,
            "from": sender,
            "source": os.environ["EMAIL_SOURCE"],
        }
        response = requests.get(os.environ["EMAIL_API_URL"], params=params, timeout=30)
        if response.status_code >= 400:
            raise RuntimeError(f"Email service returned HTTP {response.status_code} for {address}: "
                               f"{response.text[:200]}")
        print(f"Email service accepted the message for {address}.")


def send_email(subject: str, body: str) -> str:
    """Send a plain-text email, or print it when email is not set up. Returns what happened."""
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write(f"### {subject}\n\n```\n{body}\n```\n\n")
    method = email_method()
    if method is None:
        print(f"Email not configured (add EMAIL_API_URL, EMAIL_SOURCE, and EMAIL_TO secrets).\n\n{subject}\n\n{body}")
        return "printed"
    if method == "api":
        send_via_api(subject, body)
        return "sent"
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("EMAIL_FROM") or f"Econ dashboard <{os.environ['SMTP_USERNAME']}>"
    msg["To"] = os.environ["EMAIL_TO"]
    if os.environ.get("EMAIL_REPLY_TO"):
        msg["Reply-To"] = os.environ["EMAIL_REPLY_TO"]
    msg.set_content(body)
    server = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(server, port, context=context, timeout=30) as smtp:
            smtp.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(server, port, timeout=30) as smtp:
            smtp.starttls(context=context)
            smtp.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(msg)
    print(f"Email sent to {msg['To']}: {subject}")
    return "sent"


def _outcomes() -> dict:
    """Step outcomes passed in by the workflow, e.g. OUTCOMES='bls=success,claims=failure'."""
    pairs = [p.split("=", 1) for p in os.environ.get("OUTCOMES", "").split(",") if "=" in p]
    return {k.strip(): v.strip() for k, v in pairs}


def build_report(before: dict, after: dict, outcomes: dict, committed: bool) -> tuple[str, str]:
    changes = describe_changes(before, after)
    failed = sorted({name for _, (step, name) in SOURCES.items() if outcomes.get(step) == "failure"})
    if outcomes.get("process") == "failure":
        failed.append("Processing")
    if failed:
        subject = f"Econ dashboard check: {len(failed)} step{'s' if len(failed) != 1 else ''} failed"
    elif changes:
        subject = f"Econ dashboard check: {len(changes)} update{'s' if len(changes) != 1 else ''} found"
    else:
        subject = "Econ dashboard check: no new data"
    when = pd.Timestamp.now(tz="America/New_York")
    lines = [f"Data check finished {when:%a %b} {when.day}, {when:%Y at %-I:%M %p} Eastern.", ""]
    lines.append("Sources checked:")
    for key, (step, name) in SOURCES.items():
        status = outcomes.get(step, "not run")
        status = {"success": "checked", "failure": "FAILED", "skipped": "skipped"}.get(status, status)
        latest = after.get("latest", {}).get(key) or "none"
        new = " (new)" if after.get("latest", {}).get(key) != before.get("latest", {}).get(key) else ""
        lines.append(f"  - {name}: {status}; latest on file {latest}{new}")
    lines.append("")
    if changes:
        lines.append("What changed:")
        lines += [f"  - {c}" for c in changes]
        lines.append("")
        lines.append("The new data was committed to GitHub; a separate email confirms the dashboard update."
                     if committed else "Changes were found but not committed.")
    elif committed:
        lines.append("Only routine raw data was saved (for example, the Fed's target range for a "
                     "non-trading day). Nothing on the dashboard changed, so no update email was sent.")
    else:
        lines.append("Nothing new since the last check. The dashboard was left as it is.")
    if failed:
        lines.append("")
        lines.append("Failed steps: " + ", ".join(failed) + ". Open the run log for details.")
    if os.environ.get("RUN_URL"):
        lines += ["", f"Run log: {os.environ['RUN_URL']}"]
    return subject, "\n".join(lines)


def check_site(url: str, settle: int = 150, attempts: int = 6, wait: int = 30) -> str:
    """Best effort: give Streamlit time to redeploy from the new commit, then confirm the app answers.

    Streamlit Community Cloud redeploys on its own when the repository changes; this only
    checks that the app is up afterwards. It cannot see which commit the app is running.
    """
    time.sleep(settle)
    health = url.rstrip("/") + "/~/+/_stcore/health"
    for i in range(attempts):
        try:
            r = requests.get(health, timeout=20)
            if r.status_code == 200 and "ok" in r.text.lower():
                return (f"The dashboard was up {settle // 60}+ minutes after the commit, which is enough time "
                        f"for Streamlit to redeploy with the new data.")
        except requests.RequestException:
            pass
        if i < attempts - 1:
            time.sleep(wait)
    return ("The dashboard did not answer within a few minutes. Streamlit usually redeploys on its own; "
            "if the app was asleep, the first visit wakes it.")


def build_update(before: dict, after: dict, site_status: str) -> tuple[str, str]:
    changes = describe_changes(before, after)
    names = []
    la, lb = after.get("latest", {}), before.get("latest", {})
    labels = {"bls": "jobs report", "claims": "jobless claims", "rates": "interest rates",
              "bea_gdp": "GDP", "bea_industry": "GDP by industry", "valuation": "Buffett Indicator",
              "debt": "federal debt", "debt_gdp": "debt-to-GDP", "treasury_curve": "Treasury yield table",
              "tech": "job openings", "adp": "ADP private payrolls"}
    for key, label in labels.items():
        if la.get(key) and la.get(key) != lb.get(key):
            names.append(label)
    if not names and changes:
        names.append("revisions")
    subject = "Econ dashboard updated: " + (", ".join(names) if names else "new data")
    lines = ["The dashboard has new data.", "", "Summary of updates:"]
    lines += [f"  - {c}" for c in changes] or ["  - Data files changed (see the commit)."]
    lines += ["", site_status, "", f"Dashboard: {DASHBOARD_URL}"]
    if os.environ.get("COMMIT_URL"):
        lines.append(f"Commit: {os.environ['COMMIT_URL']}")
    return subject, "\n".join(lines)


# ---------------------------------------------------------------------------
def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "snapshot":
        STATE_FILE.write_text(json.dumps(current_state()))
        print(f"Saved the latest values to {STATE_FILE}")
        return 0
    before = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    after = current_state()
    committed = os.environ.get("COMMITTED", "").lower() == "true"
    if cmd == "report":
        if os.environ.get("NOTIFY_RUN_REPORT", "true").lower() == "false":
            print("Run report email turned off (NOTIFY_RUN_REPORT=false).")
            return 0
        send_email(*build_report(before, after, _outcomes(), committed))
        return 0
    if cmd == "update":
        if not describe_changes(before, after):
            print("Only routine raw data changed; nothing on the dashboard is different, so no update email.")
            return 0
        site = check_site(DASHBOARD_URL) if os.environ.get("SKIP_SITE_CHECK") != "true" else "Site check skipped."
        send_email(*build_update(before, after, site))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
