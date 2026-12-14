#!/usr/bin/env python3
"""Speed test: one job against many, on the real collect() code.

Run:  python3 bench.py

The fake API sleeps a fixed time per request, so the numbers are repeatable
and no network or GitHub token is needed. The test fails if the parallel run
is not at least twice as fast as the serial run, or if the rows differ.
"""

import importlib.util
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("refresh", HERE / "refresh.py")
refresh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refresh)

N = 24
LATENCY = 0.04


def fake(url, refresh_flag=False):
    time.sleep(LATENCY)
    if "search/issues" in url:
        return {"total_count": N, "items": [
            {"repository_url": "https://api.github.com/repos/o/r", "number": i + 1,
             "title": "fix: thing", "body": "", "html_url": "x",
             "created_at": "2026-12-01T00:00:00Z",
             "pull_request": {"merged_at": "2026-12-02T00:00:00Z"}, "comments": 0}
            for i in range(N)]}
    if "/pulls/" in url:
        return {"additions": 10, "deletions": 2, "changed_files": 1, "commits": 1,
                "comments": 0, "merge_commit_sha": "abc",
                "merged_at": "2026-12-02T00:00:00Z"}
    return {"stargazers_count": 100, "language": "Rust", "forks_count": 5}


def timed(jobs):
    refresh.api = fake
    start = time.perf_counter()
    rows = refresh.collect_merged(False, jobs=jobs).rows
    return time.perf_counter() - start, rows


def main():
    serial, one = timed(1)
    parallel, many = timed(refresh.JOBS)
    key = lambda rows: [(r["repo"], r["number"], r["score"]) for r in rows]

    print(f"{N} pull requests, {LATENCY * 1000:.0f} ms per request")
    print(f"one job    : {serial:5.2f} s")
    print(f"{refresh.JOBS} jobs     : {parallel:5.2f} s")
    print(f"speedup    : {serial / parallel:4.1f}x")
    print(f"same rows  : {key(one) == key(many)}")

    assert len(one) == N == len(many)
    assert key(one) == key(many), "parallel rows differ from serial rows"
    assert parallel < serial / 2, "parallel run is not at least 2x faster"
    print("speed test passed")


if __name__ == "__main__":
    main()
