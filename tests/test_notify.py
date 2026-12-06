"""Tests for the email notifications (no real email is sent)."""

import json
import shutil

import pytest

import collect_bls
import collect_claims
import config
import notify
import process
from tests import fake_api


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    shutil.rmtree(config.DATA_DIR, ignore_errors=True)
    config.DATA_DIR.mkdir(parents=True)
    monkeypatch.setattr(notify, "STATE_FILE", tmp_path / "before.json")
    for k in ("SMTP_USERNAME", "SMTP_PASSWORD", "EMAIL_TO", "EMAIL_REPLY_TO", "EMAIL_FROM",
              "EMAIL_API_URL", "EMAIL_SOURCE", "EMAIL_SENDER_NAME",
              "GITHUB_STEP_SUMMARY", "NOTIFY_RUN_REPORT"):
        monkeypatch.delenv(k, raising=False)


def load_data(monkeypatch, end_month, claims_end, revise=None):
    monkeypatch.setattr(collect_bls, "fetch_bls",
                        lambda *a, **k: fake_api.bls_response(end_month=end_month, overrides=revise or {}))
    monkeypatch.setattr(collect_claims, "fetch_series",
                        lambda sid, start: fake_api.fred_csv(sid, end=claims_end,
                                                             base=220000 if sid == "ICSA" else 1.9e6))
    collect_bls.main()
    collect_claims.main()
    process.main()


def test_new_month_and_week_are_described(monkeypatch):
    load_data(monkeypatch, end_month=10, claims_end="2026-11-21")
    before = notify.current_state()
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28")
    after = notify.current_state()
    lines = notify.describe_changes(before, after)
    assert any(l.startswith("New jobs report for November 2026") for l in lines)
    assert any("week ending Nov 28, 2026" in l for l in lines)
    assert not any("Revised" in l for l in lines)


def test_revision_without_new_period(monkeypatch):
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28")
    before = notify.current_state()
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28", revise={("nonfarm", "2026-10"): 999.0})
    lines = notify.describe_changes(before, notify.current_state())
    assert lines == ["Revised earlier figures in monthly.csv (no new period)."]


def test_no_changes_report(monkeypatch):
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28")
    state = notify.current_state()
    subject, body = notify.build_report(state, state, {"bls": "success", "claims": "success"}, committed=False)
    assert subject == "Econ dashboard check: no new data"
    assert "Nothing new since the last check" in body


def test_failed_step_in_report(monkeypatch):
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28")
    state = notify.current_state()
    subject, body = notify.build_report(state, state, {"bls": "failure", "claims": "success"}, committed=False)
    assert subject == "Econ dashboard check: 1 step failed"
    assert "BLS jobs, wages, and inflation: FAILED" in body


def test_snapshot_report_and_update_commands(monkeypatch, capsys):
    load_data(monkeypatch, end_month=10, claims_end="2026-11-21")
    assert notify.main(["notify.py", "snapshot"]) == 0
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28")
    monkeypatch.setenv("COMMITTED", "true")
    monkeypatch.setenv("OUTCOMES", "bls=success, claims=success, rates=skipped")
    assert notify.main(["notify.py", "report"]) == 0
    out = capsys.readouterr().out
    assert "Econ dashboard check: 3 updates found" in out and "Email not configured" in out
    assert "New inflation reading for November 2026" in out
    monkeypatch.setenv("SKIP_SITE_CHECK", "true")
    assert notify.main(["notify.py", "update"]) == 0
    out = capsys.readouterr().out
    assert "Econ dashboard updated: jobs report, jobless claims" in out
    assert "Summary of updates:" in out
    assert config.DASHBOARD_URL in out


def test_run_report_can_be_turned_off(monkeypatch, capsys):
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28")
    notify.main(["notify.py", "snapshot"])
    monkeypatch.setenv("NOTIFY_RUN_REPORT", "false")
    assert notify.main(["notify.py", "report"]) == 0
    assert "turned off" in capsys.readouterr().out


class FakeSMTP:
    sent = []

    def __init__(self, server, port, **kwargs):
        self.server, self.port = server, port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        assert user == "me@example.com" and password == "app-password"

    def send_message(self, msg):
        FakeSMTP.sent.append((self.server, self.port, msg))


@pytest.mark.parametrize("port, cls", [("465", "SMTP_SSL"), ("587", "SMTP")])
def test_send_email_over_smtp(monkeypatch, tmp_path, port, cls):
    FakeSMTP.sent.clear()
    monkeypatch.setattr(notify.smtplib, cls, FakeSMTP)
    monkeypatch.setenv("SMTP_USERNAME", "me@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password")
    monkeypatch.setenv("EMAIL_TO", "you@example.com")
    monkeypatch.setenv("SMTP_PORT", port)
    monkeypatch.setenv("EMAIL_REPLY_TO", "reply@example.edu")
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert notify.send_email("Subject line", "Body text") == "sent"
    server, used_port, msg = FakeSMTP.sent[0]
    assert (server, used_port) == ("smtp.gmail.com", int(port))
    assert msg["To"] == "you@example.com" and msg["Subject"] == "Subject line"
    assert msg["From"] == "Econ dashboard <me@example.com>"
    assert msg["Reply-To"] == "reply@example.edu"
    assert "Body text" in summary.read_text()


def test_check_site(monkeypatch):
    class R:
        status_code, text = 200, "ok"
    monkeypatch.setattr(notify.requests, "get", lambda url, timeout: R())
    assert "was up" in notify.check_site("https://example.streamlit.app", settle=0, wait=0)
    def down(url, timeout):
        raise notify.requests.ConnectionError("down")
    monkeypatch.setattr(notify.requests, "get", down)
    assert "did not answer" in notify.check_site("https://example.streamlit.app", settle=0, attempts=2, wait=0)


def test_routine_raw_change_sends_no_update(monkeypatch, capsys):
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28")
    notify.main(["notify.py", "snapshot"])
    # A raw-only change (like the Fed's target for a weekend day) leaves processed data alone.
    raw = config.BLS_RAW_FILE
    raw.write_text(raw.read_text() + "")
    monkeypatch.setenv("COMMITTED", "true")
    monkeypatch.setenv("OUTCOMES", "bls=success,claims=success")
    notify.main(["notify.py", "report"])
    out = capsys.readouterr().out
    assert "Econ dashboard check: no new data" in out and "Only routine raw data was saved" in out
    monkeypatch.setenv("SKIP_SITE_CHECK", "true")
    notify.main(["notify.py", "update"])
    assert "no update email" in capsys.readouterr().out


def test_send_email_via_web_service(monkeypatch):
    calls = []

    class R:
        status_code, text = 200, '{"status": "sent"}'

    def fake_get(url, params, timeout):
        calls.append((url, params))
        return R()

    monkeypatch.setattr(notify.requests, "get", fake_get)
    monkeypatch.setenv("EMAIL_API_URL", "https://example.execute-api.us-east-2.amazonaws.com/default/Mailer")
    monkeypatch.setenv("EMAIL_SOURCE", "sender@example.com")
    monkeypatch.setenv("EMAIL_TO", "one@example.edu, two@example.edu")
    assert notify.send_email("Econ dashboard check: no new data", "Body text") == "sent"
    assert [p["email"] for _, p in calls] == ["one@example.edu", "two@example.edu"]
    first = calls[0][1]
    assert first["subject"] == "Econ dashboard check: no new data" and first["body"] == "Body text"
    assert first["source"] == "sender@example.com" and first["from"] == "Econ dashboard"


def test_web_service_error_is_raised(monkeypatch):
    class R:
        status_code, text = 500, "boom"
    monkeypatch.setattr(notify.requests, "get", lambda url, params, timeout: R())
    monkeypatch.setenv("EMAIL_API_URL", "https://example.com/mail")
    monkeypatch.setenv("EMAIL_SOURCE", "sender@example.com")
    monkeypatch.setenv("EMAIL_TO", "one@example.edu")
    with pytest.raises(RuntimeError):
        notify.send_email("Subject", "Body")


def test_web_service_takes_priority_over_smtp(monkeypatch):
    monkeypatch.setenv("EMAIL_TO", "one@example.edu")
    monkeypatch.setenv("SMTP_USERNAME", "me@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "x")
    assert notify.email_method() == "smtp"
    monkeypatch.setenv("EMAIL_API_URL", "https://example.com/mail")
    monkeypatch.setenv("EMAIL_SOURCE", "sender@example.com")
    assert notify.email_method() == "api"


def load_debt(monkeypatch, end):
    import collect_debt
    pages = fake_api.treasury_debt_pages(end=end)
    monkeypatch.setattr(collect_debt, "fetch_debt_page", lambda n: pages[n - 1])
    monkeypatch.setattr(collect_debt, "fetch_series", lambda sid, start: fake_api.fred_debt_gdp_csv(sid))
    monkeypatch.setattr(collect_debt.time, "sleep", lambda s: None)
    collect_debt.main()
    process.main()


def test_new_debt_day_is_described(monkeypatch):
    load_data(monkeypatch, end_month=11, claims_end="2026-11-28")
    load_debt(monkeypatch, end="2026-12-02")
    before = notify.current_state()
    load_debt(monkeypatch, end="2026-12-03")
    after = notify.current_state()
    lines = notify.describe_changes(before, after)
    assert len(lines) == 1, lines                     # no stray "revised" lines for the debt files
    assert lines[0].startswith("Federal debt on Dec 3, 2026: $48.12 trillion, +$5.0 billion since Dec 2, 2026")
    assert "+$1.30 trillion added over the last 12 months" in lines[0]
    subject, _ = notify.build_update(before, after, "ok")
    assert subject == "Econ dashboard updated: federal debt"
    assert "(about $3.6 billion a day)" in lines[0]
