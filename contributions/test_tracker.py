#!/usr/bin/env python3
"""Tests for refresh.py. Run: python3 test_tracker.py

They use a fake API and one temporary git repo, so they make no network calls
and never touch the cache or the real data.
"""

import http.server
import importlib.util
import inspect
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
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
                 "updated_at": "2026-12-02T00:00:00Z",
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


def copy_notifications():
    return {key: set(value) if isinstance(value, set) else value
            for key, value in refresh.NOTIFICATIONS.items()}


def copy_alerts():
    saved = dict(refresh.ALERTS)
    saved["smtp"] = dict(refresh.ALERTS["smtp"])
    saved["smtp"]["to"] = list(refresh.ALERTS["smtp"]["to"])
    return saved


class FakeSMTPServer:
    """A tiny plain SMTP server on localhost for the alert email test."""

    def __init__(self):
        self.messages = []
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.wfile.write(b"220 localhost ESMTP\r\n")
                while True:
                    line = self.rfile.readline()
                    if not line:
                        break
                    text = line.decode("utf-8", "replace").strip()
                    upper = text.upper()
                    if upper.startswith(("EHLO", "HELO")):
                        self.wfile.write(b"250 localhost\r\n")
                    elif upper.startswith(("MAIL FROM", "RCPT TO")):
                        self.wfile.write(b"250 OK\r\n")
                    elif upper.startswith("DATA"):
                        self.wfile.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                        chunks = []
                        while True:
                            data = self.rfile.readline()
                            if not data or data in (b".\r\n", b".\n"):
                                break
                            chunks.append(data)
                        outer.messages.append(b"".join(chunks).decode("utf-8", "replace"))
                        self.wfile.write(b"250 OK\r\n")
                    elif upper.startswith("QUIT"):
                        self.wfile.write(b"221 Bye\r\n")
                        break
                    else:
                        self.wfile.write(b"250 OK\r\n")

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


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
                        "totals", "repos", "merges", "closed", "waiting", "attention",
                        "notification_settings", "sync"}
    assert doc["notification_settings"] == {"badge_open_prs": False}
    assert doc["sync"] == {"repo": "", "branch": "notification-state",
                         "path": "notification-state.json", "store": "branch",
                         "file": "notification-state.json"}
    assert totals["attention"] == 0 and totals["attention_complete"] is True
    assert doc["waiting"] == [] and totals["waiting"] == 0 and totals["waiting_complete"] is True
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
    saved = (refresh.AUTHOR, dict(refresh.WEIGHTS), dict(refresh.KIND_OVERRIDES),
             dict(refresh.CLOSED_OVERRIDES),
             copy_notifications(), dict(refresh.SYNC), copy_alerts())
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        path.write_text(json.dumps({
            "author": "alice",
            "weights": {"impact": 0.5},
            "overrides": {"o/r#7": "docs"},
            "closed_overrides": {
                "o/r#8": {"reason": "not_accepted", "next_step": "Open an issue instead."},
                "o/r#9": {"next_step": "Reply with the missing steps."},
            },
            "notifications": {
                "mode": "webhook",
                "webhook_format": "discord",
                "open_prs": ["o/r#7"],
                "mute_repos": ["o/Quiet"],
                "mute_types": ["open_pr", "reverted"],
                "badge_open_prs": True,
            },
            "alerts": {
                "enabled": True,
                "webhook_url": "https://example.com/hook",
                "smtp": {"host": "smtp.example.com", "port": 465, "user": "u@example.com",
                         "password": "pw", "from": "alerts@example.com",
                         "to": ["a@example.com", "b@example.com"]},
            },
            "sync": {
                "repo": "Bindles/merge-tracker",
                "branch": "notification-state",
                "path": "notification-state.json",
                "store": "file",
                "file": "state/local.json",
            },
        }))
        try:
            assert refresh.apply_config(refresh.load_config(path)) == "alice"
            assert abs(sum(refresh.WEIGHTS.values()) - 1) < 1e-9
            assert refresh.KIND_OVERRIDES[("o/r", 7)] == "docs"
            assert refresh.CLOSED_OVERRIDES[("o/r", 8)] == {
                "reason": "not_accepted", "next_step": "Open an issue instead."}
            assert refresh.CLOSED_OVERRIDES[("o/r", 9)] == {
                "reason": None, "next_step": "Reply with the missing steps."}
            assert refresh.NOTIFICATIONS["mode"] == "webhook"
            assert refresh.NOTIFICATIONS["webhook_format"] == "discord"
            assert refresh.NOTIFICATIONS["open_prs"] == {("o/r", 7)}
            assert refresh.NOTIFICATIONS["mute_repos"] == {"o/quiet"}
            assert refresh.NOTIFICATIONS["mute_types"] == {"open_pr", "reverted"}
            assert refresh.NOTIFICATIONS["badge_open_prs"] is True
            assert refresh.ALERTS == {
                "enabled": True, "webhook_url": "https://example.com/hook",
                "smtp": {"host": "smtp.example.com", "port": 465, "user": "u@example.com",
                         "password": "pw", "from": "alerts@example.com",
                         "to": ["a@example.com", "b@example.com"]},
            }
            assert refresh.SYNC == {"repo": "Bindles/merge-tracker",
                                   "branch": "notification-state",
                                   "path": "notification-state.json",
                                   "store": "file", "file": "state/local.json"}
            row = {"additions": 10, "deletions": 2, "repo_stars": 100, "files": 1,
                   "comments": 0, "review_comments": 0, "kind": "code"}
            total, _ = refresh.score(row)
            assert 0 <= total <= 100, total
            saved_env = os.environ.get("GITHUB_REPOSITORY")
            os.environ["GITHUB_REPOSITORY"] = "Env/repo"
            try:
                refresh.apply_config({})
                assert refresh.SYNC == {"repo": "Env/repo", "branch": "notification-state",
                                       "path": "notification-state.json", "store": "branch",
                                       "file": "notification-state.json"}
                assert refresh.ALERTS["enabled"] is False and refresh.ALERTS["webhook_url"] == ""
            finally:
                if saved_env is None:
                    os.environ.pop("GITHUB_REPOSITORY", None)
                else:
                    os.environ["GITHUB_REPOSITORY"] = saved_env
        finally:
            refresh.AUTHOR = saved[0]
            refresh.WEIGHTS.clear()
            refresh.WEIGHTS.update(saved[1])
            refresh.KIND_OVERRIDES.clear()
            refresh.KIND_OVERRIDES.update(saved[2])
            refresh.CLOSED_OVERRIDES.clear()
            refresh.CLOSED_OVERRIDES.update(saved[3])
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update(saved[4])
            refresh.SYNC.clear()
            refresh.SYNC.update(saved[5])
            refresh.ALERTS.clear()
            refresh.ALERTS.update(saved[6])
    print("config: author, normalized weights, overrides, notifications, alerts, and sync")


def test_config_errors():
    saved = (refresh.AUTHOR, dict(refresh.WEIGHTS), dict(refresh.KIND_OVERRIDES),
             dict(refresh.CLOSED_OVERRIDES),
             copy_notifications(), dict(refresh.SYNC), copy_alerts())
    cases = [
        ("{", "Could not read"),
        ('{"author": 7}', "author must be a string"),
        ('{"weights": {"bogus": 1}}', "Unknown weight"),
        ('{"weights": {"impact": -1}}', "0 or more"),
        ('{"weights": {"impact": 0, "reach": 0, "scope": 0, "talk": 0, "kind": 0}}',
         "above 0"),
        ('{"overrides": {"o/r": "docs"}}', "owner/repo#123"),
        ('{"overrides": {"o/r#7": "nope"}}', "one of"),
        ('{"closed_overrides": []}', "must be an object"),
        ('{"closed_overrides": {"o/r#7": "nope"}}', "must be an object"),
        ('{"closed_overrides": {"o/r": {"reason": "unclear"}}}', "owner/repo#123"),
        ('{"closed_overrides": {"o/r#7": {}}}', "needs reason or next_step"),
        ('{"closed_overrides": {"o/r#7": {"reason": "bad"}}}', "one of"),
        ('{"closed_overrides": {"o/r#7": {"reason": "unclear", "next_step": ""}}}',
         "non-empty string"),
        ('{"closed_overrides": {"o/r#7": {"reason": "unclear", "step": "x"}}}',
         "unknown field"),
        ('{"notifications": []}', "must be an object"),
        ('{"notifications": {"mode": "email"}}', "one of none, digest, webhook"),
        ('{"notifications": {"webhook_format": "teams"}}', "auto, slack, discord, json"),
        ('{"notifications": {"open_prs": "o/r#7"}}', "must be a list"),
        ('{"notifications": {"open_prs": ["o/r"]}}', "owner/repo#123"),
        ('{"notifications": {"open_prs": [7]}}', "owner/repo#123"),
        ('{"notifications": {"mute_repos": "o/r"}}', "must be a list"),
        ('{"notifications": {"mute_repos": ["o/r#1"]}}', "owner/repo"),
        ('{"notifications": {"mute_repos": [7]}}', "owner/repo"),
        ('{"notifications": {"mute_types": "comment"}}', "must be a list"),
        ('{"notifications": {"mute_types": ["bogus"]}}',
         "one of comment, review_requested, open_pr, reverted, incomplete"),
        ('{"notifications": {"badge_open_prs": "yes"}}', "true or false"),
        ('{"notifications": {"extra": 1}}', "unknown field"),
        ('{"sync": []}', "must be an object"),
        ('{"sync": {"repo": 7}}', "owner/repo"),
        ('{"sync": {"repo": "o/r/extra"}}', "owner/repo"),
        ('{"sync": {"branch": "bad branch"}}', "branch"),
        ('{"sync": {"branch": "../x"}}', "branch"),
        ('{"sync": {"path": "../x"}}', "path"),
        ('{"sync": {"path": "/abs.json"}}', "path"),
        ('{"sync": {"extra": 1}}', "unknown field"),
        ('{"sync": {"store": "git"}}', "branch or file"),
        ('{"sync": {"file": "../x"}}', "file"),
        ('{"alerts": []}', "must be an object"),
        ('{"alerts": {"enabled": "yes"}}', "true or false"),
        ('{"alerts": {"extra": 1}}', "unknown field"),
        ('{"alerts": {"webhook_url": 7}}', "must be a string"),
        ('{"alerts": {"webhook_url": "ftp://x"}}', "http://"),
        ('{"alerts": {"enabled": true}}', "no webhook_url or smtp host"),
        ('{"alerts": {"smtp": []}}', "must be an object"),
        ('{"alerts": {"smtp": {"extra": 1}}}', "unknown field"),
        ('{"alerts": {"smtp": {"port": "25"}}}', "port"),
        ('{"alerts": {"smtp": {"port": 70000}}}', "port"),
        ('{"alerts": {"smtp": {"host": "h", "to": []}}}', "at least one address"),
        ('{"alerts": {"smtp": {"host": "h", "to": ["a@b.c"]}}}', "from or user"),
        ('{"alerts": {"smtp": {"host": "h", "to": ["nope"], "from": "a@b.c"}}}',
         "email addresses"),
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
            refresh.CLOSED_OVERRIDES.clear()
            refresh.CLOSED_OVERRIDES.update(saved[3])
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update(saved[4])
            refresh.SYNC.clear()
            refresh.SYNC.update(saved[5])
            refresh.ALERTS.clear()
            refresh.ALERTS.update(saved[6])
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
    html = (refresh.HERE / "site" / "public" / "index.html").read_text(encoding="utf-8")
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
    assert "push:" in text and "branches: [main]" in text
    assert "contributions/site/public/**" in text
    assert "python3 contributions/test_tracker.py" in text
    assert "name: Run the tracker tests" in text
    assert "name: Run the dashboard browser test" in text
    assert "python3 contributions/browser_test.py" in text
    assert "needs: test" in text and "if: github.event_name != 'push'" in text
    assert "python3 contributions/refresh.py --refresh" in text
    assert "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in text
    assert "ALERT_WEBHOOK_URL: ${{ secrets.ALERT_WEBHOOK_URL }}" in text
    assert "contributions/alert_state.json" in text
    assert "contributions/notification-state.json" in text
    assert "actions/upload-pages-artifact" in text
    assert "needs: [test, refresh]" in text
    assert "needs.test.result == 'success'" in text
    assert "needs.refresh.result == 'skipped'" in text
    assert "actions/deploy-pages" in text
    assert "name: Wait for the uploaded site" in text
    assert "contributions/site/public/badge.svg" in text
    assert "contributions/site/public/card.svg" in text
    assert "NOTIFY_WEBHOOK_URL: ${{ secrets.NOTIFY_WEBHOOK_URL }}" in text
    assert "NOTIFY_SMTP_HOST: ${{ secrets.NOTIFY_SMTP_HOST }}" in text
    assert "NOTIFY_EMAIL_TO: ${{ secrets.NOTIFY_EMAIL_TO }}" in text
    assert "contributions/notify_state.json" in text
    print("workflow: tracker tests, push-to-main Pages deploy, schedule, manual run, notifications")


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


def test_fetch_updates_stale_bare_clone():
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        dest = Path(tmp) / "dest"
        subprocess.run(["git", "init", "-q", "-b", "main", str(src)], check=True)

        def git(path, *args):
            return subprocess.run(["git", "-C", str(path), *args],
                                  check=True, capture_output=True, text=True).stdout

        git(src, "config", "user.email", "t@example.com")
        git(src, "config", "user.name", "t")
        (src / "f").write_text("a")
        git(src, "add", "f")
        git(src, "commit", "-qm", "one")
        subprocess.run(["git", "clone", "-q", "--bare", "--single-branch",
                        src.as_uri(), str(dest)], check=True)
        (src / "f").write_text("b")
        git(src, "commit", "-qam", "two")
        newest = git(src, "rev-parse", "main").strip()
        assert git(dest, "rev-parse", "main").strip() != newest
        refresh.fetch_clone(dest)
        assert git(dest, "rev-parse", "main").strip() == newest
    print("revert fetch: updates the default branch of an existing bare clone")


def test_write_files_writes_both_copies():
    with tempfile.TemporaryDirectory() as tmp:
        saved = refresh.HERE
        refresh.HERE = Path(tmp)
        try:
            rows = [{"repo": "o/r", "number": 1, "title": "fix: one", "url": "u",
                     "merged_at": "2026-12-01T00:00:00Z", "additions": 10, "deletions": 2,
                     "files": 1, "kind": "code", "commits": 2, "comments": 1,
                     "review_comments": 0, "pull_review_comments": 0, "merge_commit": "abc",
                     "repo_stars": 5, "hours_to_merge": 1.0, "score": 30.0,
                     "parts": {"impact": 1}, "tier": "small", "reverted": False,
                     "reverted_by": None, "updated_at": "2026-12-02T00:00:00Z"}]
            merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
            closed = refresh.Result([{
                "repo": "o/r", "number": 2, "title": "old", "url": "u2",
                "closed_at": "2026-12-02T00:00:00Z", "closed_by": "bob",
                "closed_by_you": False, "close_reason": "duplicate",
                "reason_label": "Duplicate", "reason_detail": "x", "reason_quote": "x",
                "reason_url": "u2", "revive": "no", "next_step": "none",
                "updated_at": "u"}], 1, 1)
            doc = refresh.build_doc(merged, closed)
            refresh.write_files(doc)
            full_text = (Path(tmp) / "merges.json").read_text(encoding="utf-8")
            site_text = (Path(tmp) / "site" / "public" / "data.json").read_text(encoding="utf-8")
            full = json.loads(full_text)
            site = json.loads(site_text)
            assert full["totals"]["merges"] == 1 and site["totals"]["merges"] == 1
            assert "parts" in full["merges"][0] and "parts" not in site["merges"][0]
            assert set(site["merges"][0]) == {"repo", "number", "title", "url", "merged_at",
                                              "additions", "deletions", "files", "score", "tier",
                                              "reverted"}
            assert "closed_by" in full["closed"][0] and "closed_by" not in site["closed"][0]
            assert "repos" not in site and "reference_points" not in site and "stale" not in site
            assert site["author"] == full["author"] and site["weights"] == full["weights"]
            assert site["sync"] == full["sync"] and site["totals"] == full["totals"]
            assert "\n" not in site_text.strip() and len(site_text) < len(full_text)
        finally:
            refresh.HERE = saved
    print("write_files: full merges.json and a slim compact data.json")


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


def open_pr(**changes):
    """One open pull request node shaped like the GraphQL answer."""
    pr = {
        "number": 7, "title": "open work", "url": "https://github.com/o/r/pull/7",
        "state": "OPEN", "isDraft": False,
        "createdAt": "2026-12-13T00:00:00Z", "updatedAt": "2026-12-20T00:00:00Z",
        "repository": {"nameWithOwner": "o/r"},
        "comments": {"nodes": []},
        "reviews": {"nodes": []},
        "commits": {"nodes": [{"commit": {"committedDate": "2026-12-14T00:00:00Z"}}]},
        "reviewThreads": {"nodes": []},
        "statusCheckRollup": {"state": "SUCCESS", "contexts": {"nodes": []}},
    }
    pr.update(changes)
    return pr


NOW = datetime(2026, 12, 24, 4, 0, tzinfo=timezone.utc)


def person(login, typ="User"):
    return {"login": login, "__typename": typ}


def test_waiting_comments():
    comment = {"author": person("bob"), "body": "Can you check this edge case?",
               "createdAt": "2026-12-20T10:00:00Z",
               "url": "https://github.com/o/r/pull/7#issuecomment-11"}
    pr = open_pr(comments={"nodes": [comment]})
    waiting, alert, open_alert, stale = refresh.waiting_for_pr(pr, "alice", NOW)
    assert waiting["kind"] == "comment" and waiting["id"] == "wait:o/r#7"
    assert waiting["action"] == "Reply to @bob" and waiting["waiting_on"] == "@bob"
    assert "edge case" in waiting["detail"] and waiting["url"] == comment["url"]
    assert waiting["stale"] is False
    assert alert["kind"] == "comment" and "@bob" in alert["detail"]
    assert alert["url"] == comment["url"]
    assert open_alert["kind"] == "open_pr" and stale is None

    answered = dict(comment, author=person("alice"), body="Fixed in the latest push.",
                    createdAt="2026-12-20T12:00:00Z")
    pr = open_pr(comments={"nodes": [comment, answered]})
    assert refresh.waiting_for_pr(pr, "alice", NOW)[0] is None

    thanks = {"author": person("bob"), "body": "Thanks!", "createdAt": "2026-12-20T10:00:00Z",
              "url": "u"}
    assert refresh.waiting_for_pr(open_pr(comments={"nodes": [thanks]}), "alice", NOW)[0] is None

    mention = {"author": person("bob"), "body": "Thanks @alice!",
               "createdAt": "2026-12-20T10:00:00Z", "url": "u"}
    got = refresh.waiting_for_pr(open_pr(comments={"nodes": [mention]}), "alice", NOW)[0]
    assert got and got["kind"] == "comment"

    # Bot noise is ignored; a bot that asks for something counts.
    for body in ("Review complete. [View report](https://app.example/x?view=reviews)",
                 "No actionable comments were generated in the recent review.",
                 "All committers have signed the CLA.",
                 "**0 issues found across 1 file.**"):
        noise = {"author": person("coderabbitai", "Bot"), "body": body,
                 "createdAt": "2026-12-21T10:00:00Z", "url": "u"}
        got = refresh.waiting_for_pr(open_pr(comments={"nodes": [noise]}), "alice", NOW)[0]
        assert got is None, (body, got)
    asked = {"author": person("helperbot", "Bot"), "body": "Please sign the CLA.",
             "createdAt": "2026-12-21T10:00:00Z", "url": "u"}
    got = refresh.waiting_for_pr(open_pr(comments={"nodes": [asked]}), "alice", NOW)[0]
    assert got and got["kind"] == "comment" and got["waiting_on"] == "@helperbot"

    # Merged or closed pull requests never enter the queue.
    for changes in ({"state": "MERGED"}, {"state": "CLOSED"}, {"merged": True}):
        pr = open_pr(comments={"nodes": [comment]}, **changes)
        assert refresh.waiting_for_pr(pr, "alice", NOW) == (None, None, None, None)
    print("waiting: comments wait until answered; bot noise skipped; merged and closed hidden")


def test_waiting_threads_and_reviews():
    thread = {"isResolved": False, "isOutdated": False, "comments": {"nodes": [
        {"author": person("bob"), "body": "Please rename this.",
         "createdAt": "2026-12-20T10:00:00Z", "url": "r31"},
        {"author": person("alice"), "body": "Done in the latest commit.",
         "createdAt": "2026-12-20T11:00:00Z", "url": "r32"}]}}
    assert refresh.waiting_for_pr(open_pr(reviewThreads={"nodes": [thread]}), "alice", NOW)[0] is None

    thread["comments"]["nodes"] = thread["comments"]["nodes"][:1]
    got = refresh.waiting_for_pr(open_pr(reviewThreads={"nodes": [thread]}), "alice", NOW)[0]
    assert got["kind"] == "comment" and "rename" in got["detail"]
    resolved = dict(thread, isResolved=True)
    assert refresh.waiting_for_pr(open_pr(reviewThreads={"nodes": [resolved]}), "alice", NOW)[0] is None
    outdated = dict(thread, isOutdated=True)
    assert refresh.waiting_for_pr(open_pr(reviewThreads={"nodes": [outdated]}), "alice", NOW)[0] is None

    review = {"author": person("carol"), "state": "CHANGES_REQUESTED",
              "submittedAt": "2026-12-20T09:00:00Z", "body": "Please split this function."}
    got = refresh.waiting_for_pr(open_pr(reviews={"nodes": [review]}), "alice", NOW)[0]
    assert got["kind"] == "changes_requested"
    assert got["action"] == "Address changes from @carol" and got["waiting_on"] == "@carol"
    assert "split this function" in got["detail"]

    approved = {"author": person("carol"), "state": "APPROVED",
                "submittedAt": "2026-12-21T09:00:00Z", "body": ""}
    assert refresh.waiting_for_pr(open_pr(reviews={"nodes": [review, approved]}), "alice", NOW)[0] is None

    pushed = open_pr(reviews={"nodes": [review]},
                     commits={"nodes": [{"commit": {"committedDate": "2026-12-21T00:00:00Z"}}]})
    assert refresh.waiting_for_pr(pushed, "alice", NOW)[0] is None
    print("waiting: unresolved threads and change requests wait; answers and approvals clear them")


def test_waiting_checks_and_stale():
    checks = {"state": "FAILURE", "contexts": {"nodes": [
        {"__typename": "CheckRun", "name": "go (1.22)", "status": "COMPLETED",
         "conclusion": "FAILURE", "completedAt": "2026-12-23T10:00:00Z", "detailsUrl": "u-go"},
        {"__typename": "StatusContext", "context": "buildkite/rails", "state": "FAILURE",
         "targetUrl": "u-bk"},
        {"__typename": "CheckRun", "name": "lint", "status": "COMPLETED",
         "conclusion": "SUCCESS", "completedAt": "2026-12-23T11:00:00Z"},
    ]}}
    got = refresh.waiting_for_pr(open_pr(statusCheckRollup=checks), "alice", NOW)[0]
    assert got["kind"] == "check_failed" and got["action"] == "Fix 2 failing checks"
    assert got["waiting_on"] == "CI" and "go" in got["detail"] and "buildkite/rails" in got["detail"]
    assert got["url"] == "https://github.com/o/r/pull/7" and got["detail_url"] == "u-go"

    one = {"state": "FAILURE", "contexts": {"nodes": [
        {"__typename": "StatusContext", "context": "buildkite/rails", "state": "FAILURE",
         "targetUrl": "u-bk"}]}}
    got = refresh.waiting_for_pr(open_pr(statusCheckRollup=one), "alice", NOW)[0]
    assert got["action"] == "Fix failing check: buildkite/rails"

    # A failing check and an unanswered comment: the comment is the one thing to do.
    comment = {"author": person("bob"), "body": "Can you check this?",
               "createdAt": "2026-12-20T10:00:00Z", "url": "c"}
    got = refresh.waiting_for_pr(open_pr(statusCheckRollup=one, comments={"nodes": [comment]}),
                                 "alice", NOW)[0]
    assert got["kind"] == "comment"

    old = open_pr(updatedAt="2026-12-10T00:00:00Z")
    got, _, _, stale = refresh.waiting_for_pr(old, "alice", NOW)
    assert got["kind"] == "stale" and got["action"] == "Nudge reviewer or update the PR"
    assert got["waiting_on"] == "Maintainer review" and "14 days" in got["detail"]
    assert got["stale"] is True and got["days_inactive"] == 14.2
    assert stale["kind"] == "pr" and stale["number"] == 7
    draft = open_pr(updatedAt="2026-12-10T00:00:00Z", isDraft=True)
    assert refresh.waiting_for_pr(draft, "alice", NOW)[0]["action"] == "Update or close this draft"
    # 10.5 days rounds up to 11, not down to 10.
    half = open_pr(updatedAt="2026-12-13T16:00:00Z")
    got, _, _, stale = refresh.waiting_for_pr(half, "alice", NOW)
    assert got["kind"] == "stale" and got["detail"] == "No activity for 11 days.", got["detail"]
    assert stale["reason"] == "no activity for 11 days", stale["reason"]
    fresh = open_pr(updatedAt="2026-12-23T00:00:00Z")
    assert refresh.waiting_for_pr(fresh, "alice", NOW)[0] is None
    print("waiting: failing checks, status contexts, stale and draft pull requests")


def test_collect_open():
    saved = (refresh.AUTHOR, refresh.api, refresh.graphql, refresh.TOKEN)
    refresh.AUTHOR = "alice"
    refresh.TOKEN = "t"
    nodes = [
        open_pr(number=7, comments={"nodes": [
            {"author": person("bob"), "body": "Can you check this?",
             "createdAt": "2026-12-20T10:00:00Z", "url": "u7"}]}),
        open_pr(number=8, title="old work", url="https://github.com/o/r/pull/8",
                createdAt="2026-12-01T00:00:00Z", updatedAt="2026-12-10T00:00:00Z"),
    ]
    calls = []

    def fake_graphql(query, variables=None):
        calls.append(variables)
        return {"user": {"pullRequests": {"totalCount": 2, "pageInfo": {"hasNextPage": False},
                                          "nodes": nodes}}}

    def fake_api(url, refresh_flag=True):
        assert "review-requested:alice" in url, url
        return {"total_count": 1, "items": [
            {"repository_url": "https://api.github.com/repos/o/r", "number": 9,
             "title": "review me", "html_url": "https://github.com/o/r/pull/9",
             "created_at": "2026-12-14T00:00:00Z", "comments": 0, "user": {"login": "carol"}}]}

    refresh.graphql, refresh.api = fake_graphql, fake_api
    try:
        waiting, attention, stale, complete = refresh.collect_open(True)
    finally:
        refresh.AUTHOR, refresh.api, refresh.graphql, refresh.TOKEN = saved
    assert complete is True and len(calls) == 1
    assert [item["number"] for item in waiting] == [7, 8]
    assert waiting[0]["kind"] == "comment" and waiting[1]["kind"] == "stale"
    kinds = [item["kind"] for item in attention]
    assert kinds.count("open_pr") == 2 and "comment" in kinds and "review_requested" in kinds
    assert len(stale) == 1 and stale[0]["number"] == 8
    print("collect_open: one GraphQL call builds the queue and open alerts")


def test_collect_open_failure():
    saved = (refresh.AUTHOR, refresh.api, refresh.graphql, refresh.TOKEN)
    refresh.AUTHOR = "alice"
    refresh.TOKEN = "t"

    def broken(query, variables=None):
        raise RuntimeError("GitHub GraphQL error 502")

    warnings = []
    refresh.graphql = broken
    try:
        result = refresh.collect_open(True, warn=warnings.append)
        refresh.TOKEN = ""
        no_token = refresh.collect_open(True, warn=warnings.append)
    finally:
        refresh.AUTHOR, refresh.api, refresh.graphql, refresh.TOKEN = saved
    assert result == ([], [], [], False)
    assert no_token == ([], [], [], False)
    assert any("502" in warning for warning in warnings), warnings
    assert any("GITHUB_TOKEN" in warning for warning in warnings), warnings
    print("collect_open: a failed GraphQL read or missing token marks the check incomplete")


def test_main_aborts_when_open_check_fails():
    with tempfile.TemporaryDirectory() as tmp:
        saved = (refresh.HERE, refresh.AUTHOR, refresh.collect_merged, refresh.collect_closed,
                 refresh.collect_closed_details, refresh.collect_reverts, refresh.collect_open,
                 sys.argv)
        refresh.HERE = Path(tmp)
        (Path(tmp) / "config.json").write_text('{"author": "alice"}')
        (Path(tmp) / "merges.json").write_text('{"keep": true}')
        before = (Path(tmp) / "merges.json").read_text()

        def rows(*args, **kwargs):
            return refresh.Merged(
                rows=[{"repo": "o/r", "number": 1, "title": "t", "url": "u",
                       "merged_at": "2026-12-01T00:00:00Z", "additions": 1, "deletions": 1,
                       "files": 1, "score": 1.0, "tier": "tiny", "reverted": False}],
                total=1, pages=1, repos={"o/r": {"stars": 1}})

        refresh.collect_merged = rows
        refresh.collect_closed = lambda *a, **k: refresh.Result([], 0, 0)
        refresh.collect_closed_details = lambda *a, **k: (True, {})
        refresh.collect_reverts = lambda *a, **k: ({}, True)
        refresh.collect_open = lambda *a, **k: ([], [], [], False)
        try:
            sys.argv = ["refresh.py"]
            code = refresh.main()
        finally:
            (refresh.HERE, refresh.AUTHOR, refresh.collect_merged, refresh.collect_closed,
             refresh.collect_closed_details, refresh.collect_reverts, refresh.collect_open,
             sys.argv) = saved
        assert code == 1
        assert (Path(tmp) / "merges.json").read_text() == before
    print("main: stops and writes nothing when the waiting check fails")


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


def test_closed_reason_classification():
    row = {"repo": "o/r", "number": 1, "title": "fix: thing", "url": "pr-url",
           "closed_at": "2026-12-16T02:20:55Z"}
    bot = {"id": 1, "user": {"login": "coderabbitai[bot]", "type": "Bot"},
           "body": "<!-- coderabbit-ai-generated:v1 --> Review failed",
           "created_at": "2026-12-15T00:00:00Z", "html_url": "bot"}
    events = [{"event": "closed", "actor": {"login": "alice", "type": "User"},
               "created_at": "2026-12-16T02:20:56Z"}]

    dup = {"id": 2, "user": {"login": "alice", "type": "User"},
           "body": "Closing as a later duplicate of #1567, which addresses #1519 first.",
           "created_at": "2026-12-16T02:20:55Z", "html_url": "c2"}
    got = refresh.classify_closed(row, [bot, dup], [], events, "alice")
    assert got["close_reason"] == "duplicate" and got["revive"] == "no"
    assert got["closed_by"] == "alice" and got["closed_by_you"] is True
    assert "#1567" in got["reason_quote"] and got["reason_url"] == "c2"

    done = {"id": 3, "user": {"login": "alice", "type": "User"},
            "body": "The skill already names these pages on line 8, so this adds a second list.",
            "created_at": "2026-12-13T02:51:11Z", "html_url": "c3"}
    events3 = [{"event": "closed", "actor": {"login": "alice", "type": "User"},
                "created_at": "2026-12-13T02:51:12Z"}]
    got = refresh.classify_closed(row, [bot, done], [], events3, "alice")
    assert got["close_reason"] == "already_done" and got["revive"] == "no"

    review = {"user": {"login": "tmccombs", "type": "User"}, "state": "CHANGES_REQUESTED",
              "body": "See the linked issue", "submitted_at": "2026-12-09T06:58:23Z",
              "html_url": "r1"}
    refuse = {"id": 4, "user": {"login": "tmccombs", "type": "User"},
              "body": "Please refrain from posting AI generated comments on PRs. See CONTRIBUTING.md",
              "created_at": "2026-12-11T06:37:50Z", "html_url": "c4"}
    events4 = [{"event": "closed", "actor": {"login": "tmccombs", "type": "User"},
                "created_at": "2026-12-11T06:37:49Z"}]
    got = refresh.classify_closed(row, [refuse], [review], events4, "alice")
    assert got["close_reason"] == "not_accepted" and got["revive"] == "no"
    assert got["closed_by"] == "tmccombs" and got["closed_by_you"] is False
    assert "tmccombs" in got["reason_detail"]

    ask = {"user": {"login": "bob", "type": "User"}, "state": "CHANGES_REQUESTED",
           "body": "Please add a test for the empty case.", "submitted_at": "2026-12-10T00:00:00Z",
           "html_url": "r2"}
    events5 = [{"event": "closed", "actor": {"login": "bob", "type": "User"},
                "created_at": "2026-12-11T00:00:00Z"}]
    got = refresh.classify_closed(row, [], [ask], events5, "alice")
    assert got["close_reason"] == "needs_changes" and got["revive"] == "yes"
    assert "requested changes" in got["reason_detail"] and got["reason_url"] == "r2"

    got = refresh.classify_closed(row, [], [], events, "alice")
    assert got["close_reason"] == "closed_by_you" and got["revive"] == "yes"
    assert "without a closing comment" in got["reason_detail"]

    events_bob = [{"event": "closed", "actor": {"login": "bob", "type": "User"},
                   "created_at": "2026-12-16T02:20:56Z"}]
    got = refresh.classify_closed(row, [], [], events_bob, "alice")
    assert got["close_reason"] == "unclear" and got["revive"] == "maybe"
    assert got["closed_by"] == "bob" and got["reason_quote"] == ""

    events_bot = [{"event": "closed", "actor": {"login": "stale[bot]", "type": "Bot"},
                   "created_at": "2026-12-16T02:20:56Z"}]
    got = refresh.classify_closed(row, [], [], events_bot, "alice")
    assert got["close_reason"] == "automatic" and got["revive"] == "maybe"

    landed = {"user": {"login": "carol", "type": "User"},
              "body": "Thanks! #1999 fixed #1998 first and has landed, so I'm closing this one.",
              "created_at": "2026-12-16T02:20:55Z", "html_url": "c5"}
    events6 = [{"event": "closed", "actor": {"login": "carol", "type": "User"},
                "created_at": "2026-12-16T02:20:56Z"}]
    got = refresh.classify_closed(row, [landed], [], events6, "alice")
    assert got["close_reason"] == "duplicate" and got["revive"] == "no"

    already_open = {"user": {"login": "carol", "type": "User"},
                    "body": "#750 is already opened to fix this more broadly.",
                    "created_at": "2026-12-16T02:20:55Z", "html_url": "c6"}
    got = refresh.classify_closed(row, [already_open], [], events6, "alice")
    assert got["close_reason"] == "duplicate" and got["revive"] == "no"

    question = {"user": {"login": "carol", "type": "User"},
                "body": "The docs it has access to talks about how to do all this?",
                "created_at": "2026-12-16T02:20:55Z", "html_url": "c7"}
    got = refresh.classify_closed(row, [question], [], events6, "alice")
    assert got["close_reason"] == "needs_info" and got["revive"] == "yes"

    repro = {"user": {"login": "carol", "type": "User"},
             "body": "We could not reproduce this bug with the current main branch.",
             "created_at": "2026-12-16T02:20:55Z", "html_url": "c8"}
    got = refresh.classify_closed(row, [repro], [], events6, "alice")
    assert got["close_reason"] == "needs_info" and got["revive"] == "yes"

    policy = {"user": {"login": "carol", "type": "User"},
              "body": "This is in violation of our AI policy",
              "created_at": "2026-12-16T02:20:55Z", "html_url": "c9"}
    got = refresh.classify_closed(row, [policy], [], events6, "alice")
    assert got["close_reason"] == "not_accepted" and got["revive"] == "no"

    # A test result that says a guest was refused is not a rejection.
    guest = {"user": {"login": "alice", "type": "User"},
             "body": "The three channel tests pass: guest refused, owner granted.",
             "created_at": "2026-12-13T21:03:08Z", "html_url": "c10"}
    got = refresh.classify_closed(row, [guest], [], events_bob, "alice")
    assert got["close_reason"] == "unclear", got
    print("closed reasons: duplicate, already done, needs reply, changes, refused, self, silent, bot")


def test_collect_closed_details():
    saved_author, saved_api = refresh.AUTHOR, refresh.api
    refresh.AUTHOR = "alice"

    def fake(url, refresh_flag=False):
        if "/issues/1/timeline" in url:
            return [
                {"event": "commented", "id": 11, "user": {"login": "alice", "type": "User"},
                 "body": "Closing as duplicate of #9.", "created_at": "2026-12-16T02:20:55Z",
                 "html_url": "c11"},
                {"event": "closed", "actor": {"login": "alice", "type": "User"},
                 "created_at": "2026-12-16T02:20:56Z"},
            ]
        if "/pulls/1/reviews" in url:
            return []
        raise AssertionError("unexpected URL " + url)

    refresh.api = fake
    try:
        rows = [{"repo": "o/r", "number": 1, "title": "t", "url": "pr",
                 "comments": 1, "closed_at": "2026-12-16T02:20:56Z"}]
        complete, threads = refresh.collect_closed_details(rows, jobs=1)
    finally:
        refresh.api, refresh.AUTHOR = saved_api, saved_author
    assert complete is True
    assert rows[0]["close_reason"] == "duplicate" and rows[0]["revive"] == "no"
    assert len(threads[("o/r", 1)]) == 1 and threads[("o/r", 1)][0]["id"] == 11
    print("closed details: timeline comments give a reason and reuse for attention")


def test_unchanged_details_are_not_fetched_again():
    saved_api = refresh.api
    calls = []

    def counting(url, refresh_flag=False):
        calls.append(url)
        return fake_api({1: 2}, 2)(url, refresh_flag)

    refresh.api = counting
    try:
        first = refresh.collect_merged(False)
        assert sum("/pulls/" in url for url in calls) == 2
        previous = {(r["repo"], r["number"]): r for r in first.rows}
        calls.clear()
        second = refresh.collect_merged(False, previous=previous)
        assert sum("/pulls/" in url for url in calls) == 0, calls
        assert [(r["number"], r["score"]) for r in second.rows] == \
            [(r["number"], r["score"]) for r in first.rows]

        base = fake_api({1: 2}, 2)

        def bumped(url, refresh_flag=False):
            calls.append(url)
            batch = base(url, refresh_flag)
            if "search/issues" in url:
                for item in batch["items"]:
                    item["updated_at"] = "2026-12-20T00:00:00Z"
            return batch

        calls.clear()
        refresh.api = bumped
        refresh.collect_merged(False, previous=previous)
        assert sum("/pulls/" in url for url in calls) == 2
    finally:
        refresh.api = saved_api
    print("details: unchanged rows reuse saved values; updated rows fetch again")


def test_unchanged_closed_reasons_are_not_fetched_again():
    saved_author, saved_api = refresh.AUTHOR, refresh.api
    refresh.AUTHOR = "alice"
    calls = []

    def fake(url, refresh_flag=False):
        calls.append(url)
        if "/issues/1/timeline" in url:
            return [{"event": "closed", "actor": {"login": "alice", "type": "User"},
                     "created_at": "2026-12-16T02:20:56Z"}]
        if "/pulls/1/reviews" in url:
            return []
        raise AssertionError("unexpected URL " + url)

    refresh.api = fake
    try:
        row = {"repo": "o/r", "number": 1, "title": "t", "url": "pr",
               "closed_at": "2026-12-16T02:20:56Z", "updated_at": "2026-12-16T02:20:57Z"}
        complete, _ = refresh.collect_closed_details([row], jobs=1)
        assert complete is True and row["close_reason"] == "closed_by_you"
        assert len(calls) == 2
        calls.clear()
        again = {"repo": "o/r", "number": 1, "title": "t", "url": "pr",
                 "closed_at": "2026-12-16T02:20:56Z", "updated_at": "2026-12-16T02:20:57Z"}
        complete, _ = refresh.collect_closed_details([again], jobs=1,
                                                     previous={("o/r", 1): dict(row)})
        assert complete is True and again["close_reason"] == "closed_by_you"
        assert calls == [], calls
        fresh = dict(again, updated_at="2026-12-20T00:00:00Z")
        complete, _ = refresh.collect_closed_details([fresh], jobs=1,
                                                     previous={("o/r", 1): dict(row)})
        assert complete is True and len(calls) == 2
    finally:
        refresh.api, refresh.AUTHOR = saved_api, saved_author
    print("closed reasons: unchanged rows reuse saved reasons; updated rows fetch again")


def test_closed_details_failure_and_previous():
    saved_api = refresh.api

    def broken(url, refresh_flag=False):
        raise RuntimeError("boom")

    refresh.api = broken
    try:
        warnings = []
        old_reason = {key: "old" for key in refresh.CLOSED_REASON_FIELDS}
        old_reason["close_reason"] = "duplicate"
        row = {"repo": "o/r", "number": 1, "title": "t", "url": "pr",
               "comments": 0, "closed_at": "2026-12-16T02:20:56Z"}
        complete, threads = refresh.collect_closed_details(
            [row], warn=warnings.append, jobs=1, previous={("o/r", 1): dict(old_reason)})
        assert complete is True and row["close_reason"] == "duplicate"
        assert threads == {}
        assert any("kept the last reason" in note for note in warnings), warnings

        warnings = []
        row = {"repo": "o/r", "number": 2, "title": "t", "url": "pr",
               "comments": 0, "closed_at": "2026-12-16T02:20:56Z"}
        complete, threads = refresh.collect_closed_details([row], warn=warnings.append, jobs=1)
        assert complete is False and "close_reason" not in row
        assert any("closed:" in note and "boom" in note for note in warnings), warnings
    finally:
        refresh.api = saved_api
    print("closed details failure: keeps the last reason or marks the check incomplete")


def test_closed_reason_overrides():
    saved = (dict(refresh.CLOSED_OVERRIDES), refresh.AUTHOR, refresh.api)
    try:
        rows = [
            {"repo": "o/r", "number": 1, "close_reason": "needs_info",
             "reason_label": "Needs a reply or fix", "revive": "yes", "next_step": "old",
             "reason_quote": "Question?", "reason_url": "c1"},
            {"repo": "o/r", "number": 2, "close_reason": "unclear",
             "reason_label": "No stated reason", "revive": "maybe", "next_step": "old",
             "reason_quote": "", "reason_url": "u2"},
            {"repo": "o/r", "number": 3, "close_reason": "duplicate",
             "reason_label": "Duplicate or superseded", "revive": "no", "next_step": "keep",
             "reason_quote": "dup", "reason_url": "c3"},
        ]
        refresh.CLOSED_OVERRIDES.clear()
        refresh.CLOSED_OVERRIDES.update({
            ("o/r", 1): {"reason": "already_done",
                         "next_step": "No need to reopen; the docs cover this."},
            ("o/r", 2): {"reason": "not_accepted", "next_step": None},
            ("o/r", 3): {"reason": None, "next_step": "Follow #9 instead."},
        })
        refresh.apply_closed_overrides(rows)
        assert rows[0]["close_reason"] == "already_done"
        assert rows[0]["reason_label"] == "Already handled" and rows[0]["revive"] == "no"
        assert rows[0]["next_step"] == "No need to reopen; the docs cover this."
        assert rows[0]["reason_quote"] == "Question?" and rows[0]["reason_url"] == "c1"
        assert rows[1]["close_reason"] == "not_accepted"
        assert rows[1]["next_step"] == refresh.CLOSED_REASONS["not_accepted"]["next_step"]
        assert rows[2]["close_reason"] == "duplicate" and rows[2]["revive"] == "no"
        assert rows[2]["next_step"] == "Follow #9 instead."

        refresh.AUTHOR = "alice"
        refresh.CLOSED_OVERRIDES.clear()
        refresh.CLOSED_OVERRIDES[("o/r", 1)] = {
            "reason": "needs_info", "next_step": "Reply with the missing steps."}

        def fake(url, refresh_flag=False):
            if "/issues/1/timeline" in url:
                return [
                    {"event": "commented", "id": 11, "user": {"login": "alice", "type": "User"},
                     "body": "Closing as duplicate of #9.", "created_at": "2026-12-16T02:20:55Z",
                     "html_url": "c11"},
                    {"event": "closed", "actor": {"login": "alice", "type": "User"},
                     "created_at": "2026-12-16T02:20:56Z"},
                ]
            if "/pulls/1/reviews" in url:
                return []
            raise AssertionError("unexpected URL " + url)

        refresh.api = fake
        collected = [{"repo": "o/r", "number": 1, "title": "t", "url": "pr",
                      "comments": 1, "closed_at": "2026-12-16T02:20:56Z"}]
        complete, _ = refresh.collect_closed_details(collected, jobs=1)
        assert complete is True
        assert collected[0]["close_reason"] == "needs_info"
        assert collected[0]["reason_label"] == "Needs a reply or fix"
        assert collected[0]["revive"] == "yes"
        assert collected[0]["next_step"] == "Reply with the missing steps."
        assert collected[0]["reason_quote"] == "Closing as duplicate of #9."

        merged = refresh.Merged(rows=[], total=0, pages=1, repos={})
        doc = refresh.build_doc(merged, refresh.Result(collected, 1, 1))
        assert doc["totals"]["closed_reasons"] == {"needs_info": 1}
        assert doc["totals"]["closed_revivable"] == 1
    finally:
        refresh.CLOSED_OVERRIDES.clear()
        refresh.CLOSED_OVERRIDES.update(saved[0])
        refresh.AUTHOR, refresh.api = saved[1], saved[2]
    print("closed overrides: reason, label, revive, next step, and totals updated")


def test_build_doc_waiting():
    saved_author = refresh.AUTHOR
    refresh.AUTHOR = "alice"
    try:
        rows = [{"repo": "o/r", "number": 1, "additions": 10, "deletions": 2, "files": 1,
                 "score": 30.0, "reverted": False}]
        merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
        waiting = [
            {"id": "wait:o/r#2", "kind": "stale", "repo": "o/r", "number": 2, "title": "old",
             "url": "u2", "waiting_on": "Maintainer review", "action": "Nudge reviewer",
             "detail": "No activity for 10 days.", "created_at": "2026-12-10T00:00:00Z",
             "stale": True},
            {"id": "wait:o/r#3", "kind": "comment", "repo": "o/r", "number": 3, "title": "new",
             "url": "u3", "waiting_on": "@bob", "action": "Reply to @bob",
             "detail": "Question?", "created_at": "2026-12-20T00:00:00Z", "stale": False},
        ]
        doc = refresh.build_doc(merged, refresh.Result([], 0, 0), attention=[], waiting=waiting,
                                waiting_complete=True,
                                stale=[{"kind": "pr", "repo": "o/r", "number": 2}])
        assert doc["totals"]["waiting"] == 2 and doc["totals"]["waiting_complete"] is True
        assert [item["number"] for item in doc["waiting"]] == [3, 2]
        assert doc["stale"] == [{"kind": "pr", "repo": "o/r", "number": 2}]
        doc = refresh.build_doc(merged, refresh.Result([], 0, 0), waiting=[], waiting_complete=False)
        assert doc["totals"]["waiting"] == 0 and doc["totals"]["waiting_complete"] is False
        assert "incomplete:waiting" in [item["id"] for item in doc["attention"]]
    finally:
        refresh.AUTHOR = saved_author
    print("build_doc waiting: queue, totals, stale list, and incomplete marker")


def test_build_doc_closed_reasons():
    saved_author = refresh.AUTHOR
    refresh.AUTHOR = "alice"
    try:
        rows = [{"repo": "o/r", "number": 1, "additions": 10, "deletions": 2, "files": 1,
                 "score": 30.0, "reverted": False}]
        merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
        closed_rows = [
            {"repo": "o/r", "number": 2, "title": "dup", "url": "u2",
             "closed_at": "2026-12-02T00:00:00Z", "comments": 1,
             "close_reason": "duplicate", "revive": "no", "reason_quote": "Closing as duplicate",
             "reason_label": "Duplicate or superseded", "reason_detail": "@alice: ...",
             "next_step": "No need to reopen.", "reason_url": "c2"},
            {"repo": "o/r", "number": 3, "title": "fix", "url": "u3",
             "closed_at": "2026-12-03T00:00:00Z", "comments": 0,
             "close_reason": "closed_by_you", "revive": "yes", "reason_quote": "",
             "reason_label": "Closed by you", "reason_detail": "Closed by @alice.",
             "next_step": "Reopen it if the change still fits.", "reason_url": "u3"},
        ]
        closed = refresh.Result(closed_rows, 2, 1)
        doc = refresh.build_doc(merged, closed, closed_reasons_complete=False)
        totals = doc["totals"]
        assert totals["closed_reasons"] == {"duplicate": 1, "closed_by_you": 1}
        assert totals["closed_revivable"] == 1 and totals["closed_with_reason"] == 1
        assert totals["closed_reasons_complete"] is False
        ids = [item["id"] for item in doc["attention"]]
        assert "incomplete:closed" in ids, ids
        assert any("closed pull request reasons" in item["detail"] for item in doc["attention"])
    finally:
        refresh.AUTHOR = saved_author
    print("build_doc closed reasons: counts and incomplete marker")


def test_write_md_closed_reasons():
    with tempfile.TemporaryDirectory() as tmp:
        saved = refresh.HERE
        refresh.HERE = Path(tmp)
        try:
            rows = [{"repo": "o/r", "number": 1, "title": "fix: one", "url": "u",
                     "merged_at": "2026-12-01T00:00:00Z", "additions": 10, "deletions": 2,
                     "files": 1, "score": 30.0, "repo_stars": 5, "reverted": False}]
            merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
            closed = refresh.Result([{
                "repo": "o/r", "number": 2, "title": "old | thing", "url": "u2",
                "closed_at": "2026-12-02T00:00:00Z", "comments": 1,
                "close_reason": "needs_changes", "revive": "yes",
                "reason_quote": "Please add tests", "reason_label": "Changes or update needed",
                "reason_detail": '@bob: "Please add tests"', "reason_url": "c2",
                "next_step": "Fix the feedback, rebase if needed, then ask to reopen or open a new pull request.",
            }], 1, 1)
            refresh.write_md(refresh.build_doc(merged, closed))
            text = (Path(tmp) / "MERGES.md").read_text()
            assert "| PR | Title | Repo | Closed | Why it closed | Next step |" in text
            assert "Changes or update needed" in text and "Please add tests" in text
            assert "old / thing" in text and "Reasons: Changes or update needed (1)." in text
            assert "1 could get another try" in text and "([source](c2))" in text
        finally:
            refresh.HERE = saved
    print("write_md closed reasons: reason, source link, and next step")


def notification_doc():
    return {
        "author": "alice",
        "generated_at": "2026-12-16T03:17:00+00:00",
        "attention": [
            {"id": "comment:o/r#1:11", "kind": "comment",
             "title": "Comment needs a review",
             "detail": '@bob commented on o/r#1: "Please check this."',
             "repo": "o/r", "number": 1, "created_at": "2026-12-16T01:00:00Z",
             "url": "https://github.com/o/r/pull/1#issuecomment-11"},
            {"id": "review:o/r#9", "kind": "review_requested",
             "title": "Review requested",
             "detail": "o/r#9 asks for your review. Opened by @carol.",
             "repo": "o/r", "number": 9, "created_at": "2026-12-15T00:00:00Z",
             "url": "https://github.com/o/r/pull/9"},
            {"id": "open:o/r#7", "kind": "open_pr", "title": "Open pull request",
             "detail": "o/r#7 is open and waits for review (opened 2026-12-13).",
             "repo": "o/r", "number": 7, "created_at": "2026-12-13T00:00:00Z",
             "url": "https://github.com/o/r/pull/7"},
            {"id": "open:o/r#8", "kind": "open_pr", "title": "Open pull request",
             "detail": "o/r#8 is open and waits for review (opened 2026-12-14).",
             "repo": "o/r", "number": 8, "created_at": "2026-12-14T00:00:00Z",
             "url": "https://github.com/o/r/pull/8"},
            {"id": "reverted:o/r#2", "kind": "reverted", "title": "Merge was reverted",
             "detail": "o/r#2 was reverted.", "repo": "o/r", "number": 2,
             "created_at": "2026-12-12T00:00:00Z", "url": "u2"},
            {"id": "incomplete:data", "kind": "incomplete", "title": "Incomplete",
             "detail": "A read failed.", "created_at": "2026-12-16T03:17:00Z"},
        ],
    }


def test_notification_filter():
    saved = copy_notifications()
    try:
        refresh.NOTIFICATIONS.clear()
        refresh.NOTIFICATIONS.update({"mode": "webhook", "webhook_format": "auto",
                                      "open_prs": set()})
        doc = notification_doc()
        ids = [item["id"] for item in refresh.notification_items(doc)]
        assert ids == ["comment:o/r#1:11", "review:o/r#9"], ids
        refresh.NOTIFICATIONS["open_prs"] = {("o/r", 7)}
        ids = [item["id"] for item in refresh.notification_items(doc)]
        assert ids == ["comment:o/r#1:11", "review:o/r#9", "open:o/r#7"], ids
    finally:
        refresh.NOTIFICATIONS.clear()
        refresh.NOTIFICATIONS.update(saved)
    print("notification filter: comments and reviews only, chosen open PRs included")


def test_notification_mutes():
    saved = copy_notifications()
    saved_author = refresh.AUTHOR
    try:
        refresh.AUTHOR = "alice"
        refresh.NOTIFICATIONS.clear()
        refresh.NOTIFICATIONS.update({
            "mode": "webhook", "webhook_format": "auto", "open_prs": {("o/r", 2)},
            "mute_repos": {"o/quiet"}, "mute_types": {"reverted"},
            "badge_open_prs": False,
        })
        rows = [{"repo": "o/r", "number": 9, "title": "fix", "url": "u9",
                 "additions": 1, "deletions": 1, "files": 1, "score": 0.0,
                 "reverted": True,
                 "reverted_by": {"sha": "abcdef123456", "date": "2026-12-12T00:00:00Z",
                                 "url": "rc"}}]
        merged = refresh.Merged(rows=rows, total=1, pages=1, repos={"o/r": {"stars": 5}})
        extra = [
            {"id": "comment:o/quiet#1:5", "kind": "comment", "title": "c",
             "detail": "d", "repo": "o/quiet", "number": 1,
             "created_at": "2026-12-16T01:00:00Z", "url": "u1"},
            {"id": "review:o/r#3", "kind": "review_requested", "title": "r",
             "detail": "d", "repo": "o/r", "number": 3,
             "created_at": "2026-12-16T02:00:00Z", "url": "u3"},
            {"id": "open:o/quiet#2", "kind": "open_pr", "title": "o",
             "detail": "d", "repo": "o/quiet", "number": 2,
             "created_at": "2026-12-16T03:00:00Z", "url": "u2"},
            {"id": "open:o/r#2", "kind": "open_pr", "title": "o",
             "detail": "d", "repo": "o/r", "number": 2,
             "created_at": "2026-12-16T04:00:00Z", "url": "u4"},
        ]
        doc = refresh.build_doc(merged, refresh.Result([], 0, 0), attention=extra)
        ids = [item["id"] for item in doc["attention"]]
        assert ids == ["review:o/r#3", "open:o/r#2"], ids
        assert doc["totals"]["attention"] == 2
        assert doc["notification_settings"] == {"badge_open_prs": False}
        ext = [item["id"] for item in refresh.notification_items(doc)]
        assert ext == ["review:o/r#3", "open:o/r#2"], ext
        refresh.NOTIFICATIONS["mute_types"].add("review_requested")
        ext = [item["id"] for item in refresh.notification_items(doc)]
        assert ext == ["open:o/r#2"], ext
        refresh.NOTIFICATIONS["badge_open_prs"] = True
        doc = refresh.build_doc(merged, refresh.Result([], 0, 0), attention=extra)
        assert doc["notification_settings"] == {"badge_open_prs": True}
    finally:
        refresh.AUTHOR = saved_author
        refresh.NOTIFICATIONS.clear()
        refresh.NOTIFICATIONS.update(saved)
    print("notification mutes: repos and types filtered; badge setting reaches data")


def test_webhook_formats():
    assert refresh.webhook_format_for("https://hooks.slack.com/services/T/B/X") == "slack"
    assert refresh.webhook_format_for("https://discord.com/api/webhooks/1/x") == "discord"
    assert refresh.webhook_format_for("https://example.com/hook") == "json"
    assert refresh.webhook_format_for("https://hooks.slack.com/x", "json") == "json"
    doc = {"author": "alice", "generated_at": "g"}
    clip = refresh.webhook_payload("discord", "x" * 3000, [], doc)
    assert len(clip["content"]) <= 1900 and clip["content"].endswith("...")
    payload = refresh.webhook_payload("json", "text", [{"id": "x"}], doc)
    assert payload["count"] == 1 and payload["text"] == "text"
    assert payload["items"] == [{"id": "x"}] and payload["author"] == "alice"
    print("webhook formats: Slack, Discord, generic JSON, and length limits")


def test_send_notifications_webhook():
    saved_notifications = dict(refresh.NOTIFICATIONS,
                               open_prs=set(refresh.NOTIFICATIONS["open_prs"]))
    saved_here, saved_post = refresh.HERE, refresh.post_webhook
    saved_url = os.environ.pop("NOTIFY_WEBHOOK_URL", None)
    calls = []
    with tempfile.TemporaryDirectory() as tmp:
        refresh.HERE = Path(tmp)
        refresh.post_webhook = lambda url, payload: calls.append((url, payload))
        try:
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update({"mode": "webhook", "webhook_format": "auto",
                                          "open_prs": {("o/r", 7)}})
            doc = notification_doc()
            status = refresh.send_notifications(doc)
            assert "saved baseline" in status and calls == [], (status, calls)
            state = json.loads((Path(tmp) / "notify_state.json").read_text())
            assert state["initialized"] is True
            assert set(state["sent"]) == {"comment:o/r#1:11", "review:o/r#9"}

            warnings = []
            status = refresh.send_notifications(doc, warn=warnings.append)
            assert status.startswith("failed") and calls == []
            assert any("NOTIFY_WEBHOOK_URL" in warning for warning in warnings)
            assert json.loads((Path(tmp) / "notify_state.json").read_text()) == state

            os.environ["NOTIFY_WEBHOOK_URL"] = "https://hooks.slack.com/services/T/B/X"
            status = refresh.send_notifications(doc)
            assert "sent 1 item(s) to the slack webhook" in status
            assert len(calls) == 1
            url, payload = calls[0]
            assert url.endswith("/X") and "text" in payload
            assert "o/r#7" in payload["text"] and "o/r#8" not in payload["text"]
            assert "Please check this" not in payload["text"]
            state = json.loads((Path(tmp) / "notify_state.json").read_text())
            assert "open:o/r#7" in state["sent"]

            status = refresh.send_notifications(doc)
            assert status == "no new items" and len(calls) == 1

            doc["attention"].insert(0, {
                "id": "comment:o/r#1:12", "kind": "comment",
                "title": "Comment needs a review",
                "detail": '@bob commented on o/r#1: "One more thing."',
                "repo": "o/r", "number": 1, "created_at": "2026-12-16T05:00:00Z",
                "url": "https://github.com/o/r/pull/1#issuecomment-12"})
            status = refresh.send_notifications(doc)
            assert "sent 1 item(s)" in status and len(calls) == 2
            assert "One more thing" in calls[1][1]["text"]
            assert "o/r#7" not in calls[1][1]["text"]
        finally:
            refresh.HERE, refresh.post_webhook = saved_here, saved_post
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update(saved_notifications)
            if saved_url is None:
                os.environ.pop("NOTIFY_WEBHOOK_URL", None)
            else:
                os.environ["NOTIFY_WEBHOOK_URL"] = saved_url
    print("notifications webhook: baseline, missing URL retry, new items, chosen open PR")


def test_send_notifications_digest():
    saved_notifications = dict(refresh.NOTIFICATIONS,
                               open_prs=set(refresh.NOTIFICATIONS["open_prs"]))
    saved_here, saved_email = refresh.HERE, refresh.send_email_digest
    emails = []
    with tempfile.TemporaryDirectory() as tmp:
        refresh.HERE = Path(tmp)
        refresh.send_email_digest = lambda subject, body: emails.append((subject, body))
        try:
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update({"mode": "digest", "webhook_format": "auto",
                                          "open_prs": set()})
            doc = notification_doc()
            day1 = datetime(2026, 12, 16, 3, 17, tzinfo=timezone.utc)
            status = refresh.send_notifications(doc, now=day1)
            assert "saved baseline" in status and emails == []
            doc["attention"].insert(0, {
                "id": "comment:o/r#1:12", "kind": "comment",
                "title": "Comment needs a review",
                "detail": '@bob commented on o/r#1: "One more thing."',
                "repo": "o/r", "number": 1, "created_at": "2026-12-16T05:00:00Z",
                "url": "https://github.com/o/r/pull/1#issuecomment-12"})
            status = refresh.send_notifications(doc, now=day1)
            assert "skipped; digest already sent today" in status and emails == []

            day2 = datetime(2026, 12, 17, 3, 17, tzinfo=timezone.utc)
            status = refresh.send_notifications(doc, now=day2)
            assert "sent 1 item(s) by email digest" in status, status
            assert len(emails) == 1
            subject, body = emails[0]
            assert "daily digest" in subject and "1 new item(s)" in subject
            assert "One more thing" in body and "o/r#7" not in body
            assert "Chosen open pull requests" not in body
            state = json.loads((Path(tmp) / "notify_state.json").read_text())
            assert state["last_digest"] == "2026-12-17"

            doc["attention"].insert(0, {
                "id": "review:o/r#10", "kind": "review_requested",
                "title": "Review requested",
                "detail": "o/r#10 asks for your review.",
                "repo": "o/r", "number": 10, "created_at": "2026-12-17T04:00:00Z",
                "url": "https://github.com/o/r/pull/10"})
            status = refresh.send_notifications(doc, now=day2)
            assert "skipped; digest already sent today" in status and len(emails) == 1
            day3 = datetime(2026, 12, 18, 3, 17, tzinfo=timezone.utc)
            status = refresh.send_notifications(doc, now=day3)
            assert "sent 1 item(s) by email digest" in status and len(emails) == 2
            assert "o/r#10" in emails[1][1] and "One more thing" not in emails[1][1]
        finally:
            refresh.HERE, refresh.send_email_digest = saved_here, saved_email
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update(saved_notifications)
    print("notifications digest: baseline, once per UTC day, only new items")


def test_email_digest_smtp():
    keys = ("NOTIFY_SMTP_HOST", "NOTIFY_SMTP_PORT", "NOTIFY_SMTP_USER",
            "NOTIFY_SMTP_PASSWORD", "NOTIFY_EMAIL_FROM", "NOTIFY_EMAIL_TO")
    saved_env = {key: os.environ.get(key) for key in keys}
    saved_smtp, saved_ssl = refresh.smtplib.SMTP, refresh.smtplib.SMTP_SSL
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            self.host, self.port, self.tls, self.login_args = host, port, False, None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            pass

        def has_extn(self, name):
            return name == "starttls"

        def starttls(self):
            self.tls = True

        def login(self, user, password):
            self.login_args = (user, password)

        def send_message(self, message):
            sent.append((self, message))

    try:
        refresh.smtplib.SMTP = FakeSMTP
        os.environ.update({"NOTIFY_SMTP_HOST": "smtp.example.com", "NOTIFY_SMTP_PORT": "587",
                           "NOTIFY_SMTP_USER": "alice@example.com",
                           "NOTIFY_SMTP_PASSWORD": "secret",
                           "NOTIFY_EMAIL_TO": "alice@example.com"})
        os.environ.pop("NOTIFY_EMAIL_FROM", None)
        refresh.send_email_digest("Digest subject", "Digest body")
        assert len(sent) == 1
        server, message = sent[0]
        assert server.host == "smtp.example.com" and server.port == 587
        assert server.tls and server.login_args == ("alice@example.com", "secret")
        assert message["Subject"] == "Digest subject"
        assert message["From"] == "alice@example.com" and message["To"] == "alice@example.com"
        assert "Digest body" in message.get_content()
        os.environ["NOTIFY_EMAIL_TO"] = "alice@example.com, bob@example.com"
        refresh.send_email_digest("Digest subject", "Digest body")
        assert len(sent) == 2 and sent[1][1]["To"] == "alice@example.com, bob@example.com"
        os.environ.pop("NOTIFY_SMTP_HOST", None)
        try:
            refresh.send_email_digest("x", "y")
        except RuntimeError as error:
            assert "NOTIFY_SMTP_HOST" in str(error)
        else:
            raise AssertionError("accepted missing SMTP settings")
    finally:
        refresh.smtplib.SMTP, refresh.smtplib.SMTP_SSL = saved_smtp, saved_ssl
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    print("email digest: STARTTLS, login, headers, and clear missing-setting error")


def test_alert_events():
    saved_alerts, saved_notifs, saved_sync, saved_here = copy_alerts(), copy_notifications(), dict(refresh.SYNC), refresh.HERE
    saved_env = {key: os.environ.pop(key, None) for key in
                 ("ALERT_WEBHOOK_URL", "ALERT_SMTP_HOST", "ALERT_EMAIL_TO")}
    with tempfile.TemporaryDirectory() as tmp:
        refresh.HERE = Path(tmp)
        try:
            refresh.ALERTS.clear()
            refresh.ALERTS.update({"enabled": True, "webhook_url": "https://example.com/hook",
                                   "smtp": {"host": "", "port": 587, "user": "", "password": "", "from": "", "to": []}})
            refresh.SYNC.clear()
            refresh.SYNC.update({"repo": "", "branch": "notification-state", "path": "notification-state.json",
                                 "store": "branch", "file": "notification-state.json"})
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update({"mode": "webhook", "webhook_format": "auto", "open_prs": set(),
                                          "mute_repos": set(), "mute_types": set(), "badge_open_prs": False})
            doc = notification_doc()
            doc["generated_at"] = "2026-12-16T03:17:00+00:00"
            doc["totals"] = {"search_complete": True}
            doc["merges"] = [
                {"repo": "o/r", "number": 2, "reverted": True,
                 "reverted_by": {"sha": "abcdef123456", "url": "https://github.com/o/r/commit/abcdef1"}},
                {"repo": "o/r", "number": 5, "reverted": True, "reverted_by": None},
            ]
            notes = ["o/r#12: HTTP Error 404: Not Found (kept the last values)",
                     "o/r: rate limit reached"]
            previous = {"merges": [{"repo": "o/r", "number": 2}, {"repo": "o/gone", "number": 3}]}
            now = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)
            events = refresh.alert_events(doc, notes=notes, previous=previous, now=now)
            ids = [event["id"] for event in events]
            assert "reverted:o/r#2" in ids and "gap:revert_unlinked:o/r#5" in ids, ids
            assert "gap:pr_gone:o/r#12" in ids and "gap:repo_failed:o/r" in ids, ids
            assert "gap:pr_gone:o/gone#3" in ids, ids
            assert "gap:stale" not in ids
            texts = {event["id"]: event["text"] for event in events}
            assert texts["reverted:o/r#2"].startswith("Reverted:")
            assert "disappeared from the API" in texts["gap:pr_gone:o/r#12"]
            assert "could not fetch o/r" in texts["gap:repo_failed:o/r"]
            assert "no linked revert commit" in texts["gap:revert_unlinked:o/r#5"]
            later = datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc)
            stale_ids = [event["id"] for event in refresh.alert_events(doc, notes=[], previous=None, now=later)]
            assert "gap:stale" in stale_ids, stale_ids
            refresh.NOTIFICATIONS["mute_types"] = {"reverted"}
            muted = [event["id"] for event in refresh.alert_events(doc, notes=[], previous=None, now=now)]
            assert "reverted:o/r#2" not in muted
            refresh.NOTIFICATIONS["mute_types"] = set()
            refresh.SYNC["store"] = "file"
            (Path(tmp) / "notification-state.json").write_text(json.dumps({
                "version": 1, "items": {
                    "reverted:o/r#2": {"dismissed_at": "2026-12-16T04:00:00Z", "updated_at": "2026-12-16T04:00:00Z"},
                    "gap:repo_failed:o/r": {"snoozed_until": "2026-12-17T00:00:00Z", "updated_at": "2026-12-16T04:00:00Z"},
                }}))
            hidden = [event["id"] for event in refresh.alert_events(doc, notes=notes, previous=None, now=now)]
            assert "reverted:o/r#2" not in hidden and "gap:repo_failed:o/r" not in hidden, hidden
            assert "gap:revert_unlinked:o/r#5" in hidden
        finally:
            refresh.HERE = saved_here
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update(saved_notifs)
            refresh.SYNC.clear()
            refresh.SYNC.update(saved_sync)
            refresh.ALERTS.clear()
            refresh.ALERTS.update(saved_alerts)
            for key, value in saved_env.items():
                if value is not None:
                    os.environ[key] = value
    print("alert events: revert, PR gone, failed repo, unlinked revert, stale, hidden state")


def test_alert_dry_run_and_webhook_server():
    saved_alerts, saved_notifs, saved_here = copy_alerts(), copy_notifications(), refresh.HERE
    saved_env = {key: os.environ.pop(key, None) for key in
                 ("ALERT_WEBHOOK_URL", "ALERT_SMTP_HOST", "ALERT_EMAIL_TO")}
    received = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            size = int(self.headers.get("Content-Length", 0))
            received.append(json.loads(self.rfile.read(size)))
            self.send_response(204)
            self.end_headers()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            refresh.HERE = Path(tmp)
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update({"mode": "none", "webhook_format": "auto", "open_prs": set(),
                                          "mute_repos": set(), "mute_types": set(), "badge_open_prs": False})
            refresh.ALERTS.clear()
            refresh.ALERTS.update({"enabled": True, "webhook_url": f"http://127.0.0.1:{port}/hook",
                                   "smtp": {"host": "", "port": 587, "user": "", "password": "", "from": "", "to": []}})
            doc = {"author": "alice", "generated_at": "2026-12-16T03:17:00+00:00",
                   "totals": {"search_complete": True},
                   "merges": [{"repo": "o/r", "number": 5, "reverted": True, "reverted_by": None}],
                   "attention": []}
            now = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)
            lines = []
            status = refresh.send_alerts(doc, dry_run=True, out=lines.append, now=now)
            assert "dry run: 1 event" in status and received == [], (status, received, lines)
            assert not (Path(tmp) / "alert_state.json").exists()
            assert any("no linked revert commit" in line for line in lines), lines
            status = refresh.send_alerts(doc, now=now)
            assert "saved baseline (1 event" in status and received == [], (status, received)
            status = refresh.send_alerts(doc, now=now)
            assert status == "no new events" and received == []
            doc["merges"].append({"repo": "o/r", "number": 6, "reverted": True,
                                  "reverted_by": {"sha": "deadbeef", "url": "https://example.com/c"}})
            doc["attention"].append({"id": "reverted:o/r#6", "kind": "reverted", "title": "Merge was reverted",
                                     "detail": "o/r#6 was reverted by commit deadbeef. Check if it needs a fix.",
                                     "repo": "o/r", "number": 6, "created_at": "2026-12-16T05:00:00Z",
                                     "url": "https://github.com/o/r/pull/6"})
            status = refresh.send_alerts(doc, now=now)
            assert "sent 1 alert" in status and len(received) == 1, (status, received)
            assert received[0]["kind"] == "reverted" and "o/r#6" in received[0]["text"]
            assert "deadbeef" in received[0]["text"]
            state = json.loads((Path(tmp) / "alert_state.json").read_text())
            assert "gap:revert_unlinked:o/r#5" in state["sent"] and "reverted:o/r#6" in state["sent"]
            refresh.ALERTS["enabled"] = False
            lines = []
            assert refresh.send_alerts(doc, dry_run=True, out=lines.append) == "dry run: disabled"
            assert "disabled" in lines[0]
    finally:
        server.shutdown()
        server.server_close()
        refresh.HERE = saved_here
        refresh.ALERTS.clear()
        refresh.ALERTS.update(saved_alerts)
        refresh.NOTIFICATIONS.clear()
        refresh.NOTIFICATIONS.update(saved_notifs)
        for key, value in saved_env.items():
            if value is not None:
                os.environ[key] = value
    print("alerts dry run and webhook: prints events, no send on dry run, one message per new event")


def test_alert_email_smtp_server():
    saved_alerts, saved_notifs, saved_here = copy_alerts(), copy_notifications(), refresh.HERE
    saved_env = {key: os.environ.pop(key, None) for key in
                 ("ALERT_WEBHOOK_URL", "ALERT_SMTP_HOST", "ALERT_EMAIL_TO")}
    server = FakeSMTPServer()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            refresh.HERE = Path(tmp)
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update({"mode": "none", "webhook_format": "auto", "open_prs": set(),
                                          "mute_repos": set(), "mute_types": set(), "badge_open_prs": False})
            refresh.ALERTS.clear()
            refresh.ALERTS.update({"enabled": True, "webhook_url": "",
                                   "smtp": {"host": "127.0.0.1", "port": server.port, "user": "",
                                            "password": "", "from": "alerts@example.com",
                                            "to": ["alice@example.com", "bob@example.com"]}})
            doc = {"author": "alice", "generated_at": "2026-12-16T03:17:00+00:00",
                   "totals": {"search_complete": True},
                   "merges": [{"repo": "o/r", "number": 5, "reverted": True, "reverted_by": None}],
                   "attention": []}
            now = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)
            status = refresh.send_alerts(doc, now=now)
            assert "saved baseline" in status and server.messages == [], (status, server.messages)
            doc["attention"].append({"id": "reverted:o/r#7", "kind": "reverted", "title": "Merge was reverted",
                                     "detail": "o/r#7 was reverted by commit 1234abcd. Check if it needs a fix.",
                                     "repo": "o/r", "number": 7, "created_at": "2026-12-16T05:00:00Z",
                                     "url": "https://github.com/o/r/pull/7"})
            status = refresh.send_alerts(doc, now=now)
            assert "sent 1 alert" in status and len(server.messages) == 1, (status, server.messages)
            message = server.messages[0]
            assert "Subject: Merge tracker alert: Reverted" in message
            assert "To: alice@example.com, bob@example.com" in message
            assert "From: alerts@example.com" in message
            assert "o/r#7 was reverted" in message
    finally:
        server.close()
        refresh.HERE = saved_here
        refresh.ALERTS.clear()
        refresh.ALERTS.update(saved_alerts)
        refresh.NOTIFICATIONS.clear()
        refresh.NOTIFICATIONS.update(saved_notifs)
        for key, value in saved_env.items():
            if value is not None:
                os.environ[key] = value
    print("alert email: SMTP block in config sends one short message per new event")


def test_dashboard_file_store():
    saved_sync, saved_alerts, saved_notifs, saved_here = dict(refresh.SYNC), copy_alerts(), copy_notifications(), refresh.HERE
    with tempfile.TemporaryDirectory() as tmp:
        refresh.HERE = Path(tmp)
        try:
            refresh.SYNC.clear()
            refresh.SYNC.update({"repo": "", "branch": "notification-state", "path": "notification-state.json",
                                 "store": "file", "file": "notification-state.json"})
            refresh.ensure_dashboard_state()
            path = Path(tmp) / "notification-state.json"
            assert path.exists()
            assert json.loads(path.read_text()) == {"version": 1, "items": {}}
            state = {"version": 1, "items": {
                "a": {"read_at": "2026-12-16T01:00:00Z", "updated_at": "2026-12-16T01:00:00Z"},
                "b": {"snoozed_until": "2026-12-16T09:00:00Z", "updated_at": "2026-12-16T01:00:00Z"},
                "c": {"snoozed_until": "2026-12-15T09:00:00Z", "updated_at": "2026-12-15T01:00:00Z"},
                "bad": {"junk": "x"},
            }}
            assert refresh.save_dashboard_state(state) is True
            loaded = refresh.load_dashboard_state()
            assert set(loaded["items"]) == {"a", "b", "c"}, loaded
            assert loaded["version"] == 1
            now = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)
            assert refresh.dashboard_hidden(now) == {"a", "b"}
            path.write_text("{not json")
            assert refresh.load_dashboard_state() == {"version": 1, "items": {}}
            refresh.SYNC["store"] = "branch"
            assert refresh.load_dashboard_state() == {"version": 1, "items": {}}
            assert refresh.save_dashboard_state({"version": 1, "items": {}}) is False
            refresh.SYNC["store"] = "file"
            many = {"version": 1, "items": {f"i{i}": {"read_at": "2026-12-16T00:00:00Z",
                    "updated_at": f"2026-12-16T00:{i // 60:02d}:{i % 60:02d}Z"} for i in range(1001)}}
            refresh.save_dashboard_state(many)
            pruned = json.loads(path.read_text())
            assert len(pruned["items"]) == 1000 and "i0" not in pruned["items"]
            path.write_text(json.dumps({"version": 1, "items": {
                "comment:o/r#1:11": {"read_at": "2026-12-16T01:00:00Z", "updated_at": "2026-12-16T01:00:00Z"}}}))
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update({"mode": "webhook", "webhook_format": "auto",
                                          "open_prs": set(), "mute_repos": set(), "mute_types": set(),
                                          "badge_open_prs": False})
            ids = [item["id"] for item in refresh.notification_items(notification_doc())]
            assert "comment:o/r#1:11" not in ids and "review:o/r#9" in ids, ids
        finally:
            refresh.HERE = saved_here
            refresh.SYNC.clear()
            refresh.SYNC.update(saved_sync)
            refresh.ALERTS.clear()
            refresh.ALERTS.update(saved_alerts)
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update(saved_notifs)
    print("notification-state file store: same shape, prune, hidden items, no token")


def test_main_dry_run_prints_alerts():
    import contextlib
    import io
    saved_here, saved_argv, saved_author = refresh.HERE, sys.argv, refresh.AUTHOR
    saved_alerts, saved_notifs = copy_alerts(), copy_notifications()
    names = ("collect_merged", "collect_closed", "collect_closed_details", "collect_reverts",
             "collect_open", "write_files", "write_md", "write_badges", "send_notifications")
    saved_funs = {name: getattr(refresh, name) for name in names}
    saved_env = {key: os.environ.pop(key, None) for key in
                 ("ALERT_WEBHOOK_URL", "ALERT_SMTP_HOST", "ALERT_EMAIL_TO")}
    calls = []
    with tempfile.TemporaryDirectory() as tmp:
        refresh.HERE = Path(tmp)
        (Path(tmp) / "config.json").write_text(json.dumps({
            "author": "alice",
            "alerts": {"enabled": True, "webhook_url": "http://127.0.0.1:9/hook"},
        }))
        row = {"repo": "o/r", "number": 5, "title": "fix", "url": "https://github.com/o/r/pull/5",
               "merged_at": "2026-12-01T00:00:00Z", "additions": 10, "deletions": 2, "files": 1,
               "score": 20.0, "tier": "solid", "reverted": False}
        try:
            refresh.collect_merged = lambda *a, **k: refresh.Merged(
                rows=[dict(row)], total=1, pages=1, repos={"o/r": {"stars": 1}},
                notes=["o/r#9: HTTP Error 404: Not Found (kept the last values)"])
            refresh.collect_closed = lambda *a, **k: refresh.Result([], 0, 0)
            refresh.collect_closed_details = lambda *a, **k: (True, None)
            refresh.collect_reverts = lambda *a, **k: ({}, True)
            refresh.collect_open = lambda *a, **k: ([], [], [], True)
            refresh.write_files = lambda doc: None
            refresh.write_md = lambda doc: None
            refresh.write_badges = lambda doc: None
            refresh.send_notifications = lambda *a, **k: calls.append("notifications") or "disabled"
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update({"mode": "none", "webhook_format": "auto", "open_prs": set(),
                                          "mute_repos": set(), "mute_types": set(), "badge_open_prs": False})
            sys.argv = ["refresh.py", "--dry-run"]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = refresh.main()
            text = out.getvalue()
            assert code == 0, text
            assert "Alerts dry run [webhook]: Data gap: o/r#9 disappeared from the API" in text, text
            assert "Alerts: dry run: 1 event(s) would go out" in text, text
            assert calls == []
            assert not (Path(tmp) / "alert_state.json").exists()
        finally:
            refresh.HERE, sys.argv, refresh.AUTHOR = saved_here, saved_argv, saved_author
            refresh.ALERTS.clear()
            refresh.ALERTS.update(saved_alerts)
            refresh.NOTIFICATIONS.clear()
            refresh.NOTIFICATIONS.update(saved_notifs)
            for name, function in saved_funs.items():
                setattr(refresh, name, function)
            for key, value in saved_env.items():
                if value is not None:
                    os.environ[key] = value
    print("main --dry-run: prints the alert message and sends nothing")


def test_site_theme_and_notifications():
    html = (refresh.HERE / "site" / "public" / "index.html").read_text(encoding="utf-8")
    assert "prefers-color-scheme: dark" in html
    assert ':root[data-theme="dark"]' in html
    assert "merge-tracker-theme" in html and 'id="theme"' in html
    assert 'id="bell"' in html and 'id="notif-panel"' in html
    assert "let BADGE_OPEN_PRS = false;" in html
    assert "function inBadge(a)" in html and "!isHidden(a) && !isRead(a.id) && inBadge(a)" in html
    assert "d.notification_settings && d.notification_settings.badge_open_prs" in html
    assert "merge-tracker-read" in html and "merge-tracker-state" in html
    assert "Mark all read" in html and "Mark read" in html
    assert "/!READ.has(a.id) && inBadge(a)/" not in html
    assert 'id="notif-tabs"' in html and 'class="notif-tabs"' in html
    assert 'let notifFilter = "action";' in html
    assert "Needs action" in html and "Open PRs" in html and "Hidden" in html
    assert "Open pull requests · lower priority" in html
    assert "Low priority" in html and ".notif-item.low" in html
    assert 'e.stopPropagation();\n  notifFilter = b.dataset.filter;' in html
    assert "Snooze…" in html and 'data-dismiss="' in html and 'data-wake="' in html
    assert "Snoozed or dismissed" in html and "Wake now" in html and "Restore" in html
    assert "merge-tracker-sync-token" in html and "stateFingerprint" in html
    assert 'id="sync-toggle"' in html and 'id="sync-token"' in html and 'id="sync-status"' in html
    assert 'id="sync-file"' in html and 'id="sync-download"' in html and 'id="sync-upload"' in html
    assert "function syncFileMode()" in html and "Save state file" in html and "Load state file" in html
    assert "api.github.com/repos/" in html and "Another update arrived. Retrying." in html
    assert "Date.parse(r.snoozed_until) > Date.now()" in html
    assert 'addEventListener("click", e => {\n  e.stopPropagation();\n  const readBtn' in html
    assert 'addEventListener("change", e => {\n  e.stopPropagation();\n  const sel' in html
    assert 'id="closed-note"' in html and 'id="closed-chips"' in html
    assert "Could retry" in html and 'class="closed-item"' in html and "Next step:" in html
    assert "closed_reasons_complete" in html and ".reason-tag.try" in html and ".closed-list" in html
    assert "badge.svg" in html and "card.svg" in html
    assert "Show it on your GitHub" in html
    assert "Waiting on you" in html and 'id="waiting"' in html
    assert "Nothing is waiting on you." in html
    assert "waitingHtml(d)" in html and "d.waiting" in html
    assert "Waiting on " in html and "wait-row" in html and "wait-ico" in html
    print("site: light and dark mode, waiting queue, notifications, and GitHub share card")


def test_site_queue_controls():
    html = (refresh.HERE / "site" / "public" / "index.html").read_text(encoding="utf-8")
    assert 'id="wait-repo"' in html and 'id="wait-kinds"' in html and 'id="wait-q"' in html
    assert "All repos" in html and 'data-wait-kind="' in html
    assert "Waiting on you" in html and "Failing checks" in html and "Stale" in html
    assert "function waitRow(w, ref)" in html and "function waitFiltered(items)" in html
    assert "function paintWaiting()" in html and "function wireWaiting()" in html
    assert 'id="wait-list"' in html and 'data-copy-pr="' in html
    assert "function copyText(text, done)" in html and "Copied ✓" in html
    assert "Search PR number, title, or repo" in html
    assert "No pull request matches these filters." in html
    assert "function clearWaitFilters()" in html and 'data-clear-wait' in html
    assert "Clear filters" in html and ".wait-clear" in html
    assert "paintWaiting();\n}" in html
    assert "esc(detail)" in html and "Could not read data.json" in html and "Try again" in html
    assert 'id="reload"' in html and 'id="copy-summary"' in html and "function loadData(" in html
    assert "merge-tracker-view" in html and "function saveView()" in html and "function loadView()" in html
    assert "function summaryText()" in html and "Dashboard data reloaded." in html
    assert "This data is more than a day old." in html
    assert "function waitHash()" in html and "function readWaitHash()" in html
    assert 'id="wait-share"' in html and "Copy a link to these filters" in html
    assert 'addEventListener("hashchange"' in html
    assert "const chipLabel = r =>" in html and "shortCounts[short] > 1" in html
    assert "wireWaiting();" in html
    print("site: queue repo filter, waiting filter, search, and copy link")


def test_site_redesign():
    html = (refresh.HERE / "site" / "public" / "index.html").read_text(encoding="utf-8")
    assert 'class="masthead"' in html and 'id="head-stats"' in html
    assert 'id="head-stats" aria-label="Summary counts"' in html
    assert 'const name = "hstat"' in html and 'a.hstat:hover' in html
    assert 'stat((d.waiting || []).length, "waiting on you", "hot", "#waiting")' in html
    assert "--bad-soft" in html and "--warn-soft" in html and "--ok-soft" in html
    assert "WAIT_KIND_LABEL" in html and 'class="wait-ico k-' in html
    assert ".wait-ico.k-check{" in html and ".wait-kind.k-stale{" in html
    assert "@media (min-width:1040px)" in html and "prefers-reduced-motion" in html
    assert ".tablewrap{overflow-x:auto;border:1px solid var(--line);border-radius:12px}" in html
    shots = refresh.HERE / "screenshots"
    for name in ("redesign-desktop-light.png", "redesign-desktop-dark.png",
                 "redesign-phone-light.png", "redesign-phone-dark.png"):
        path = shots / name
        assert path.exists() and path.stat().st_size > 10000, name
    print("site: redesign header counts, kind labels, themes, and screenshots")


ORIGINAL_FUNCTIONS = {name: getattr(refresh, name) for name in
                      ("api", "collect_merged", "collect_closed", "collect_closed_details")}


def test_fresh_fetch_by_default():
    for name, function in ORIGINAL_FUNCTIONS.items():
        assert inspect.signature(function).parameters["refresh"].default is True, name
    print("fresh fetch: api and collect calls fetch fresh from GitHub by default")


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
    test_unchanged_details_are_not_fetched_again()
    test_unchanged_closed_reasons_are_not_fetched_again()
    test_fresh_fetch_by_default()
    test_build_doc()
    test_write_md()
    test_stale_clone_is_incomplete()
    test_fetch_updates_stale_bare_clone()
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
    test_waiting_comments()
    test_waiting_threads_and_reviews()
    test_waiting_checks_and_stale()
    test_collect_open()
    test_collect_open_failure()
    test_main_aborts_when_open_check_fails()
    test_build_doc_attention()
    test_write_badges()
    test_closed_reason_classification()
    test_collect_closed_details()
    test_closed_details_failure_and_previous()
    test_closed_reason_overrides()
    test_notification_filter()
    test_notification_mutes()
    test_webhook_formats()
    test_send_notifications_webhook()
    test_send_notifications_digest()
    test_email_digest_smtp()
    test_alert_events()
    test_alert_dry_run_and_webhook_server()
    test_alert_email_smtp_server()
    test_dashboard_file_store()
    test_main_dry_run_prints_alerts()
    test_build_doc_waiting()
    test_build_doc_closed_reasons()
    test_write_md_closed_reasons()
    test_site_theme_and_notifications()
    test_site_queue_controls()
    test_site_redesign()
    print("all tracker tests passed")
