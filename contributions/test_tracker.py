#!/usr/bin/env python3
"""Tests for refresh.py. Run: python3 test_tracker.py

They use a fake API and one temporary git repo, so they make no network calls
and never touch the cache or the real data.
"""

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("refresh", HERE / "refresh.py")
refresh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refresh)


def fake_api(pages, total):
    """A fake GitHub: pages maps a page number to how many results it holds."""
    def fake(url, refresh_flag=False):
        if "search/issues" in url:
            n = int(url.rsplit("page=", 1)[1])
            start = sum(got for page, got in pages.items() if page < n)
            return {"total_count": total, "items": [
                {"repository_url": "https://api.github.com/repos/o/r",
                 "number": start + i + 1, "title": "fix: thing", "body": "",
                 "html_url": "x", "created_at": "2026-12-01T00:00:00Z",
                 "pull_request": {"merged_at": "2026-12-02T00:00:00Z"}, "comments": 0}
                for i in range(pages.get(n, 0))]}
        if "/pulls/" in url:
            return {"additions": 10, "deletions": 2, "changed_files": 1, "commits": 1,
                    "comments": 0, "merge_commit_sha": "abc",
                    "merged_at": "2026-12-02T00:00:00Z"}
        return {"stargazers_count": 100, "language": "Rust", "forks_count": 5}
    return fake


def run(pages, total, api=None):
    warnings = []
    refresh.api = api or fake_api(pages, total)
    got = refresh.collect_merged(False, warn=warnings.append)
    return got.rows, got.total, got.pages, warnings


def test_one_page():
    rows, total, pages, warnings = run({1: 32}, 32)
    assert (len(rows), total, pages) == (32, 32, 1)
    assert warnings == []
    print("one page: 32 rows over 1 page")


def test_three_pages():
    rows, total, pages, warnings = run({1: 100, 2: 100, 3: 50}, 250)
    assert (len(rows), total, pages) == (250, 250, 3)
    assert len({r["number"] for r in rows}) == 250
    assert warnings == []
    print("three pages: 250 rows over 3 pages")


def test_exact_pages():
    rows, total, pages, warnings = run({1: 100, 2: 100}, 200)
    assert (len(rows), total, pages) == (200, 200, 2)
    assert warnings == []
    print("exact pages: 200 rows over 2 pages")


def test_duplicates():
    base = fake_api({1: 100, 2: 100}, 150)

    def doubling(url, refresh_flag=False):
        batch = base(url, refresh_flag)
        if "search/issues" in url and "page=2" in url:
            batch["items"] = base(url.replace("page=2", "page=1"), refresh_flag)["items"][:50] \
                + batch["items"][:50]
        return batch

    rows, total, pages, warnings = run(None, 150, api=doubling)
    assert len(rows) == 150, len(rows)
    assert len({r["number"] for r in rows}) == 150
    print("duplicates: repeated rows are dropped")


def test_parallel_matches_serial():
    refresh.api = fake_api({1: 60}, 60)
    serial = refresh.collect_merged(False, jobs=1).rows
    refresh.api = fake_api({1: 60}, 60)
    parallel = refresh.collect_merged(False, jobs=8).rows
    key = lambda rows: [(r["repo"], r["number"], r["score"]) for r in rows]
    assert len(serial) == 60 == len(parallel)
    assert key(serial) == key(parallel)
    print("parallel: 8 jobs match 1 job")


def test_closed():
    refresh.api = fake_api({1: 5}, 5)
    got = refresh.collect_closed(False)
    assert (len(got.rows), got.total, got.pages) == (5, 5, 1)
    assert all(r.get("closed_at") is None or r["closed_at"] for r in got.rows)
    assert got.rows == sorted(got.rows, key=lambda r: r["closed_at"] or "", reverse=True)
    print("closed: 5 closed pull requests, newest first")


def test_reverts():
    rows = [
        {"repo": "o/r", "number": 1, "title": "fix: one", "merged_at": "2026-12-01T00:00:00Z",
         "merge_commit": "aaaa1111", "score": 50.0, "tier": "large"},
        {"repo": "o/r", "number": 2, "title": "fix: two", "merged_at": "2026-12-01T00:00:00Z",
         "merge_commit": "bbbb2222", "score": 40.0, "tier": "medium"},
        {"repo": "o/r", "number": 3, "title": "fix: three", "merged_at": "2026-12-01T00:00:00Z",
         "merge_commit": "cccc3333", "score": 30.0, "tier": "small"},
        {"repo": "o/r", "number": 4, "title": "fix: four", "merged_at": "2026-12-01T00:00:00Z",
         "merge_commit": "dddd4444", "score": 20.0, "tier": "small"},
    ]
    commits = [
        {"sha": "d1", "date": "2026-12-02T00:00:00Z",
         "message": 'Revert "fix: one"\n\nThis reverts commit aaaa1111.'},
        {"sha": "d2", "date": "2026-12-03T00:00:00Z",
         "message": "Back out o/r#2\n\nReverts o/r#2"},
        {"sha": "d3", "date": "2026-12-04T00:00:00Z",
         "message": "Note about the revert policy"},
        {"sha": "d4", "date": "2026-11-01T00:00:00Z",
         "message": 'Revert "fix: four"'},
    ]
    marks = refresh.match_reverts(commits, rows, "o/r")
    assert set(marks) == {("o/r", 1), ("o/r", 2)}, marks
    refresh.apply_reverts(rows, marks)
    assert (rows[0]["score"], rows[0]["tier"], rows[0]["reverted"]) == (0.0, "reverted", True)
    assert rows[1]["score"] == 0.0 and rows[1]["reverted"] is True
    assert rows[2]["reverted"] is False and rows[2]["score"] == 30.0
    assert rows[3]["reverted"] is False and rows[3]["score"] == 20.0
    print("reverts: title, PR number, sha, and the date guard")


def test_reverts_squash_and_reapply():
    rows = [
        {"repo": "o/r", "number": 5, "title": "Keep job tests in a file Cargo runs",
         "merged_at": "2026-12-01T00:00:00Z", "merge_commit": "e5", "score": 60.0, "tier": "large"},
        {"repo": "o/r", "number": 6, "title": "fix: six",
         "merged_at": "2026-12-01T00:00:00Z", "merge_commit": "e6", "score": 60.0, "tier": "large"},
        {"repo": "o/r", "number": 7, "title": "fix: seven",
         "merged_at": "2026-12-01T00:00:00Z", "merge_commit": "e7", "score": 60.0, "tier": "large"},
    ]
    commits = [
        {"sha": "r5", "date": "2026-12-02T00:00:00Z",
         "message": 'Revert "Keep job tests in a file Cargo runs (#5)"'},
        {"sha": "r6", "date": "2026-12-02T00:00:00Z", "message": 'Revert "fix: six (#6)"'},
        {"sha": "p6", "date": "2026-12-03T00:00:00Z", "message": 'Reapply "fix: six (#6)"'},
        {"sha": "p7", "date": "2026-12-02T00:00:00Z", "message": 'Reapply "fix: seven (#7)"'},
        {"sha": "r7", "date": "2026-12-03T00:00:00Z", "message": 'Revert "fix: seven (#7)"'},
    ]
    marks = refresh.match_reverts(commits, rows, "o/r")
    assert set(marks) == {("o/r", 5), ("o/r", 7)}, marks
    refresh.apply_reverts(rows, marks)
    assert rows[0]["score"] == 0.0 and rows[0]["reverted"] is True
    assert rows[1]["reverted"] is False and rows[1]["score"] == 60.0
    assert rows[2]["reverted"] is True
    print("reverts: squash subject, reapply clears, later revert wins")


def test_reverts_from_git():
    with tempfile.TemporaryDirectory() as tmp:
        run_git = lambda *args: subprocess.run(["git", "-C", tmp, *args],
                                               check=True, capture_output=True, text=True)
        subprocess.run(["git", "init", "-q", "-b", "main", tmp], check=True)
        run_git("config", "user.email", "t@example.com")
        run_git("config", "user.name", "t")
        path = Path(tmp) / "f"
        path.write_text("a")
        run_git("add", "f")
        run_git("commit", "-qm", "Keep job tests in a file Cargo runs (#205)")
        sha = run_git("rev-parse", "HEAD").stdout.strip()
        path.write_text("b")
        run_git("commit", "-qam", 'Revert "Keep job tests in a file Cargo runs (#205)"')

        rows = [{"repo": "o/r", "number": 205, "title": "Keep job tests in a file Cargo runs",
                 "merged_at": "2000-01-01T00:00:00Z", "merge_commit": sha,
                 "score": 60.0, "tier": "large"}]
        commits = list(refresh.revert_commits(tmp))
        assert len(commits) == 1, commits
        marks = refresh.match_reverts(commits, rows, "o/r")
        assert ("o/r", 205) in marks, marks
        refresh.apply_reverts(rows, marks)
        assert rows[0]["score"] == 0.0 and rows[0]["score_before_revert"] == 60.0
    print("reverts from git: real repo, squash-style subject")


def test_detail_failure_keeps_last_values():
    base = fake_api({1: 3}, 3)

    def broken(url, refresh_flag=False):
        if "/pulls/" in url:
            raise RuntimeError("boom")
        return base(url, refresh_flag)

    refresh.api = broken
    previous = {("o/r", 2): {"additions": 50, "deletions": 5, "files": 2, "commits": 3,
                             "review_comments": 1, "merge_commit": "abc"}}
    got = refresh.collect_merged(False, previous=previous)
    row = [r for r in got.rows if r["number"] == 2][0]
    assert (row["additions"], row["deletions"], row["files"]) == (50, 5, 2)
    assert any("kept the last values" in note for note in got.notes)
    print("detail failure: keeps the last values")


def test_build_doc():
    rows = [{"repo": "o/r", "number": 1, "additions": 10, "deletions": 2, "files": 1,
             "score": 30.0, "reverted": False}]
    merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
    closed = refresh.Result([{"repo": "o/r"}], 1, 1)
    doc = refresh.build_doc(merged, closed)
    totals = doc["totals"]
    assert totals["merges"] == 1 and totals["closed"] == 1 and totals["lines"] == 12
    assert totals["score"] == 30.0 and totals["reverted"] == 0
    assert totals["search_complete"] and totals["details_complete"] and totals["closed_complete"]
    assert totals["reverts_complete"] is True
    assert refresh.build_doc(merged, closed, False)["totals"]["reverts_complete"] is False
    assert set(doc) == {"author", "generated_at", "weights", "reference_points",
                        "totals", "repos", "merges", "closed", "attention"}
    assert totals["attention"] == 0 and totals["attention_complete"] is True
    print("build_doc: totals and keys")


def test_write_md():
    with tempfile.TemporaryDirectory() as tmp:
        saved = refresh.HERE
        refresh.HERE = Path(tmp)
        try:
            rows = [{"repo": "o/r", "number": 1, "title": "fix: one", "url": "u",
                     "merged_at": "2026-12-01T00:00:00Z", "additions": 10, "deletions": 2,
                     "files": 1, "score": 30.0, "repo_stars": 5, "reverted": False}]
            merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
            closed = refresh.Result([{"repo": "o/r", "number": 2, "title": "old",
                                      "url": "u2", "closed_at": "2026-12-02T00:00:00Z",
                                      "comments": 1}], 1, 1)
            refresh.write_md(refresh.build_doc(merged, closed))
            text = (Path(tmp) / "MERGES.md").read_text()
            assert "# Merge map" in text
            assert "## Closed without a merge" in text
            assert "| `o/r` | 1 |" in text
            refresh.write_md(refresh.build_doc(merged, closed, False))
            text = (Path(tmp) / "MERGES.md").read_text()
            assert "the revert check did not finish" in text
            assert "## Needs attention" in text
        finally:
            refresh.HERE = saved
    print("write_md: sections written")


def test_config():
    saved = (refresh.AUTHOR, dict(refresh.WEIGHTS), dict(refresh.KIND_OVERRIDES))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        path.write_text(json.dumps({
            "author": "alice",
            "weights": {"impact": 0.5},
            "overrides": {"o/r#7": "docs"},
        }))
        try:
            assert refresh.apply_config(refresh.load_config(path)) == "alice"
            assert abs(sum(refresh.WEIGHTS.values()) - 1) < 1e-9
            assert refresh.KIND_OVERRIDES[("o/r", 7)] == "docs"
            row = {"additions": 10, "deletions": 2, "repo_stars": 100, "files": 1,
                   "comments": 0, "review_comments": 0, "kind": "code"}
            total, _ = refresh.score(row)
            assert 0 <= total <= 100, total
        finally:
            refresh.AUTHOR = saved[0]
            refresh.WEIGHTS.clear()
            refresh.WEIGHTS.update(saved[1])
            refresh.KIND_OVERRIDES.clear()
            refresh.KIND_OVERRIDES.update(saved[2])
    print("config: author, normalized weights, overrides")


def test_config_errors():
    saved = (refresh.AUTHOR, dict(refresh.WEIGHTS), dict(refresh.KIND_OVERRIDES))
    cases = [
        ("{", "Could not read"),
        ('{"author": 7}', "author must be a string"),
        ('{"weights": {"bogus": 1}}', "Unknown weight"),
        ('{"weights": {"impact": -1}}', "0 or more"),
        ('{"weights": {"impact": 0, "reach": 0, "scope": 0, "talk": 0, "kind": 0}}',
         "above 0"),
        ('{"overrides": {"o/r": "docs"}}', "owner/repo#123"),
        ('{"overrides": {"o/r#7": "nope"}}', "one of"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        try:
            for text, needle in cases:
                path.write_text(text)
                try:
                    refresh.apply_config(refresh.load_config(path))
                except refresh.ConfigError as error:
                    assert needle in str(error), (needle, str(error))
                else:
                    raise AssertionError(f"accepted {text}")
        finally:
            refresh.AUTHOR = saved[0]
            refresh.WEIGHTS.clear()
            refresh.WEIGHTS.update(saved[1])
            refresh.KIND_OVERRIDES.clear()
            refresh.KIND_OVERRIDES.update(saved[2])
    print("config: clear errors for bad JSON and values")


def test_main_reports_bad_config():
    with tempfile.TemporaryDirectory() as tmp:
        saved, saved_argv = refresh.HERE, sys.argv
        refresh.HERE = Path(tmp)
        (Path(tmp) / "config.json").write_text("{")
        try:
            sys.argv = ["refresh.py"]
            code = refresh.main()
        finally:
            refresh.HERE = saved
            sys.argv = saved_argv
        assert code == 2
    print("main: reports a bad config without a traceback")


def test_main_stops_when_read_fails():
    with tempfile.TemporaryDirectory() as tmp:
        saved, saved_collect = refresh.HERE, refresh.collect_merged
        saved_argv, saved_author = sys.argv, refresh.AUTHOR
        seen = {}
        refresh.HERE = Path(tmp)
        (Path(tmp) / "merges.json").write_text(
            '{"totals": {"closed_total": 0}, "merges": [], "closed": []}')
        before = (Path(tmp) / "merges.json").read_text()

        def capture(*args, **kwargs):
            seen["author"] = refresh.AUTHOR
            return refresh.Merged(rows=[], total=None, pages=0)

        refresh.collect_merged = capture
        try:
            sys.argv = ["refresh.py", "--user", "octocat"]
            code = refresh.main()
        finally:
            refresh.collect_merged = saved_collect
            refresh.HERE = saved
            sys.argv = saved_argv
            refresh.AUTHOR = saved_author
        assert code == 1
        assert seen["author"] == "octocat"
        assert (Path(tmp) / "merges.json").read_text() == before
    print("main: stops and writes nothing when the read fails")


def test_config_path_and_user_override():
    with tempfile.TemporaryDirectory() as tmp:
        saved = (refresh.HERE, refresh.AUTHOR, refresh.collect_merged, sys.argv,
                 dict(refresh.WEIGHTS), dict(refresh.KIND_OVERRIDES))
        refresh.HERE = Path(tmp)
        (Path(tmp) / "merges.json").write_text(
            '{"totals": {"closed_total": 0}, "merges": [], "closed": []}')
        cfg = Path(tmp) / "custom.json"
        cfg.write_text(json.dumps({"author": "alice", "weights": {"impact": 0.5}}))
        seen = {}

        def capture(*args, **kwargs):
            seen["author"] = refresh.AUTHOR
            return refresh.Merged(rows=[], total=None, pages=0)

        refresh.collect_merged = capture
        try:
            sys.argv = ["refresh.py", "--config", str(cfg)]
            assert refresh.main() == 1
            assert seen["author"] == "alice"
            sys.argv = ["refresh.py", "--config", str(cfg), "--user", "bob"]
            assert refresh.main() == 1
            assert seen["author"] == "bob"
            sys.argv = ["refresh.py", "--config", str(Path(tmp) / "missing.json")]
            assert refresh.main() == 2
        finally:
            refresh.HERE, refresh.AUTHOR, refresh.collect_merged, sys.argv = saved[:4]
            refresh.WEIGHTS.clear()
            refresh.WEIGHTS.update(saved[4])
            refresh.KIND_OVERRIDES.clear()
            refresh.KIND_OVERRIDES.update(saved[5])
    print("config: --config path, missing file, and --user override")


def test_user_login_validation():
    with tempfile.TemporaryDirectory() as tmp:
        saved = (refresh.HERE, refresh.AUTHOR, refresh.collect_merged, sys.argv,
                 dict(refresh.WEIGHTS), dict(refresh.KIND_OVERRIDES))
        refresh.HERE = Path(tmp)
        (Path(tmp) / "config.json").write_text(json.dumps({"author": "alice"}))
        seen = []

        def capture(*args, **kwargs):
            seen.append(refresh.AUTHOR)
            return refresh.Merged(rows=[], total=None, pages=0)

        refresh.collect_merged = capture
        try:
            for user in ("   ", "a b", "o/r"):
                sys.argv = ["refresh.py", "--user", user]
                assert refresh.main() == 2
            assert seen == []
            sys.argv = ["refresh.py", "--user", " @bob "]
            assert refresh.main() == 1
            assert seen == ["bob"]
            (Path(tmp) / "config.json").write_text(json.dumps({"author": "a b"}))
            sys.argv = ["refresh.py"]
            assert refresh.main() == 2
            assert seen == ["bob"]
        finally:
            refresh.HERE, refresh.AUTHOR, refresh.collect_merged, sys.argv = saved[:4]
            refresh.WEIGHTS.clear()
            refresh.WEIGHTS.update(saved[4])
            refresh.KIND_OVERRIDES.clear()
            refresh.KIND_OVERRIDES.update(saved[5])
    print("user: blank and malformed logins fail; @ is stripped")


def test_site_author_comes_from_data():
    html = (refresh.HERE / "site" / "public" / "index.html").read_text()
    assert "document.title = d.author" in html
    assert 'document.querySelector("h1").textContent = d.author' in html
    assert "DATA.author" in html
    saved = refresh.AUTHOR
    try:
        refresh.AUTHOR = "alice"
        doc = refresh.build_doc(
            refresh.Merged(rows=[], total=0, pages=0),
            refresh.Result([], 0, 0),
        )
        assert doc["author"] == "alice"
    finally:
        refresh.AUTHOR = saved
    print("site: author comes from data.json")


def test_pages_workflow():
    root = Path(__file__).resolve().parent.parent
    text = (root / ".github" / "workflows" / "refresh.yml").read_text()
    assert "schedule:" in text
    assert "workflow_dispatch:" in text
    assert "python3 contributions/refresh.py" in text
    assert "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in text
    assert "actions/upload-pages-artifact" in text
    assert "needs: refresh" in text
    assert "actions/deploy-pages" in text
    assert "contributions/site/public/badge.svg" in text
    assert "contributions/site/public/card.svg" in text
    print("workflow: schedule, manual run, and Pages deploy")


def test_stale_clone_is_incomplete():
    with tempfile.TemporaryDirectory() as tmp:
        saved = refresh.REPOS
        refresh.REPOS = Path(tmp)
        subprocess.run(["git", "init", "-q", "--bare", str(Path(tmp) / "o__r")], check=True)
        try:
            warnings = []
            marks, complete = refresh.collect_reverts(
                [{"repo": "o/r", "number": 1, "title": "fix: one",
                  "merged_at": "2026-12-01T00:00:00Z", "merge_commit": "abc"}],
                warn=warnings.append, jobs=1)
        finally:
            refresh.REPOS = saved
        assert marks == {}
        assert complete is False
        assert any("using the last clone" in w for w in warnings), warnings
    print("stale clone: fetch failure marks the check incomplete")


def test_write_files_writes_both_copies():
    with tempfile.TemporaryDirectory() as tmp:
        saved = refresh.HERE
        refresh.HERE = Path(tmp)
        try:
            rows = [{"repo": "o/r", "number": 1, "additions": 10, "deletions": 2,
                     "files": 1, "score": 30.0, "reverted": False}]
            merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
            doc = refresh.build_doc(merged, refresh.Result([], 0, 0))
            refresh.write_files(doc)
            a = (Path(tmp) / "merges.json").read_text()
            b = (Path(tmp) / "site" / "public" / "data.json").read_text()
            assert a == b
            assert json.loads(a)["totals"]["merges"] == 1
        finally:
            refresh.HERE = saved
    print("write_files: both JSON copies match")


def test_search_cap():
    pages = {i: 100 for i in range(1, 16)}
    rows, total, pages_read, warnings = run(pages, 1500)
    assert total == 1500
    assert len(rows) == 1000, len(rows)
    assert pages_read == 10, pages_read
    assert warnings and "first 1000" in warnings[0]
    print("search cap: stops at 1000 rows and warns")


def test_all_pages_fail():
    def broken(url, refresh_flag=False):
        raise RuntimeError("rate limit reached")

    rows, total, pages, warnings = run(None, None, api=broken)
    assert (rows, total, pages) == ([], None, 0)
    assert warnings and "rate limit" in warnings[0]
    print("total failure: no rows, no total, warns")


def test_page_error():
    base = fake_api({1: 100, 3: 50}, 250)

    def broken(url, refresh_flag=False):
        if "search/issues" in url and "page=2" in url:
            raise RuntimeError("rate limit reached")
        return base(url, refresh_flag)

    rows, total, pages, warnings = run(None, 250, api=broken)
    assert (len(rows), total, pages) == (150, 250, 3), (len(rows), total, pages)
    assert any("rate limit" in warning for warning in warnings)
    print("page error: keeps the pages that work and warns")


def test_comment_attention():
    comments = [
        {"id": 1, "user": {"login": "alice", "type": "User"}, "body": "mine",
         "created_at": "2026-12-01T00:00:00Z", "html_url": "c1"},
        {"id": 2, "user": {"login": "bob", "type": "User"},
         "body": "Can you check " + "this " * 40, "created_at": "2026-12-02T00:00:00Z",
         "html_url": "c2"},
        {"id": 3, "user": {"login": "dependabot[bot]", "type": "Bot"}, "body": "bump",
         "created_at": "2026-12-03T00:00:00Z", "html_url": "c3"},
    ]
    item = refresh.comment_attention("o/r", 5, "pr-url", "alice", comments)
    assert item["kind"] == "comment" and item["id"] == "comment:o/r#5:2"
    assert item["url"] == "c2" and "@bob" in item["detail"] and item["detail"].endswith('..."')
    assert len(item["detail"]) < 220

    comments.append({"id": 4, "user": {"login": "alice", "type": "User"},
                     "body": "Answered", "created_at": "2026-12-04T00:00:00Z",
                     "html_url": "c4"})
    assert refresh.comment_attention("o/r", 5, "pr-url", "alice", comments) is None
    assert refresh.comment_attention("o/r", 5, "pr-url", "alice", comments[:1]) is None
    assert refresh.comment_attention("o/r", 5, "pr-url", "alice", [comments[2]]) is None
    print("comment attention: other people wait, bots and replies clear")


def test_collect_attention():
    saved_author, saved_api = refresh.AUTHOR, refresh.api
    refresh.AUTHOR = "alice"

    def fake(url, refresh_flag=False):
        if "search/issues" in url:
            if "review-requested:alice" in url:
                return {"total_count": 1, "items": [
                    {"repository_url": "https://api.github.com/repos/o/r", "number": 9,
                     "title": "review me", "html_url": "https://github.com/o/r/pull/9",
                     "created_at": "2026-12-14T00:00:00Z", "comments": 0,
                     "user": {"login": "carol"}}]}
            if "is:open" in url:
                return {"total_count": 1, "items": [
                    {"repository_url": "https://api.github.com/repos/o/r", "number": 7,
                     "title": "open work", "html_url": "https://github.com/o/r/pull/7",
                     "created_at": "2026-12-13T00:00:00Z", "comments": 0}]}
            return {"total_count": 0, "items": []}
        if "/issues/1/comments" in url:
            return [{"id": 11, "user": {"login": "bob", "type": "User"},
                     "body": "Can you check this edge case?",
                     "created_at": "2026-12-15T10:00:00Z",
                     "html_url": "https://github.com/o/r/pull/1#issuecomment-11"}]
        if "/pulls/1/comments" in url:
            return []
        if "/issues/3/comments" in url:
            return [{"id": 31, "user": {"login": "alice", "type": "User"},
                     "body": "Fixed.", "created_at": "2026-12-15T10:00:00Z",
                     "html_url": "u"}]
        if "/pulls/7/comments" in url:
            return []
        raise AssertionError("unexpected URL " + url)

    refresh.api = fake
    try:
        merged = [
            {"repo": "o/r", "number": 1, "title": "one",
             "url": "https://github.com/o/r/pull/1", "comments": 1, "review_comments": 1},
            {"repo": "o/r", "number": 2, "title": "two", "url": "u2",
             "comments": 0, "review_comments": 0},
        ]
        closed = [{"repo": "o/r", "number": 3, "title": "three", "url": "u3",
                   "comments": 1}]
        items, complete = refresh.collect_attention(merged, closed, jobs=2)
    finally:
        refresh.api, refresh.AUTHOR = saved_api, saved_author
    assert complete is True
    by_kind = {item["kind"]: item for item in items}
    assert set(by_kind) == {"comment", "review_requested", "open_pr"}, items
    assert "#1" in by_kind["comment"]["detail"] and "bob" in by_kind["comment"]["detail"]
    assert by_kind["comment"]["url"].endswith("#issuecomment-11")
    assert by_kind["open_pr"]["number"] == 7
    assert by_kind["review_requested"]["number"] == 9
    assert not any(item.get("number") == 3 for item in items)
    print("attention: unanswered comments, review requests, and open pull requests")


def test_attention_failure_is_incomplete():
    saved_author, saved_api = refresh.AUTHOR, refresh.api
    refresh.AUTHOR = "alice"

    def broken(url, refresh_flag=False):
        if "search/issues" in url:
            return {"total_count": 0, "items": []}
        if "/issues/1/comments" in url:
            raise RuntimeError("boom")
        return []

    warnings = []
    refresh.api = broken
    try:
        items, complete = refresh.collect_attention(
            [{"repo": "o/r", "number": 1, "url": "u", "comments": 1}], [],
            warn=warnings.append, jobs=1)
    finally:
        refresh.api, refresh.AUTHOR = saved_api, saved_author
    assert items == [] and complete is False
    assert any("attention:" in warning and "boom" in warning for warning in warnings)
    print("attention failure: warns and marks the check incomplete")


def test_build_doc_attention():
    saved_author = refresh.AUTHOR
    refresh.AUTHOR = "alice"
    try:
        rows = [{"repo": "o/r", "number": 1, "title": "fix: one", "url": "pr-url",
                 "additions": 10, "deletions": 2, "files": 1, "score": 0.0,
                 "reverted": True,
                 "reverted_by": {"sha": "abcdef123456", "date": "2026-12-03T00:00:00Z",
                                 "url": "https://github.com/o/r/commit/abcdef123456"}}]
        merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
        closed = refresh.Result([{"repo": "o/r"}], 1, 1)
        extra = [{"id": "comment:o/r#1:9", "kind": "comment",
                  "title": "Comment needs a review", "detail": "@bob commented",
                  "created_at": "2026-12-04T00:00:00Z", "url": "comment-url"}]
        doc = refresh.build_doc(merged, closed, False, attention=extra,
                                attention_complete=False)
        ids = [item["id"] for item in doc["attention"]]
        assert "comment:o/r#1:9" in ids and "reverted:o/r#1" in ids
        assert "incomplete:data" in ids and "incomplete:notifications" in ids
        assert doc["totals"]["attention"] == len(doc["attention"]) == 4
        assert doc["attention"][0]["kind"] == "comment"
        assert doc["attention"][-1]["kind"] == "incomplete"
    finally:
        refresh.AUTHOR = saved_author
    print("build_doc attention: comments, reverts, and incomplete checks")


def test_write_badges():
    with tempfile.TemporaryDirectory() as tmp:
        saved = refresh.HERE, refresh.AUTHOR
        refresh.HERE = Path(tmp)
        refresh.AUTHOR = "alice"
        try:
            rows = [{"repo": "o/r", "number": 1, "additions": 1200, "deletions": 34,
                     "files": 3, "score": 50.0, "reverted": False}]
            merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
            doc = refresh.build_doc(merged, refresh.Result([], 0, 0))
            refresh.write_badges(doc)
            badge = (Path(tmp) / "site" / "public" / "badge.svg").read_text()
            card = (Path(tmp) / "site" / "public" / "card.svg").read_text()
            import xml.etree.ElementTree as ET
            ET.fromstring(badge)
            ET.fromstring(card)
            assert "alice" in badge and "1 merged" in badge and "1,234 lines" in badge
            assert "alice" in card and "MERGE TRACKER" in card and "1,234" in card
        finally:
            refresh.HERE, refresh.AUTHOR = saved
    print("badges: badge.svg and card.svg are valid SVG with current totals")


def test_site_theme_and_notifications():
    html = (refresh.HERE / "site" / "public" / "index.html").read_text()
    assert "prefers-color-scheme: dark" in html
    assert ':root[data-theme="dark"]' in html
    assert "merge-tracker-theme" in html and 'id="theme"' in html
    assert 'id="bell"' in html and 'id="notif-panel"' in html
    assert "merge-tracker-read" in html and "Mark all read" in html
    assert 'id="notif-tabs"' in html and 'class="notif-tabs"' in html
    assert 'let notifFilter = "action";' in html
    assert "Needs action" in html and "Open PRs" in html
    assert "Open pull requests · lower priority" in html
    assert "Low priority" in html and ".notif-item.low" in html
    assert 'e.stopPropagation();\n  notifFilter = b.dataset.filter;' in html
    assert "badge.svg" in html and "card.svg" in html
    assert "Show it on your GitHub" in html
    print("site: light and dark mode, notifications, and GitHub share card")


if __name__ == "__main__":
    test_one_page()
    test_three_pages()
    test_exact_pages()
    test_duplicates()
    test_parallel_matches_serial()
    test_closed()
    test_reverts()
    test_reverts_squash_and_reapply()
    test_reverts_from_git()
    test_detail_failure_keeps_last_values()
    test_build_doc()
    test_write_md()
    test_stale_clone_is_incomplete()
    test_write_files_writes_both_copies()
    test_config()
    test_config_errors()
    test_main_reports_bad_config()
    test_main_stops_when_read_fails()
    test_config_path_and_user_override()
    test_user_login_validation()
    test_site_author_comes_from_data()
    test_pages_workflow()
    test_search_cap()
    test_all_pages_fail()
    test_page_error()
    test_comment_attention()
    test_collect_attention()
    test_attention_failure_is_incomplete()
    test_build_doc_attention()
    test_write_badges()
    test_site_theme_and_notifications()
    print("all tracker tests passed")
