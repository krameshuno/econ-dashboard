"""Optional NRP-managed Milvus vector database sync for US Economy dashboard data.

Mirrors the same history written to Firebase (Cloud Firestore) by store.py:
  - snapshot        latest run stats, source periods, and headline metrics
  - release         each newly released data point since the last commit
  - revision        each revised value (old -> new) since the last commit
  - source_summary  compact latest summary of each processed dataset in data/processed/

Environment variables (GitHub Secrets or local .env):
    MILVUS_URI         optional, default: https://milvus.nrp-nautilus.io:50051
    MILVUS_USER        NRP Milvus username (required to sync)
    MILVUS_PASSWORD    NRP Milvus password (required to sync; generate in NRP portal)
    MILVUS_DB          optional, Milvus database name (group dashes -> underscores)
    MILVUS_COLLECTION  optional, default: econ_dashboard
    NRP_API_KEY        NRP LLM API key for /embeddings (required to sync)
    NRP_BASE_URL       optional, default: https://ellm.nrp-nautilus.io/v1
    NRP_EMBED_MODEL    optional; auto-discovers an embedding model from /models if unset

Without MILVUS_USER, MILVUS_PASSWORD, and NRP_API_KEY, exits 0 cleanly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

import store

ROOT = Path(__file__).resolve().parent
PROCESSED = ROOT / "data" / "processed"
RAW = ROOT / "data" / "raw"

DEFAULT_MILVUS_URI = "https://milvus.nrp-nautilus.io:50051"
DEFAULT_COLLECTION = "econ_dashboard"
DEFAULT_NRP_BASE = "https://ellm.nrp-nautilus.io/v1"
BATCH_SIZE = 32
MAX_TEXT_LEN = 7500


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_str(val: Any, default: str = "") -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    s = str(val).strip()
    return s if s and s.lower() != "nan" else default


def _doc_id(prefix: str, *parts: str) -> str:
    raw = "|".join([prefix, *parts])
    return f"{prefix}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]}"


def _truncate(text: str, limit: int = MAX_TEXT_LEN) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _make_record(rec_id: str, kind: str, source: str, period: str, text: str) -> dict[str, Any]:
    return {
        "id": rec_id[:128],
        "kind": _clean_str(kind)[:48],
        "source": _clean_str(source)[:64],
        "period": _clean_str(period)[:40],
        "text": _truncate(text.strip()),
    }


def _summarize_csv(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    df = pd.read_csv(path, low_memory=False)
    if df.empty:
        return None
    tail = df.tail(3)
    pcol = next((c for c in ("date", "quarter", "period", "week", "year", "term") if c in df.columns), None)
    latest = _clean_str(tail[pcol].iloc[-1]) if pcol else ""
    lines = [f"Processed dataset: {path.stem} ({len(df)} rows, latest period: {latest or 'n/a'})."]
    for _, row in tail.iterrows():
        parts = [f"{c}={_clean_str(v)}" for c, v in row.items() if _clean_str(v)][:18]
        lines.append("- " + ", ".join(parts))
    return _make_record(
        _doc_id("summary", path.stem),
        "source_summary",
        path.stem,
        latest,
        "\n".join(lines),
    )


def build_records() -> list[dict[str, Any]]:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    records: list[dict[str, Any]] = []

    # 1. Exact same diff (snapshot, releases, revisions) that store.py writes to Firebase
    old = {name: store.git_text("HEAD", f"data/raw/{name}") for name in store.KEYS}
    new = {name: (RAW / name).read_text(encoding="utf-8") if (RAW / name).exists() else None for name in store.KEYS}
    stats, releases, revisions = store.diff_texts(old, new)
    head = store.headline()

    snap_lines = [
        f"US Economy dashboard snapshot ({stamp} UTC).",
        f"New released values: {len(releases)}, Revisions: {len(revisions)}.",
        f"Headline metrics: {json.dumps(head, ensure_ascii=False)}",
        f"Sources: {json.dumps(stats, ensure_ascii=False)}",
    ]
    records.append(_make_record(_doc_id("snapshot", stamp[:10]), "snapshot", "all", stamp[:10], "\n".join(snap_lines)))

    # Mirror releases (capped cleanly like store.BULK so a full reload never explodes embeddings)
    if len(releases) <= store.BULK:
        for r in releases:
            period = _clean_str(r.get("date") or r.get("quarter"))
            src = _clean_str(r.get("file")).replace("_raw.csv", "")
            text = (
                f"New economic release ({stamp} UTC) — source={src}, "
                + ", ".join(f"{k}={v}" for k, v in r.items() if k != "file")
            )
            records.append(_make_record(_doc_id("rel", json.dumps(r, sort_keys=True)), "release", src, period, text))

    for r in revisions:
        period = _clean_str(r.get("date") or r.get("quarter"))
        src = _clean_str(r.get("file")).replace("_raw.csv", "")
        text = (
            f"Economic data revision ({stamp} UTC) — source={src}, "
            + ", ".join(f"{k}={v}" for k, v in r.items() if k != "file")
        )
        records.append(_make_record(_doc_id("rev", stamp[:10], json.dumps(r, sort_keys=True)), "revision", src, period, text))

    # 2. Compact latest summary of every processed dataset for direct semantic querying
    if PROCESSED.exists():
        for csv_path in sorted(PROCESSED.glob("*.csv")):
            rec = _summarize_csv(csv_path)
            if rec:
                records.append(rec)

    return records


def _discover_embed_model(base_url: str, api_key: str) -> str:
    configured = os.environ.get("NRP_EMBED_MODEL", "").strip()
    if configured:
        return configured
    headers = {"Authorization": f"Bearer {api_key}"}
    resp = requests.get(f"{base_url.rstrip('/')}/models", headers=headers, timeout=20)
    resp.raise_for_status()
    ids = [m.get("id", "") for m in resp.json().get("data", []) if m.get("id")]
    cands = [m for m in ids if any(k in m.lower() for k in ("embed", "bge", "nomic"))]
    if not cands:
        raise RuntimeError("No embedding model found on NRP /models; set NRP_EMBED_MODEL.")
    cands.sort(key=lambda m: (0 if "qwen" in m.lower() else 1, len(m)))
    return cands[0]


def _embed_batch(base_url: str, api_key: str, model: str, texts: list[str]) -> list[list[float]]:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            resp = requests.post(
                f"{base_url.rstrip('/')}/embeddings",
                headers=headers,
                json={"model": model, "input": texts},
                timeout=45,
            )
            resp.raise_for_status()
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            return [d["embedding"] for d in data]
        except Exception as exc:
            last_err = exc
            if attempt < 3:
                time.sleep(attempt * 2)
    raise RuntimeError(f"NRP embedding failed after 3 attempts: {last_err}") from last_err


def _ensure_collection(client: Any, collection: str, dim: int) -> None:
    if client.has_collection(collection):
        return
    from pymilvus import DataType

    schema = client.create_schema(auto_id=False, enable_dynamic_field=True)
    schema.add_field(field_name="id", datatype=DataType.VARCHAR, is_primary=True, max_length=128)
    schema.add_field(field_name="vector", datatype=DataType.FLOAT_VECTOR, dim=dim)
    schema.add_field(field_name="kind", datatype=DataType.VARCHAR, max_length=48)
    schema.add_field(field_name="source", datatype=DataType.VARCHAR, max_length=64)
    schema.add_field(field_name="period", datatype=DataType.VARCHAR, max_length=40)
    schema.add_field(field_name="text", datatype=DataType.VARCHAR, max_length=8192)
    idx = client.prepare_index_params()
    idx.add_index(field_name="vector", index_type="AUTOINDEX", metric_type="COSINE")
    client.create_collection(collection_name=collection, schema=schema, index_params=idx)
    print(f"Created Milvus collection '{collection}' (dim={dim}, metric=COSINE).")


def sync(dry_run: bool = False, limit: int | None = None) -> int:
    records = build_records()
    if limit is not None and limit >= 0:
        records = records[:limit]
    counts = Counter(r["kind"] for r in records)
    print(f"Prepared {len(records)} Econ dashboard records for Milvus: {dict(counts)}")

    if dry_run:
        for sample in records[:2]:
            print(f"  [sample {sample['kind']} | {sample['source']} | {sample['id']}] {sample['text'][:220]}")
        print("Dry run complete; no network calls made.")
        return 0

    user = os.environ.get("MILVUS_USER", "").strip()
    password = os.environ.get("MILVUS_PASSWORD", "").strip()
    api_key = os.environ.get("NRP_API_KEY", "").strip()
    if not (user and password and api_key):
        missing = [k for k, v in [("MILVUS_USER", user), ("MILVUS_PASSWORD", password), ("NRP_API_KEY", api_key)] if not v]
        print(f"NRP Milvus sync skipped (missing secret(s): {', '.join(missing)}); Firebase/CSV storage remains active.")
        return 0

    uri = os.environ.get("MILVUS_URI", "").strip() or DEFAULT_MILVUS_URI
    db_name = os.environ.get("MILVUS_DB", "").strip()
    collection = os.environ.get("MILVUS_COLLECTION", "").strip() or DEFAULT_COLLECTION
    base_url = os.environ.get("NRP_BASE_URL", "").strip() or DEFAULT_NRP_BASE
    model = _discover_embed_model(base_url, api_key)

    from pymilvus import MilvusClient

    kwargs: dict[str, Any] = {"uri": uri, "token": f"{user}:{password}"}
    if db_name:
        kwargs["db_name"] = db_name
    client = MilvusClient(**kwargs)

    upserted = 0
    ensured = False
    for start in range(0, len(records), BATCH_SIZE):
        batch = records[start : start + BATCH_SIZE]
        vecs = _embed_batch(base_url, api_key, model, [r["text"] for r in batch])
        if not ensured:
            _ensure_collection(client, collection, len(vecs[0]))
            ensured = True
        client.upsert(collection_name=collection, data=[{**rec, "vector": vec} for rec, vec in zip(batch, vecs)])
        upserted += len(batch)
    print(f"Synced {upserted} records to NRP Milvus collection '{collection}'{f' (db={db_name})' if db_name else ''}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Econ dashboard data to NRP-managed Milvus.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    return sync(dry_run=args.dry_run, limit=args.limit)


if __name__ == "__main__":
    sys.exit(main())
