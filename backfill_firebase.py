"""One-time upload of the data history already in git to Firebase.

Walks every commit that changed data/raw, oldest first, and writes the same snapshot,
release and revision records store.py writes on each run. The first commit only seeds a
snapshot (its whole history would otherwise count as "new values").

Run:  python backfill_firebase.py        (needs FIREBASE_SERVICE_ACCOUNT and full git history)
"""

from __future__ import annotations

import subprocess

import store


def main() -> None:
    log = subprocess.run(["git", "log", "--reverse", "--format=%H %cd", "--date=format-local:%Y-%m-%d %H:%M",
                          "--", "data/raw"], cwd=store.ROOT, capture_output=True, text=True,
                         check=True, env={"TZ": "UTC"}).stdout.split("\n")
    commits = [l.split(" ", 1) for l in log if l.strip()]
    prev = {name: None for name in store.KEYS}
    total_rev = 0
    for i, (sha, stamp) in enumerate(commits):
        cur = {name: store.git_text(sha, f"data/raw/{name}") for name in store.KEYS}
        stats, rel, rev = store.diff_texts(prev, cur)
        store.write(stamp, stats, rel, rev, seed=(i == 0))
        total_rev += len(rev)
        prev = cur
    print(f"Backfilled {len(commits)} commits, {total_rev} revisions.")


if __name__ == "__main__":
    main()
