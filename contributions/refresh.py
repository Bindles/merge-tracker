#!/usr/bin/env python3
"""Track every pull request by an author: the ones that merged, and the ones
that closed without a merge. Score each merge, and mark the ones later reverted.

Outputs, all written from one run:
  merges.json            the database: merges, closed pull requests, attention, totals
  MERGES.md              the map, grouped by repo
  site/public/data.json  the file the published site reads
  site/public/badge.svg  compact badge for a GitHub README
  site/public/card.svg   wide summary card for a GitHub README or profile
  repos/                 bare, blob-less clones, used to check for reverts

A merge is marked reverted when a later commit on the default branch reverts
it. A reverted merge scores 0, so the total only counts work that is still
there.

Usage
  python3 refresh.py              # cached, fetches only new things
  python3 refresh.py --refresh    # ignore the cache
  python3 refresh.py --jobs 16    # parallel requests (default 8)
  python3 refresh.py --user you   # track another GitHub login
  python3 refresh.py --config path/to/config.json
  GITHUB_TOKEN=... python3 refresh.py

Set the author in config.json, pass --user, or pass --config to read another
file. A config file holds the author, the score weights, and the
per-pull-request kind overrides.

Without a token GitHub allows 60 requests an hour. Requests run in parallel,
so a cold run costs about one round trip per batch. A total failure stops the
run. A partial read keeps the last good rows, marks the lists incomplete, and
exits non-zero so the gap stays visible.
"""

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
REPOS = HERE / "repos"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

PAGE_SIZE = 100            # GitHub search page size, the largest it allows
MAX_SEARCH_RESULTS = 1000  # GitHub keeps only the first 1000 results of a search
JOBS = 8                   # parallel requests; raise it with --jobs

# Score weights. Change these and re-run to re-rank; nothing else needs a fetch.
WEIGHTS = {
    "impact": 0.40,   # lines added plus lines deleted
    "reach": 0.25,    # stars of the repo the merge landed in
    "scope": 0.10,    # files touched
    "talk": 0.10,     # issue comments plus review comments
    "kind": 0.15,     # code beats docs and chores
}
DEFAULT_WEIGHTS = dict(WEIGHTS)
# A value at or above the reference scores 1.0 on the log scale.
REF = {"impact": 600, "reach": 20000, "scope": 12, "talk": 15}
KIND_FACTOR = {"code": 1.0, "chore": 0.6, "docs": 0.5}

# Rows whose title hides what they change. The file list costs one request per
# pull request, so these stay in config.json. (repo, pr number) -> kind.
KIND_OVERRIDES = {}

# Notification order: comments first, then review requests, reverts, open PRs, data gaps.
ATTENTION_ORDER = {"comment": 0, "review_requested": 1, "reverted": 2, "open_pr": 3,
                   "incomplete": 4}

AUTHOR = ""


class ConfigError(ValueError):
    """A config.json the tracker cannot use."""


def load_config(path, required=False):
    """Read config.json. A missing default is fine; a broken or explicit missing file is not."""
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        if required:
            raise ConfigError(f"Could not read {path}: file not found.")
        return {}
    except (OSError, json.JSONDecodeError) as error:
        raise ConfigError(f"Could not read {path}: {error}") from error
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must hold a JSON object.")
    return raw


def apply_config(raw):
    """Set normalized weights and kind overrides; return the config author."""
    author = raw.get("author", "")
    if not isinstance(author, str):
        raise ConfigError("author must be a string.")

    given = raw.get("weights", {})
    if not isinstance(given, dict):
        raise ConfigError("weights must be an object.")
    weights = dict(DEFAULT_WEIGHTS)
    for key, value in given.items():
        if key not in weights:
            raise ConfigError(f"Unknown weight {key!r}; use {', '.join(weights)}.")
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0):
            raise ConfigError(f"weight {key!r} must be a number of 0 or more.")
        weights[key] = float(value)
    total = sum(weights.values())
    if total <= 0:
        raise ConfigError("At least one weight must be above 0.")
    WEIGHTS.clear()
    WEIGHTS.update({key: value / total for key, value in weights.items()})

    overrides = raw.get("overrides", {})
    if not isinstance(overrides, dict):
        raise ConfigError("overrides must be an object.")
    KIND_OVERRIDES.clear()
    for key, kind in overrides.items():
        if kind not in KIND_FACTOR:
            raise ConfigError(f"override {key!r} must be one of {', '.join(KIND_FACTOR)}.")
        repo, _, number = key.rpartition("#")
        if not repo or not number.isdigit():
            raise ConfigError(f"override {key!r} must look like owner/repo#123.")
        KIND_OVERRIDES[(repo, int(number))] = kind
    return author.strip()

LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
REVERT_PR = re.compile(r"Reverts\s+([\w.-]+/[\w.-]+)#(\d+)", re.I)
REVERT_SHA = re.compile(r"reverts commit ([0-9a-f]{7,40})", re.I)
QUOTED = re.compile(r'(Reapply|Revert)\s+"(.+?)"', re.I | re.S)

_remaining = [None]


@dataclass
class Result:
    """One search, every page of it."""
    rows: list
    total: int | None
    pages: int


@dataclass
class Merged(Result):
    """Merged pull requests, plus the repo facts and the fetch notes."""
    repos: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)


def api(url, refresh=False):
    """GET one URL as JSON, cached on disk."""
    key = hashlib.sha1(url.encode()).hexdigest() + ".json"
    path = CACHE / key
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    if _remaining[0] == 0:
        raise RuntimeError("rate limit reached")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "merge-tracker"}
    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            left = r.headers.get("X-RateLimit-Remaining")
            _remaining[0] = int(left) if left is not None else _remaining[0]
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429) and "rate limit" in e.read().decode(errors="ignore").lower():
            _remaining[0] = 0
            raise RuntimeError("rate limit reached") from e
        raise
    if not TOKEN and _remaining[0] is not None:
        time.sleep(0.1)
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)  # atomic, so a killed run cannot leave half a file
    return data


def search(query, refresh=False, warn=None):
    """Every result of one search, with later pages fetched in parallel.

    Page one gives the total. The remaining pages go out together, so a cold
    read of 1000 rows costs about two round trips instead of ten. Stops at the
    1000-result search cap. If a later page fails, it warns and keeps the pages
    that worked.
    """
    warn = warn or (lambda message: None)

    def page_url(page):
        return (f"https://api.github.com/search/issues?q={query}"
                f"&per_page={PAGE_SIZE}&sort=created&order=desc&page={page}")

    def read_page(page):
        try:
            return page, api(page_url(page), refresh), None
        except Exception as e:
            return page, None, e

    pages = 0
    first_page, first_batch, error = read_page(1)
    if error is not None:
        warn(f"stopped at page {first_page}: {error}; kept 0 rows")
        return Result([], None, pages)
    pages = 1

    total = first_batch.get("total_count")
    batches = [first_batch.get("items") or []]

    if total is None:
        # Older or unusual responses: walk forward until a short page.
        while len(batches[-1]) == PAGE_SIZE and pages * PAGE_SIZE < MAX_SEARCH_RESULTS:
            page, batch, error = read_page(pages + 1)
            pages += 1
            if error is not None:
                warn(f"stopped at page {page}: {error}; kept {sum(map(len, batches))} rows")
                break
            batches.append(batch.get("items") or [])
            if batch.get("total_count") is not None:
                total = batch["total_count"]
            if not batches[-1] or len(batches[-1]) < PAGE_SIZE:
                break
    else:
        wanted = min(max(1, math.ceil(total / PAGE_SIZE)),
                     MAX_SEARCH_RESULTS // PAGE_SIZE)
        if total > MAX_SEARCH_RESULTS:
            warn(f"GitHub returns only the first {MAX_SEARCH_RESULTS} search results; "
                 f"requesting {min(total, MAX_SEARCH_RESULTS)} of {total} rows")
        if wanted > 1:
            later = range(2, wanted + 1)
            # At most nine extra pages. One wave is faster than two, and the
            # total number of requests does not change.
            with ThreadPoolExecutor(max_workers=len(later)) as pool:
                results = list(pool.map(read_page, later))
            for page, batch, error in results:
                pages += 1
                if error is not None:
                    warn(f"page {page}: {error}; skipped")
                else:
                    batches.append(batch.get("items") or [])

    rows, seen = [], set()
    for batch in batches:
        for item in batch:
            key = (item["repository_url"], item["number"])
            if key not in seen:
                seen.add(key)
                rows.append(item)
    if total is not None and len(rows) < min(total, MAX_SEARCH_RESULTS):
        warn(f"read {len(rows)} of {min(total, MAX_SEARCH_RESULTS)} available rows")
    return Result(rows, total, pages)


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def kind_of(title):
    title = (title or "").lower()
    if (title.startswith(("docs", "doc:")) or " typo" in title
            or title.startswith("document") or "readme" in title
            or "docs" in title.split(":")[0]):
        return "docs"
    if title.startswith(("test", "tests", "ci", "build", "chore", "refactor")):
        return "chore"
    return "code"


def norm(value, ref):
    if value is None:
        return 0.0
    return min(1.0, math.log1p(max(value, 0)) / math.log1p(ref))


def score(row):
    parts = {
        "impact": norm((row.get("additions") or 0) + (row.get("deletions") or 0), REF["impact"]),
        "reach": norm(row.get("repo_stars") or 0, REF["reach"]),
        "scope": norm(row.get("files") or 0, REF["scope"]),
        "talk": norm((row.get("comments") or 0) + (row.get("review_comments") or 0), REF["talk"]),
        "kind": KIND_FACTOR.get(row["kind"], 0.6),
    }
    total = round(100 * sum(WEIGHTS[k] * parts[k] for k in WEIGHTS), 1)
    return total, {k: round(v, 2) for k, v in parts.items()}


def tier(score):
    for limit, name in ((55, "standout"), (45, "large"), (35, "medium"), (25, "small")):
        if score >= limit:
            return name
    return "tiny"


def base_row(item):
    """The fields both lists share."""
    repo = item["repository_url"].split("/repos/")[-1]
    return {
        "repo": repo,
        "number": item["number"],
        "title": item["title"],
        "url": item["html_url"],
        "created_at": item.get("created_at"),
        "comments": item.get("comments", 0),
    }


DETAIL_FIELDS = ("additions", "deletions", "files", "commits", "review_comments", "merge_commit")


def collect_merged(refresh=False, warn=None, jobs=None, previous=None):
    """Every merged PR by AUTHOR, newest first, with details and scores.

    previous maps (repo, number) to the last good row. It fills the details of
    a pull request whose fetch fails, so a network hiccup cannot lower a score.
    """
    jobs = max(1, jobs or JOBS)
    previous = previous or {}
    found = search(f"author:{AUTHOR}+is:pr+is:merged", refresh, warn)
    notes = []

    def detail(item):
        row = base_row(item)
        repo, number = row["repo"], row["number"]
        row.update({"kind": KIND_OVERRIDES.get((repo, number), kind_of(item["title"])),
                    "merged_at": item.get("pull_request", {}).get("merged_at"),
                    "additions": None, "deletions": None, "files": None,
                    "commits": None, "review_comments": None, "merge_commit": None})
        try:
            pr = api(f"https://api.github.com/repos/{repo}/pulls/{number}", refresh)
        except Exception as e:  # keep the row, report the gap
            old = previous.get((repo, number))
            if not old:
                return row, f"{repo}#{number}: {e}"
            row.update({key: old.get(key) for key in DETAIL_FIELDS})
            return row, f"{repo}#{number}: {e} (kept the last values)"
        row.update({
            "additions": pr.get("additions"),
            "deletions": pr.get("deletions"),
            "files": pr.get("changed_files"),
            "commits": pr.get("commits"),
            "review_comments": pr.get("comments"),
            "merge_commit": pr.get("merge_commit_sha"),
            "merged_at": pr.get("merged_at") or row["merged_at"],
        })
        return row, None

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(detail, found.rows))
    rows = [row for row, _ in results]
    notes += [note for _, note in results if note]

    def repo_info(repo):
        try:
            info = api(f"https://api.github.com/repos/{repo}", refresh)
            return repo, {"stars": info.get("stargazers_count"), "language": info.get("language"),
                          "forks": info.get("forks_count")}, None
        except Exception as e:
            return repo, {"stars": None, "language": None, "forks": None}, f"{repo}: {e}"

    repos = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for repo, info, note in pool.map(repo_info, sorted({row["repo"] for row in rows})):
            repos[repo] = info
            if note:
                notes.append(note)

    for row in rows:
        row["repo_stars"] = repos[row["repo"]]["stars"]
        merged, created = parse_time(row["merged_at"]), parse_time(row["created_at"])
        row["hours_to_merge"] = (round((merged - created).total_seconds() / 3600, 1)
                                 if merged and created else None)
        row["score"], row["parts"] = score(row)
        row["tier"] = tier(row["score"])

    rows.sort(key=lambda r: (r["merged_at"] or "", r["score"]), reverse=True)
    return Merged(rows=rows, total=found.total, pages=found.pages, repos=repos, notes=notes)


def collect_closed(refresh=False, warn=None):
    """Every closed, unmerged PR by AUTHOR, newest close first."""
    found = search(f"author:{AUTHOR}+is:pr+is:unmerged+is:closed", refresh, warn)
    rows = []
    for item in found.rows:
        row = base_row(item)
        row["closed_at"] = item.get("closed_at")
        rows.append(row)
    rows.sort(key=lambda r: (r["closed_at"] or ""), reverse=True)
    return Result(rows, found.total, found.pages)


def get_all(url, refresh=False):
    """Every item of a paginated GitHub list endpoint."""
    out, page = [], 1
    sep = "&" if "?" in url else "?"
    while True:
        batch = api(f"{url}{sep}per_page=100&page={page}", refresh)
        if not isinstance(batch, list):
            raise RuntimeError("expected a list")
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def comment_attention(repo, number, pr_url, author, comments):
    """One attention item when another person's latest comment waits for the author."""
    def login_of(comment):
        return ((comment.get("user") or {}).get("login") or "")

    def is_bot(comment):
        user = comment.get("user") or {}
        login = user.get("login") or ""
        return not login or user.get("type") == "Bot" or login.lower().endswith("[bot]")

    ordered = sorted((c for c in comments if c.get("created_at")),
                     key=lambda c: c["created_at"])
    mine = [c for c in ordered if login_of(c).lower() == author.lower()]
    last_mine = mine[-1]["created_at"] if mine else ""
    waiting = [c for c in ordered
               if not is_bot(c) and login_of(c).lower() != author.lower()]
    if not waiting:
        return None
    last = waiting[-1]
    if last["created_at"] <= last_mine:
        return None

    body = " ".join((last.get("body") or "").split())
    excerpt = body[:137] + "..." if len(body) > 140 else body
    login = login_of(last)
    detail = f"@{login} commented on {repo}#{number}"
    detail += f': "{excerpt}"' if excerpt else "."
    return {
        "id": f"comment:{repo}#{number}:{last.get('id', last['created_at'])}",
        "kind": "comment",
        "title": "Comment needs a review",
        "detail": detail,
        "repo": repo,
        "number": number,
        "author": login,
        "created_at": last["created_at"],
        "url": last.get("html_url") or pr_url,
    }


def collect_attention(rows, closed_rows, refresh=False, warn=None, jobs=None):
    """Open pull requests, review requests, and comments that wait for a reply.

    Returns (items, complete). A failed lookup warns, marks complete False, and
    does not stop the core data refresh. Bots and the author's own comments are
    ignored.
    """
    warn = warn or (lambda message: None)
    jobs = max(1, jobs or JOBS)
    items, seen, complete = [], set(), True

    def add(item):
        if item["id"] not in seen:
            seen.add(item["id"])
            items.append(item)

    def search_rows(query, label):
        nonlocal complete
        found = search(query, refresh, warn)
        if found.total is None:
            complete = False
            return []
        if len(found.rows) < min(found.total, MAX_SEARCH_RESULTS):
            warn(f"{label}: read {len(found.rows)} of {found.total}")
            complete = False
        if found.total > MAX_SEARCH_RESULTS:
            warn(f"{label}: GitHub returns only the first {MAX_SEARCH_RESULTS} results")
            complete = False
        return found.rows

    open_rows = search_rows(f"author:{AUTHOR}+is:pr+is:open", "open pull requests")
    for item in open_rows:
        row = base_row(item)
        opened = (row.get("created_at") or "")[:10]
        detail = f"{row['repo']}#{row['number']} is open and waits for review"
        detail += f" (opened {opened})." if opened else "."
        add({
            "id": f"open:{row['repo']}#{row['number']}",
            "kind": "open_pr",
            "title": "Open pull request",
            "detail": detail,
            "repo": row["repo"],
            "number": row["number"],
            "created_at": row["created_at"],
            "url": row["url"],
        })

    for item in search_rows(f"review-requested:{AUTHOR}+is:pr+is:open", "review requests"):
        row = base_row(item)
        opener = ((item.get("user") or {}).get("login") or "")
        detail = f"{row['repo']}#{row['number']} asks for your review."
        if opener:
            detail += f" Opened by @{opener}."
        add({
            "id": f"review:{row['repo']}#{row['number']}",
            "kind": "review_requested",
            "title": "Review requested",
            "detail": detail,
            "repo": row["repo"],
            "number": row["number"],
            "created_at": row["created_at"],
            "url": row["url"],
        })

    targets = {}

    def add_target(row, status, check_reviews):
        key = (row["repo"], row["number"])
        target = targets.setdefault(key, {
            "repo": row["repo"], "number": row["number"], "status": status,
            "comments": row.get("comments") or 0,
            "review_comments": row.get("review_comments") or 0,
            "url": row["url"], "check_reviews": check_reviews,
        })
        if check_reviews:
            target["check_reviews"] = True

    for row in rows:
        add_target(row, "merged", True)
    for row in closed_rows:
        add_target(row, "closed", False)
    for item in open_rows:
        add_target(base_row(item), "open", True)

    checks = []
    for target in targets.values():
        if (target["comments"] > 0 or
                (target["check_reviews"] and
                 (target["review_comments"] > 0 or target["status"] == "open"))):
            checks.append(target)

    def check(target):
        repo, number = target["repo"], target["number"]
        comments, failures = [], []
        if target["comments"] > 0:
            try:
                comments += get_all(
                    f"https://api.github.com/repos/{repo}/issues/{number}/comments", refresh)
            except Exception as e:
                failures.append(f"{repo}#{number} comments: {e}")
        if target["check_reviews"] and (target["review_comments"] > 0
                                        or target["status"] == "open"):
            try:
                comments += get_all(
                    f"https://api.github.com/repos/{repo}/pulls/{number}/comments", refresh)
            except Exception as e:
                failures.append(f"{repo}#{number} review comments: {e}")
        return comment_attention(repo, number, target["url"], AUTHOR, comments), failures

    failures_all = []
    if checks:
        with ThreadPoolExecutor(max_workers=min(jobs, len(checks))) as pool:
            for item, failures in pool.map(check, checks):
                if item:
                    add(item)
                failures_all.extend(failures)
    if failures_all:
        complete = False
        for failure in failures_all[:5]:
            warn(f"attention: {failure}")
        if len(failures_all) > 5:
            warn(f"attention: {len(failures_all) - 5} more lookups failed")
    return items, complete


def ensure_clone(repo, warn):
    """A bare, blob-less clone in repos/. Returns (path, fresh), or (None, False)."""
    dest = REPOS / repo.replace("/", "__")
    if dest.exists():
        try:
            subprocess.run(["git", "-C", str(dest), "fetch", "--quiet", "--prune", "origin"],
                           check=True, capture_output=True, text=True, timeout=300)
            return dest, True
        except Exception as e:
            warn(f"{repo}: fetch failed ({e}); using the last clone")
            return dest, False
    REPOS.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(["git", "clone", "--quiet", "--bare", "--filter=blob:none",
                        "--single-branch", f"https://github.com/{repo}.git", str(dest)],
                       check=True, capture_output=True, text=True, timeout=300)
    except Exception as e:
        warn(f"{repo}: clone failed: {e}")
        return None, False
    return dest, True


def revert_commits(repo_dir):
    """Commits on the default branch whose message mentions a revert."""
    branch = subprocess.run(["git", "-C", str(repo_dir), "symbolic-ref", "--short", "HEAD"],
                            check=True, capture_output=True, text=True).stdout.strip()
    out = subprocess.run(["git", "-C", str(repo_dir), "log", "--format=%H%x1f%cI%x1f%B%x1e",
                          "--regexp-ignore-case", "--grep=Revert", "--grep=Reapply", branch],
                         check=True, capture_output=True, text=True).stdout
    for record in out.split("\x1e"):
        parts = record.strip().split("\x1f")
        if len(parts) >= 3:
            yield {"sha": parts[0], "date": parts[1], "message": parts[2]}


def match_reverts(commits, rows, repo):
    """Map (repo, number) to the commit that reverted it.

    A revert counts when the message names the pull request, names the merge
    commit, or quotes the pull request title, also when the quoted title ends
    in "(#N)" the way a squash commit does. A later reapply clears the mark.
    Committer dates decide the order, so a rebased commit still counts.
    """
    by_number = {r["number"]: r for r in rows}
    titles = {" ".join(r["title"].split()).lower(): r["number"] for r in rows}
    events = []

    for commit in commits:
        message = commit["message"]
        when = parse_time(commit["date"]) or datetime(1970, 1, 1, tzinfo=timezone.utc)
        hits = []

        for action, quoted in QUOTED.findall(message):
            kind = "reapply" if action.lower() == "reapply" else "revert"
            text = " ".join(quoted.split())
            trailing = re.search(r"\(#(\d+)\)$", text)
            if trailing and int(trailing.group(1)) in by_number:
                hits.append((int(trailing.group(1)), kind))
            number = titles.get(re.sub(r"\s*\(#\d+\)$", "", text).lower())
            if number:
                hits.append((number, kind))
        for full, number in REVERT_PR.findall(message):
            if full.lower() == repo.lower():
                hits.append((int(number), "revert"))
        for sha in REVERT_SHA.findall(message):
            for row in rows:
                if (row.get("merge_commit") or "").startswith(sha.lower()):
                    hits.append((row["number"], "revert"))

        events += [(when, kind, number, commit) for number, kind in hits]

    marks = {}
    for when, kind, number, commit in sorted(events, key=lambda e: e[0]):
        row = by_number.get(number)
        merged = parse_time(row.get("merged_at")) if row else None
        if merged and when <= merged:
            continue
        if kind == "reapply":
            marks.pop((repo, number), None)
        else:
            marks[(repo, number)] = {"sha": commit["sha"], "date": commit["date"],
                                     "url": f"https://github.com/{repo}/commit/{commit['sha']}"}
    return marks


def collect_reverts(rows, warn=None, jobs=None):
    """Check every repo's default branch for commits that reverted a merge."""
    warn = warn or (lambda message: None)
    jobs = max(1, jobs or JOBS)
    groups = by_repo(rows)

    def work(repo):
        dest, fresh = ensure_clone(repo, warn)
        if dest is None:
            return repo, {}, False
        try:
            return repo, match_reverts(list(revert_commits(dest)), groups[repo], repo), fresh
        except Exception as e:
            warn(f"{repo}: could not read the default branch: {e}")
            return repo, {}, False

    marks, complete = {}, True
    with ThreadPoolExecutor(max_workers=min(jobs, max(len(groups), 1))) as pool:
        for repo, found, ok in pool.map(work, sorted(groups)):
            marks.update(found)
            complete = complete and ok
    return marks, complete


def apply_reverts(rows, marks):
    """Mark rows and take the score of a reverted merge down to 0."""
    for row in rows:
        mark = marks.get((row["repo"], row["number"]))
        row["reverted"] = bool(mark)
        row["reverted_by"] = mark
        if mark:
            row["score_before_revert"] = row["score"]
            row["score"] = 0.0
            row["tier"] = "reverted"


def by_repo(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["repo"], []).append(row)
    return groups


def ranked(groups):
    return sorted(groups.items(), key=lambda kv: -sum(r["score"] for r in kv[1]))


def previous():
    """The last good database, or {} when there is none yet."""
    try:
        return json.loads((HERE / "merges.json").read_text())
    except Exception:
        return {}


def previous_rows(doc):
    return {(r["repo"], r["number"]): r for r in doc.get("merges", [])}


def previous_closed(doc):
    return doc.get("closed") or [], doc.get("totals", {}).get("closed_total")


def previous_reverts(doc):
    return {(r["repo"], r["number"]): r.get("reverted_by")
            for r in doc.get("merges", [])
            if r.get("reverted") and r.get("reverted_by")}


def build_doc(merged, closed, reverts_complete=True, attention=None,
              attention_complete=True):
    rows = merged.rows
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    totals = {
        "merges": len(rows),
        "closed": len(closed.rows),
        "reverted": sum(1 for r in rows if r.get("reverted")),
        "search_total": merged.total,
        "search_complete": merged.total is not None and len(rows) == merged.total,
        "details_complete": all(r["additions"] is not None and r["files"] is not None
                                for r in rows),
        "closed_total": closed.total,
        "closed_complete": closed.total is not None and len(closed.rows) == closed.total,
        "reverts_complete": reverts_complete,
        "pages_read": merged.pages,
        "closed_pages": closed.pages,
        "repos": len(merged.repos),
        "lines": sum((r["additions"] or 0) + (r["deletions"] or 0) for r in rows),
        "files": sum(r["files"] or 0 for r in rows),
        "score": round(sum(r["score"] for r in rows), 1),
    }
    attention_items, seen = [], set()

    def add(item):
        if item["id"] not in seen:
            seen.add(item["id"])
            attention_items.append(dict(item))

    for item in attention or []:
        add(item)
    for row in rows:
        if row.get("reverted"):
            mark = row.get("reverted_by") or {}
            add({
                "id": f"reverted:{row['repo']}#{row['number']}",
                "kind": "reverted",
                "title": "Merge was reverted",
                "detail": f"{row['repo']}#{row['number']} was reverted by commit "
                          f"{(mark.get('sha') or 'unknown')[:8]}. Check if it needs a fix.",
                "repo": row["repo"],
                "number": row["number"],
                "created_at": mark.get("date") or generated,
                "url": mark.get("url") or row.get("url"),
            })
    gaps = []
    if not totals["search_complete"]:
        gaps.append(f"read {len(rows)} of {totals['search_total']} merges")
    if not totals["details_complete"]:
        gaps.append("some merges are missing line or file counts")
    if not totals["closed_complete"]:
        gaps.append(f"read {len(closed.rows)} of {totals['closed_total']} closed pull requests")
    if not totals["reverts_complete"]:
        gaps.append("the revert check did not finish")
    if gaps:
        add({
            "id": "incomplete:data",
            "kind": "incomplete",
            "title": "Tracker data is incomplete",
            "detail": "The tracker did not finish a read: " + "; ".join(gaps) + ".",
            "created_at": generated,
        })
    if not attention_complete:
        add({
            "id": "incomplete:notifications",
            "kind": "incomplete",
            "title": "Notification checks incomplete",
            "detail": "Some open pull request, review, or comment checks failed. Run the refresh again.",
            "created_at": generated,
        })
    attention_items.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    attention_items.sort(key=lambda item: ATTENTION_ORDER.get(item.get("kind"), 9))
    totals["attention"] = len(attention_items)
    totals["attention_complete"] = attention_complete
    return {
        "author": AUTHOR,
        "generated_at": generated,
        "weights": WEIGHTS,
        "reference_points": REF,
        "totals": totals,
        "repos": merged.repos,
        "merges": rows,
        "closed": closed.rows,
        "attention": attention_items,
    }


def write_files(doc):
    text = json.dumps(doc, indent=2) + "\n"
    (HERE / "merges.json").write_text(text)
    site = HERE / "site" / "public"
    site.mkdir(parents=True, exist_ok=True)
    (site / "data.json").write_text(text)


def write_md(doc):
    rows, closed = doc["merges"], doc["closed"]
    totals = doc["totals"]
    groups = by_repo(rows)
    closed_counts = {repo: len(rs) for repo, rs in by_repo(closed).items()}

    out = [f"# Merge map — {doc['author']}", "",
           f"Generated {doc['generated_at'][:19]}Z from the GitHub API. "
           f"{len(rows)} merged pull requests in {len(groups)} repos, "
           f"{totals['lines']} lines in total. "
           f"{len(closed)} pull requests closed without a merge.", ""]
    if totals["reverted"]:
        out[2] += f" {totals['reverted']} of them were reverted later and score 0."
    out += ["Score is out of 100. It mixes size, repo reach, files touched, "
            "discussion and code against docs. The weights are in config.json.", ""]

    gaps = []
    if not totals["search_complete"]:
        gaps.append(f"read {len(rows)} of {totals['search_total']} merges")
    if not totals["details_complete"]:
        gaps.append("some merges are missing line or file counts")
    if not totals["closed_complete"]:
        gaps.append(f"read {len(closed)} of {totals['closed_total']} closed pull requests")
    if not totals["reverts_complete"]:
        gaps.append("the revert check did not finish")
    if gaps:
        out += ["**Incomplete:** " + "; ".join(gaps) + ".", ""]

    attention = doc.get("attention") or []
    if attention:
        out += ["## Needs attention", "",
                f"{len(attention)} item(s) need a look.", ""]
        for item in attention:
            line = f"- **{item['title']}** — {item['detail']}"
            if item.get("url"):
                line += f" [Open]({item['url']})"
            out.append(line)
        out.append("")

    out += ["| Repo | Merges | Lines | Best | Mean | Closed |", "|---|---:|---:|---:|---:|---:|"]
    for repo, rs in ranked(groups):
        out.append(f"| `{repo}` | {len(rs)} | "
                   f"{sum((r['additions'] or 0) + (r['deletions'] or 0) for r in rs)} | "
                   f"{max(r['score'] for r in rs)} | "
                   f"{round(sum(r['score'] for r in rs) / len(rs), 1)} | "
                   f"{closed_counts.get(repo, 0)} |")

    for repo, rs in ranked(groups):
        stars = rs[0].get("repo_stars")
        out += ["", f"## {repo}", "",
                f"{len(rs)} merged. {stars if stars is not None else '?'} stars.", "",
                "| PR | Title | Merged | +/- | Files | Score |", "|---:|---|---|---:|---:|---:|"]
        for r in sorted(rs, key=lambda r: -r["score"]):
            delta = f"+{r['additions']} / -{r['deletions']}" if r["additions"] is not None else "?"
            note = " (reverted)" if r.get("reverted") else ""
            out.append(f"| [#{r['number']}]({r['url']}) | {r['title'].replace('|', '/')} "
                       f"| {(r['merged_at'] or '')[:10]} | {delta} | "
                       f"{r['files'] if r['files'] is not None else '?'} | {r['score']}{note} |")

    out += ["", "## Closed without a merge", "",
            f"{len(closed)} pull requests were closed and never merged.", "",
            "| PR | Title | Repo | Closed | Comments |", "|---:|---|---|---|---:|"]
    for r in closed:
        out.append(f"| [#{r['number']}]({r['url']}) | {r['title'].replace('|', '/')} "
                   f"| `{r['repo']}` | {(r['closed_at'] or '')[:10]} | {r['comments']} |")

    reverted = [r for r in rows if r.get("reverted")]
    if reverted:
        out += ["", "## Reverted later", "",
                f"{len(reverted)} merges were reverted on the default branch. They score 0.", "",
                "| PR | Title | Reverted by | When |", "|---:|---|---|---|"]
        for r in reverted:
            mark = r["reverted_by"]
            out.append(f"| [#{r['number']}]({r['url']}) | {r['title'].replace('|', '/')} "
                       f"| [{mark['sha'][:8]}]({mark['url']}) | {(mark['date'] or '')[:10]} |")

    (HERE / "MERGES.md").write_text("\n".join(out) + "\n")


def write_badges(doc):
    """Write the dynamic GitHub README badge and wide profile card."""
    author = doc["author"]
    totals = doc["totals"]
    merges, lines = totals["merges"], totals["lines"]
    repos, closed = totals["repos"], totals["closed"]
    files, reverted = totals["files"], totals["reverted"]
    esc = lambda value: xml_escape(str(value), {'"': "&quot;"})
    font = "-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif"

    label = f"{author} · merged work"
    value = f"{merges} merged · {lines:,} lines"
    lw = max(86, int(len(label) * 6.6) + 22)
    vw = max(86, int(len(value) * 6.6) + 22)
    w, h = lw + vw, 28
    title = (f"{author}: {merges} merged pull requests, {repos} repos, "
             f"{lines:,} lines changed")
    badge = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(title)}">
  <title>{esc(title)}</title>
  <defs><clipPath id="r"><rect width="{w}" height="{h}" rx="6"/></clipPath></defs>
  <g clip-path="url(#r)" font-family="{font}" font-size="12" font-weight="600" fill="#fff">
    <rect width="{lw}" height="{h}" fill="#18181b"/>
    <rect x="{lw}" width="{vw}" height="{h}" fill="#2563eb"/>
    <text x="{lw // 2}" y="18" text-anchor="middle">{esc(label)}</text>
    <text x="{lw + vw // 2}" y="18" text-anchor="middle">{esc(value)}</text>
  </g>
</svg>
'''

    status = (f"{merges} merged PRs · {lines:,} lines · {repos} repos · "
              f"{closed} closed")
    detail = f"{merges} merged · {files:,} files touched · {reverted} reverted"
    name_size = 28 if len(author) <= 16 else 22
    card = f'''<svg xmlns="http://www.w3.org/2000/svg" width="600" height="160" viewBox="0 0 600 160" role="img" aria-label="{esc(title)}">
  <title>{esc(title)}</title>
  <defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0b1220"/><stop offset="1" stop-color="#13294b"/></linearGradient></defs>
  <rect width="600" height="160" rx="16" fill="url(#bg)"/>
  <rect x="0.5" y="0.5" width="599" height="159" rx="15.5" fill="none" stroke="#233b5e"/>
  <g font-family="{font}">
    <text x="28" y="38" fill="#93c5fd" font-size="11" font-weight="700" letter-spacing="2">MERGE TRACKER</text>
    <text x="28" y="76" fill="#f8fafc" font-size="{name_size}" font-weight="700">{esc(author)} — merged work</text>
    <text x="28" y="104" fill="#cbd5e1" font-size="13">{esc(status)}</text>
    <text x="28" y="136" fill="#60a5fa" font-size="13" font-weight="600">{esc(detail)}</text>
    <text x="572" y="136" text-anchor="end" fill="#94a3b8" font-size="11">updated {esc(doc["generated_at"][:10])}</text>
  </g>
</svg>
'''
    site = HERE / "site" / "public"
    site.mkdir(parents=True, exist_ok=True)
    (site / "badge.svg").write_text(badge)
    (site / "card.svg").write_text(card)


def main():
    global AUTHOR
    parser = argparse.ArgumentParser(description="Refresh the merge tracker.")
    parser.add_argument("--refresh", action="store_true", help="ignore the cache")
    parser.add_argument("--jobs", type=int, default=JOBS,
                        help=f"parallel requests (default {JOBS})")
    parser.add_argument("--config", type=Path,
                        help="config file (default: contributions/config.json)")
    parser.add_argument("--user", help="GitHub login to track (overrides the config author)")
    args = parser.parse_args()
    user = None
    if args.user is not None:
        user = args.user.strip()
        if user.startswith("@"):
            user = user[1:]
        if not user:
            print("User must not be empty.")
            return 2
        if not LOGIN.fullmatch(user):
            print(f"Invalid GitHub login: {user!r}.")
            return 2
    config = args.config or (HERE / "config.json")
    try:
        config_author = apply_config(load_config(config, required=args.config is not None))
    except ConfigError as error:
        print(f"Config error: {error}")
        return 2
    AUTHOR = user or config_author
    if not AUTHOR:
        print(f"Set an author in {config} or pass --user.")
        return 2
    if not LOGIN.fullmatch(AUTHOR):
        print(f"Invalid GitHub login in {config}: {AUTHOR!r}.")
        return 2

    started = time.time()
    past = previous()
    merged = collect_merged(args.refresh, warn=print, jobs=args.jobs,
                            previous=previous_rows(past))
    # A failed read must not replace the last good files with an empty set.
    if not merged.rows or merged.total is None:
        print("Nothing was read, so no output file was changed.")
        return 1

    closed = collect_closed(args.refresh, warn=print)
    if closed.total is None or len(closed.rows) < closed.total:
        old, old_total = previous_closed(past)
        if not old:
            print("Nothing was read, so no output file was changed.")
            return 1
        print(f"The closed list is short or missing; kept the last {len(old)} rows.")
        closed = Result(old, old_total, closed.pages)

    marks, reverts_complete = collect_reverts(merged.rows, warn=print, jobs=args.jobs)
    if not reverts_complete:
        old = previous_reverts(past)
        if not old and not marks:
            print("The revert check did not finish, so no output file was changed.")
            return 1
        print(f"The revert check did not finish; kept {len(old)} old marks and "
              f"{len(marks)} new ones.")
        marks = {**old, **marks}
    apply_reverts(merged.rows, marks)

    attention, attention_complete = collect_attention(
        merged.rows, closed.rows, refresh=args.refresh, warn=print, jobs=args.jobs)
    doc = build_doc(merged, closed, reverts_complete, attention=attention,
                    attention_complete=attention_complete)
    write_files(doc)
    write_md(doc)
    write_badges(doc)

    print(f"{len(merged.rows)} merges (search said {merged.total}, {merged.pages} page(s)), "
          f"{len(closed.rows)} closed without a merge (said {closed.total}), "
          f"{doc['totals']['reverted']} reverted later, {len(merged.repos)} repos, "
          f"{doc['totals']['lines']} lines, {doc['totals']['files']} files, "
          f"{len(doc['attention'])} need attention, took {time.time() - started:.1f}s")
    for repo, rs in ranked(by_repo(merged.rows)):
        print(f"  {repo:32s} {len(rs):2d} merges  total {round(sum(r['score'] for r in rs), 1):5}")
    if merged.notes:
        print("\nNot fetched (run again later, the rows are kept):")
        for note in merged.notes:
            print("  " + note)

    core_ok = all(doc["totals"][k] for k in
                  ("search_complete", "details_complete", "closed_complete", "reverts_complete"))
    if not core_ok:
        print(f"WARNING: read {len(merged.rows)} merges of {merged.total}, "
              f"all details: {doc['totals']['details_complete']}, "
              f"closed: {len(closed.rows)} of {closed.total}, "
              f"reverts: {doc['totals']['reverts_complete']}")
    if not attention_complete:
        print("WARNING: one or more notification checks did not finish; "
              "the attention list may be short.")
    return 0 if core_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
