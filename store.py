"""Keep a history of the economic data in Firebase (Cloud Firestore, free Spark plan).

Each update run compares the raw files it just collected with the last committed copy and
writes three kinds of records:

  snapshots/<YYYY-MM-DD HH:MM>   what the run saw: latest period and row count of every
                                 source, how many new periods and revisions it found, and
                                 the headline numbers on the dashboard that day
  releases/<id>                  each newly released value (a new month, quarter, week or day)
  revisions/<id>                 each released value that changed later: old value, new
                                 value, and when the change was found

Without the FIREBASE_SERVICE_ACCOUNT secret every function does nothing, so the dashboard
and its updates keep working on their own.

Run:  python store.py            (compare data/raw with the last commit and write to Firestore)
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"

# Columns that identify one released value in each raw file; the other numeric columns
# are the values. Files not listed here (the auction calendar) are not tracked.
KEYS = {
    "bea_gdp_raw.csv": ["quarter"],
    "bea_industry_raw.csv": ["quarter", "industry_code"],
    "bls_raw.csv": ["key", "date"],
    "claims_raw.csv": ["key", "date"],
    "debt_gdp_raw.csv": ["key", "date"],
    "debt_raw.csv": ["date"],
    "rates_raw.csv": ["key", "date"],
    "tech_raw.csv": ["key", "date"],
    "treasury_curve_raw.csv": ["date"],
    "valuation_raw.csv": ["key", "date"],
}
BULK = 500           # more new values than this in one run means a full reload
PERIOD = {"bea_gdp_raw.csv": "quarter", "bea_industry_raw.csv": "quarter"}

_db = None


def db():
    """The Firestore client, or None when the secret is not set."""
    global _db
    if _db is None:
        raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
        if not raw:
            return None
        import firebase_admin
        from firebase_admin import credentials, firestore
        info = json.loads(raw)
        app = firebase_admin.initialize_app(credentials.Certificate(info))
        _db = firestore.client(app)
    return _db


def _read(text: str | None, name: str) -> pd.DataFrame | None:
    if not text:
        return None
    keys = KEYS[name]
    df = pd.read_csv(io.StringIO(text), dtype={k: str for k in keys})
    return df


def _values(df: pd.DataFrame, name: str) -> list[str]:
    keys = KEYS[name]
    return [c for c in df.columns if c not in keys and pd.api.types.is_numeric_dtype(df[c])]


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else round(f, 6)


def compare(old: pd.DataFrame | None, new: pd.DataFrame | None, name: str):
    """New released values and revised values between two copies of one raw file."""
    if new is None:
        return [], []
    keys, vals = KEYS[name], _values(new, name)
    n = new.set_index(keys)[vals]
    n = n[~n.index.duplicated(keep="last")]
    if old is None:
        o = n.iloc[0:0]
    else:
        o = old.set_index(keys)[[c for c in vals if c in old.columns]]
        o = o[~o.index.duplicated(keep="last")]
    releases, revisions = [], []
    added = n.index.difference(o.index)
    for idx in added:
        row = n.loc[idx]
        for c in vals:
            v = _num(row[c])
            if v is not None:
                releases.append({"file": name, **_key(keys, idx), "column": c, "value": v})
    common = n.index.intersection(o.index)
    for c in vals:
        if c not in o.columns:
            continue
        a, b = o.loc[common, c], n.loc[common, c]
        diff = ~((a == b) | (a.isna() & b.isna())) & ~(a.isna() & b.notna())
        for idx in common[diff.to_numpy()]:
            ov, nv = _num(a.loc[idx]), _num(b.loc[idx])
            if ov is None or nv is None or abs(ov - nv) < 1e-9:
                continue
            revisions.append({"file": name, **_key(keys, idx), "column": c, "old": ov, "new": nv,
                              "change": round(nv - ov, 6)})
    return releases, revisions


def _key(keys, idx) -> dict:
    idx = idx if isinstance(idx, tuple) else (idx,)
    return {k: str(v) for k, v in zip(keys, idx)}


def _doc_id(rec: dict, extra: str = "") -> str:
    base = "|".join(f"{k}={v}" for k, v in sorted(rec.items()) if k not in ("old", "new", "change", "value",
                                                                            "found_at"))
    return hashlib.sha1((base + extra).encode()).hexdigest()[:24]


def git_text(rev: str, path: str) -> str | None:
    try:
        return subprocess.run(["git", "show", f"{rev}:{path}"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout
    except subprocess.CalledProcessError:
        return None


def headline() -> dict:
    """The dashboard's headline numbers today, from the processed monthly file."""
    out = {}
    p = ROOT / "data" / "processed" / "monthly.csv"
    if p.exists():
        m = pd.read_csv(p)
        for col in ("payroll_change", "unemployment_rate", "cpi_yoy", "core_cpi_yoy", "wage_growth"):
            if col in m:
                s = m[["date", col]].dropna()
                if len(s):
                    out[col] = {"period": str(s.iloc[-1]["date"])[:10], "value": _num(s.iloc[-1][col])}
    meta = ROOT / "data" / "metadata.json"
    if meta.exists():
        out["sources"] = {k: v.get("latest_period") for k, v in json.loads(meta.read_text()).items()}
    return out


def diff_texts(old: dict, new: dict):
    """Compare two sets of raw-file texts; return per-file stats, releases and revisions."""
    stats, releases, revisions = {}, [], []
    for name in KEYS:
        o, n = _read(old.get(name), name), _read(new.get(name), name)
        rel, rev = compare(o, n, name)
        releases += rel
        revisions += rev
        if n is not None:
            pcol = PERIOD.get(name, "date")
            stats[name.replace("_raw.csv", "")] = {
                "rows": int(len(n)), "latest": str(n[pcol].max()) if pcol in n else None,
                "new_values": len(rel), "revisions": len(rev)}
    return stats, releases, revisions


def write(stamp: str, stats: dict, releases: list, revisions: list, head: dict | None = None,
          seed: bool = False) -> None:
    client = db()
    if client is None:
        print("FIREBASE_SERVICE_ACCOUNT is not set; nothing written to Firebase.")
        return
    batch, n = client.batch(), 0

    def put(col, doc_id, data):
        nonlocal batch, n
        batch.set(client.collection(col).document(doc_id), data)
        n += 1
        if n % 450 == 0:
            batch.commit()
            batch = client.batch()

    put("snapshots", stamp.replace("/", "-"), {
        "run_at": stamp, "sources": stats, "headline": head or {},
        "new_values": 0 if seed else len(releases), "revisions": len(revisions),
        "bulk_load": bool(seed or len(releases) > BULK)})
    # A source added or reloaded in full brings thousands of old values at once; those are
    # history, not releases, and writing them would use up the free plan's daily writes.
    bulk = len(releases) > BULK
    if not seed and not bulk:
        for r in releases:
            put("releases", _doc_id(r), {**r, "found_at": stamp})
    for r in revisions:
        put("revisions", _doc_id(r, stamp), {**r, "found_at": stamp})
    batch.commit()
    print(f"Firebase: snapshot {stamp}, {len(releases)} new values{' (bulk load, not stored one by one)' if seed or bulk else ''}, "
          f"{len(revisions)} revisions.")


def main() -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    old = {name: git_text("HEAD", f"data/raw/{name}") for name in KEYS}
    new = {name: (RAW / name).read_text() if (RAW / name).exists() else None for name in KEYS}
    stats, rel, rev = diff_texts(old, new)
    print(f"{len(rel)} new values and {len(rev)} revisions since the last commit.")
    for r in rev[:20]:
        print("  revised:", r)
    write(stamp, stats, rel, rev, headline())


if __name__ == "__main__":
    main()
