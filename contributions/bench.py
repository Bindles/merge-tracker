#!/usr/bin/env python3
"""Speed test for the tracker's two slow paths.

Run:  python3 bench.py

The fake API sleeps a fixed time per request, so the numbers are repeatable
and no network or GitHub token is needed.

- One job against many for pull request details.
- Serial pages against parallel pages for one search.

The test fails if either parallel path is not clearly faster, or if the rows
differ.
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

PAGE_COUNT = 10
PAGE_TOTAL = 950
PAGE_LATENCY = 0.08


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


def fake_pages(url, refresh_flag=False):
    time.sleep(PAGE_LATENCY)
    page = int(url.rsplit("page=", 1)[1])
    count = 50 if page == PAGE_COUNT else 100
    start = (page - 1) * 100
    return {"total_count": PAGE_TOTAL, "items": [
        {"repository_url": "https://api.github.com/repos/o/r", "number": start + i + 1,
         "title": "fix: thing", "body": "", "html_url": "x",
         "created_at": "2026-12-01T00:00:00Z",
         "pull_request": {"merged_at": "2026-12-02T00:00:00Z"}, "comments": 0}
        for i in range(count)]}


def timed(jobs):
    refresh.api = fake
    start = time.perf_counter()
    rows = refresh.collect_merged(False, jobs=jobs).rows
    return time.perf_counter() - start, rows


def serial_pages():
    """The old path: page one, then page two, and so on."""
    rows, seen, page, total = [], set(), 1, None
    while True:
        url = (f"https://api.github.com/search/issues?q=test&per_page={refresh.PAGE_SIZE}"
               f"&sort=created&order=desc&page={page}")
        batch = refresh.api(url)
        if batch.get("total_count") is not None:
            total = batch["total_count"]
        got = batch.get("items", [])
        for item in got:
            key = (item["repository_url"], item["number"])
            if key not in seen:
                seen.add(key)
                rows.append(item)
        if not got or len(got) < refresh.PAGE_SIZE:
            break
        if total is not None and len(rows) >= total:
            break
        if page * refresh.PAGE_SIZE >= refresh.MAX_SEARCH_RESULTS:
            break
        page += 1
    return rows


def timed_pages(parallel):
    refresh.api = fake_pages
    warnings = []
    start = time.perf_counter()
    if parallel:
        got = refresh.search("test", warn=warnings.append)
        rows, pages = got.rows, got.pages
    else:
        rows, pages = serial_pages(), PAGE_COUNT
    elapsed = time.perf_counter() - start
    return elapsed, rows, pages, warnings


def main():
    serial, one = timed(1)
    parallel, many = timed(refresh.JOBS)
    key = lambda rows: [(r["repo"], r["number"], r["score"]) for r in rows]

    print(f"details: {N} pull requests, {LATENCY * 1000:.0f} ms per request")
    print(f"one job    : {serial:5.2f} s")
    print(f"{refresh.JOBS} jobs     : {parallel:5.2f} s")
    print(f"speedup    : {serial / parallel:4.1f}x")
    print(f"same rows  : {key(one) == key(many)}")

    assert len(one) == N == len(many)
    assert key(one) == key(many), "parallel rows differ from serial rows"
    assert parallel < serial / 2, "parallel run is not at least 2x faster"

    serial_pages_time, serial_rows, _, _ = timed_pages(False)
    parallel_pages_time, parallel_rows, pages, warnings = timed_pages(True)
    page_key = lambda rows: [(r["repository_url"], r["number"]) for r in rows]

    print()
    print(f"pages: {PAGE_COUNT} pages, {PAGE_TOTAL} rows, {PAGE_LATENCY * 1000:.0f} ms per request")
    print(f"one page at a time : {serial_pages_time:5.2f} s")
    print(f"pages together     : {parallel_pages_time:5.2f} s")
    print(f"speedup            : {serial_pages_time / parallel_pages_time:4.1f}x")
    print(f"same rows          : {page_key(serial_rows) == page_key(parallel_rows)}")
    print(f"pages read         : {pages}")

    assert len(serial_rows) == len(parallel_rows) == PAGE_TOTAL
    assert page_key(serial_rows) == page_key(parallel_rows), "page rows differ"
    assert pages == PAGE_COUNT
    assert not warnings, warnings
    assert parallel_pages_time < serial_pages_time / 3, "page reads are not at least 3x faster"
    print("speed test passed")


if __name__ == "__main__":
    main()
