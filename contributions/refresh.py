#!/usr/bin/env python3
"""Track every pull request by an author: the ones that merged, and the ones
that closed without a merge. Score each merge, and mark the ones later reverted.

Outputs, all written from one run:
  merges.json            the database: merges, closed pull requests, attention, totals
  MERGES.md              the map, grouped by repo
  site/public/data.json  the file the published site reads
  site/public/badge.svg  compact badge for a GitHub README
  site/public/card.svg   wide summary card for a GitHub README or profile
  notify_state.json      sent notification IDs, when external messages are on
  alert_state.json       sent alert IDs, when reverted/gap alerts are on
  notification-state.json  dashboard state, when sync.store is "file"
  repos/                 bare, blob-less clones, used to check for reverts

A merge is marked reverted when a later commit on the default branch reverts
it. A reverted merge scores 0, so the total only counts work that is still
there.

Usage
  python3 refresh.py              # fetch fresh from GitHub and rebuild
  python3 refresh.py --refresh    # same (kept for old scripts)
  python3 refresh.py --jobs 16    # parallel requests (default 8)
  python3 refresh.py --user you   # track another GitHub login
  python3 refresh.py --config path/to/config.json
  python3 refresh.py --dry-run    # print alerts instead of sending them
  GITHUB_TOKEN=... python3 refresh.py

Every run fetches fresh from GitHub. The local cache is only a record now, so
an old cache can never leave stale data or stale marks on the page. A merged
or closed pull request never stays in the open list: the open list comes from
one fresh GraphQL query, sent at the start of every run.

Set the author in config.json, pass --user, or pass --config to read another
file. A config file holds the author, the score weights, the
per-pull-request kind overrides, closed pull request reason overrides,
notification and alert settings, and the sync store choice.

GITHUB_TOKEN is required for the open pull request check: the Waiting on you
queue, review decisions, comments, and failing checks. Without a token that
check fails and no file is changed. Requests run in parallel. A total failure
stops the run. A partial read keeps the last good rows, marks the lists
incomplete, and exits non-zero so the gap stays visible.
"""

import argparse
import hashlib
import http.client
import io
import json
import math
import os
import re
import smtplib
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage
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

# Fix a wrong closed-reason match or next step by hand. Set these in config.json
# as closed_overrides. (repo, pr number) -> {"reason": key, "next_step": text}.
CLOSED_OVERRIDES = {}

# Notification settings from config.json. Open pull requests stay off external
# messages unless listed in open_prs, and off the dashboard badge unless
# badge_open_prs is true. Muted repos and item types are filtered out.
NOTIFICATIONS = {
    "mode": "none",
    "webhook_format": "auto",
    "open_prs": set(),
    "mute_repos": set(),
    "mute_types": set(),
    "badge_open_prs": False,
}

# Shared dashboard state (read, snooze, dismiss) lives on its own branch so
# the daily data refresh never conflicts with browser writes.
# Alerts for reverted merges and tracker data gaps. Off by default. Each
# event sends one short message to the configured webhook and/or SMTP block.
ALERTS = {
    "enabled": False,
    "webhook_url": "",
    "smtp": {"host": "", "port": 587, "user": "", "password": "", "from": "", "to": []},
}

# Shared dashboard state (read, snooze, dismiss) lives on its own branch so
# the daily data refresh never conflicts with browser writes. With
# sync.store = "file" it lives in a plain JSON file next to notify_state.json.
SYNC = {
    "repo": "",
    "branch": "notification-state",
    "path": "notification-state.json",
    "store": "branch",
    "file": "notification-state.json",
}

# Notification order: comments first, then review requests, reverts, open PRs, data gaps.
ATTENTION_ORDER = {"comment": 0, "review_requested": 1, "reverted": 2, "open_pr": 3,
                   "incomplete": 4}
NOTIFICATION_TYPES = ("comment", "review_requested", "open_pr", "reverted", "incomplete")

# Waiting on you queue: one row per open pull request, newest first.
WAITING_ORDER = {"comment": 0, "changes_requested": 1, "check_failed": 2, "stale": 3}
STALE_DAYS = 7
GRAPHQL_URL = "https://api.github.com/graphql"
OPEN_PRS_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    pullRequests(states: OPEN, first: 100, after: $cursor,
                 orderBy: {field: UPDATED_AT, direction: DESC}) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        number title url state isDraft createdAt updatedAt
        repository { nameWithOwner }
        headRefOid
        reviewDecision
        comments(last: 50) { totalCount nodes { author { __typename login } body createdAt url } }
        reviews(last: 30) { totalCount nodes { author { __typename login } state submittedAt body } }
        commits(last: 1) { nodes { commit { committedDate } } }
        reviewThreads(first: 50) { totalCount nodes { isResolved isOutdated
          comments(first: 20) { nodes { author { __typename login } body createdAt url } } } }
        statusCheckRollup { state contexts(first: 100) { nodes {
          __typename
          ... on CheckRun { name status conclusion detailsUrl completedAt }
          ... on StatusContext { context state targetUrl }
        } } }
      }
    }
  }
}
"""
BOT_NOISE = ("no actionable", "all committers have signed", "all contributors have signed",
             "review complete", "reviews paused", "codex review summary", "0 issues found",
             "analysis chain", "verified in ")

# Why a closed pull request did not merge, and what to do next.
CLOSED_REASONS = {
    "duplicate": {
        "label": "Duplicate or superseded", "revive": "no",
        "next_step": "No need to reopen. Follow the other pull request or issue and add anything missing there.",
    },
    "already_done": {
        "label": "Already handled", "revive": "no",
        "next_step": "No need to reopen. Check the current code first and focus on a gap that still exists.",
    },
    "needs_changes": {
        "label": "Changes or update needed", "revive": "yes",
        "next_step": "Fix the feedback, rebase if needed, then ask to reopen or open a new pull request.",
    },
    "needs_info": {
        "label": "Needs a reply or fix", "revive": "yes",
        "next_step": "Answer the feedback or fix the issue, then ask to reopen or open a new pull request.",
    },
    "not_accepted": {
        "label": "Not accepted", "revive": "no",
        "next_step": "Do not reopen unless the scope changes. Read CONTRIBUTING.md and discuss the idea first.",
    },
    "closed_by_you": {
        "label": "Closed by you", "revive": "yes",
        "next_step": "Reopen it if the change still fits, and add a short note for reviewers.",
    },
    "automatic": {
        "label": "Closed by a bot", "revive": "maybe",
        "next_step": "Check why the bot closed it. If the change still fits, update it and reopen or open a new pull request.",
    },
    "unclear": {
        "label": "No stated reason", "revive": "maybe",
        "next_step": "Ask why in a comment first. Reopen only if the repo allows it and the change still applies.",
    },
}
CLOSED_REASON_ORDER = ("duplicate", "already_done", "needs_info", "needs_changes", "not_accepted",
                       "closed_by_you", "automatic", "unclear")
CLOSED_REASON_FIELDS = ("closed_by", "closed_by_you", "close_reason", "reason_label",
                        "reason_detail", "reason_quote", "reason_url", "revive", "next_step")
REASON_PATTERNS = tuple((key, tuple(re.compile(pattern, re.I) for pattern in patterns))
                        for key, patterns in (
    ("duplicate", (
        r"\bduplicates?\b", r"\bsupersed(?:e|ed|es|ing)\b", r"\blanded first\b",
        r"\b(?:has |have )?landed\b", r"\b(?:fixed|addressed|resolved|covered|implemented)\b[^.]{0,80}\bfirst\b",
        r"\balready (?:merged|landed|fixed|fixes|covered|implemented|handled|done|opened|added)\b",
        r"\bsame (?:change|fix|patch|thing|work)\b", r"\breplaced by\b",
        r"\bcovered by\b", r"\bin favor of #\d+\b", r"\bfollow the first[- ]come\b",
        r"\brepeats? (?:closed|an? earlier|#\d+)", r"\b(?:another|other) pr\b",
    )),
    ("already_done", (
        r"\balready (?:names?|has|have|contains?|lists?|includes?|supports?|uses?|does|handles?|exists?|added|present|in main|on main|in the|on line|points?)\b",
        r"\bno longer needed\b", r"\bnot needed\b", r"\bredundant\b", r"\bsame links?\b",
    )),
    ("not_accepted", (
        r"\bwon'?t merge\b", r"\bwill not merge\b", r"\bnot (?:going to|gonna) merge\b",
        r"\bnot planned\b", r"\bnot accepting\b", r"\bout of scope\b", r"\bnot in scope\b",
        r"\bnot a fit\b", r"\bnot interested\b", r"\bdon'?t want\b", r"\bdo not want\b",
        r"\bno plans?\b", r"\bplease refrain\b", r"\bai[- ]generated\b", r"\bspam\b",
        r"\bwrong repo(?:sitory)?\b", r"\bnot something we\b",
        r"\bclosed (?:as )?(?:not planned|out of scope)\b",
        r"\b(?:ai|llm)\s+policy\b", r"\bpolicy\b[^.]{0,40}\b(?:violat|breach)",
        r"\bviolat(?:e|es|ed|ing|ion)\b[^.]{0,60}\bpolicy\b",
        r"\b(?:don'?t|do not|does not) intend\b", r"\bi prefer\b", r"\bunmaintained\b",
        r"\bintended,? documented behavior\b", r"\bworks as intended\b", r"\bby design\b",
        r"\bwe (?:refuse|decline|declined)\b",
    )),
    ("needs_changes", (
        r"\bchanges? requested\b", r"\brequest(?:ed|ing)? changes?\b",
        r"\bneeds? (?:a )?(?:rebase|tests?|changes?|update|work|fix)\b",
        r"\bplease (?:fix|update|rebase|rework|address|add|run|resolve|squash|make|reopen)\b",
        r"\bfailing (?:tests?|checks?|ci)\b", r"\bci (?:is )?(?:failing|failed|red)\b",
        r"\bmerge conflicts?\b", r"\bconflicts? (?:now|with)\b", r"\boutdated\b",
        r"\bstale\b", r"\brebase\b", r"\bdoes not pass\b", r"\bnot passing\b",
    )),
    ("needs_info", (
        r"\bcould not reproduce\b", r"\bcannot reproduce\b", r"\bcan't reproduce\b",
        r"\bnot reproducible\b", r"\bneeds? (?:a )?(?:repro|reproduction|more info|details|clarification)\b",
        r"\bplease (?:explain|clarify|provide|share|confirm)\b",
    )),
))

AUTHOR = ""


class ConfigError(ValueError):
    """A config.json the tracker cannot use."""


def load_config(path, required=False):
    """Read config.json. A missing default is fine; a broken or explicit missing file is not."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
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
    """Set normalized weights and overrides; return the config author."""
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

    closed_overrides = raw.get("closed_overrides", {})
    if not isinstance(closed_overrides, dict):
        raise ConfigError("closed_overrides must be an object.")
    CLOSED_OVERRIDES.clear()
    for key, override in closed_overrides.items():
        repo, _, number = key.rpartition("#")
        if not repo or not number.isdigit():
            raise ConfigError(f"closed override {key!r} must look like owner/repo#123.")
        if not isinstance(override, dict):
            raise ConfigError(f"closed override {key!r} must be an object.")
        unknown = sorted(set(override) - {"reason", "next_step"})
        if unknown:
            raise ConfigError(f"closed override {key!r} has unknown field {unknown[0]!r}; "
                              "use reason, next_step.")
        reason = override.get("reason")
        next_step = override.get("next_step")
        if reason is None and next_step is None:
            raise ConfigError(f"closed override {key!r} needs reason or next_step.")
        if reason is not None and reason not in CLOSED_REASONS:
            raise ConfigError(f"closed override {key!r} reason must be one of "
                              f"{', '.join(CLOSED_REASON_ORDER)}.")
        if next_step is not None:
            if not isinstance(next_step, str) or not next_step.strip():
                raise ConfigError(f"closed override {key!r} next_step must be a "
                                  "non-empty string.")
            next_step = next_step.strip()
        CLOSED_OVERRIDES[(repo, int(number))] = {
            "reason": reason, "next_step": next_step,
        }

    notifications = raw.get("notifications", {})
    if not isinstance(notifications, dict):
        raise ConfigError("notifications must be an object.")
    unknown = sorted(set(notifications) - {"mode", "webhook_format", "open_prs",
                                            "mute_repos", "mute_types", "badge_open_prs"})
    if unknown:
        raise ConfigError(f"notifications has unknown field {unknown[0]!r}; use mode, "
                          "webhook_format, open_prs, mute_repos, mute_types, badge_open_prs.")
    mode = notifications.get("mode", "none")
    if mode not in ("none", "digest", "webhook"):
        raise ConfigError("notifications mode must be one of none, digest, webhook.")
    webhook_format = notifications.get("webhook_format", "auto")
    if webhook_format not in ("auto", "slack", "discord", "json"):
        raise ConfigError("notifications webhook_format must be one of "
                          "auto, slack, discord, json.")
    open_prs = notifications.get("open_prs", [])
    if not isinstance(open_prs, list):
        raise ConfigError("notifications open_prs must be a list.")
    chosen_open = set()
    for key in open_prs:
        if not isinstance(key, str):
            raise ConfigError("notifications open_prs entries must look like owner/repo#123.")
        repo, _, number = key.rpartition("#")
        if not repo or not number.isdigit():
            raise ConfigError(f"notifications open_prs entry {key!r} must look like "
                              "owner/repo#123.")
        chosen_open.add((repo, int(number)))
    mute_repos = notifications.get("mute_repos", [])
    if not isinstance(mute_repos, list):
        raise ConfigError("notifications mute_repos must be a list.")
    muted_repos = set()
    for repo_name in mute_repos:
        if (not isinstance(repo_name, str) or
                not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo_name.strip())):
            raise ConfigError(f"notifications mute_repos entry {repo_name!r} must look like owner/repo.")
        muted_repos.add(repo_name.strip().lower())
    mute_types = notifications.get("mute_types", [])
    if not isinstance(mute_types, list):
        raise ConfigError("notifications mute_types must be a list.")
    muted_types = set()
    for kind in mute_types:
        if not isinstance(kind, str) or kind not in NOTIFICATION_TYPES:
            raise ConfigError(f"notifications mute_types entry {kind!r} must be one of "
                              f"{', '.join(NOTIFICATION_TYPES)}.")
        muted_types.add(kind)
    badge_open_prs = notifications.get("badge_open_prs", False)
    if not isinstance(badge_open_prs, bool):
        raise ConfigError("notifications badge_open_prs must be true or false.")
    NOTIFICATIONS.clear()
    NOTIFICATIONS.update({
        "mode": mode, "webhook_format": webhook_format, "open_prs": chosen_open,
        "mute_repos": muted_repos, "mute_types": muted_types,
        "badge_open_prs": badge_open_prs,
    })

    alerts = raw.get("alerts", {})
    if not isinstance(alerts, dict):
        raise ConfigError("alerts must be an object.")
    unknown = sorted(set(alerts) - {"enabled", "webhook_url", "smtp"})
    if unknown:
        raise ConfigError(f"alerts has unknown field {unknown[0]!r}; use enabled, "
                          "webhook_url, smtp.")
    alerts_enabled = alerts.get("enabled", False)
    if not isinstance(alerts_enabled, bool):
        raise ConfigError("alerts enabled must be true or false.")
    alert_url = alerts.get("webhook_url", "")
    if not isinstance(alert_url, str):
        raise ConfigError("alerts webhook_url must be a string.")
    alert_url = alert_url.strip()
    if alert_url and not re.match(r"^https?://", alert_url):
        raise ConfigError("alerts webhook_url must start with http:// or https://.")
    smtp_raw = alerts.get("smtp", {})
    if not isinstance(smtp_raw, dict):
        raise ConfigError("alerts smtp must be an object.")
    unknown = sorted(set(smtp_raw) - {"host", "port", "user", "password", "from", "to"})
    if unknown:
        raise ConfigError(f"alerts smtp has unknown field {unknown[0]!r}; use host, port, "
                          "user, password, from, to.")
    smtp_host = smtp_raw.get("host", "")
    smtp_user = smtp_raw.get("user", "")
    smtp_password = smtp_raw.get("password", "")
    smtp_from = smtp_raw.get("from", "")
    for label, value in (("host", smtp_host), ("user", smtp_user),
                         ("password", smtp_password), ("from", smtp_from)):
        if not isinstance(value, str):
            raise ConfigError(f"alerts smtp {label} must be a string.")
    smtp_port = smtp_raw.get("port", 587)
    if isinstance(smtp_port, bool) or not isinstance(smtp_port, int) or not 1 <= smtp_port <= 65535:
        raise ConfigError("alerts smtp port must be a number from 1 to 65535.")
    smtp_to = smtp_raw.get("to", [])
    if isinstance(smtp_to, str):
        smtp_to = [part.strip() for part in smtp_to.split(",") if part.strip()]
    if not isinstance(smtp_to, list) or any(not isinstance(a, str) or "@" not in a for a in smtp_to):
        raise ConfigError("alerts smtp to must be a list of email addresses.")
    smtp_to = [a.strip() for a in smtp_to]
    smtp_host = smtp_host.strip()
    if smtp_host and not smtp_to:
        raise ConfigError("alerts smtp needs at least one address in to.")
    if smtp_host and not (smtp_from.strip() or smtp_user.strip()):
        raise ConfigError("alerts smtp needs from or user as the sender.")
    env_ready = bool(os.environ.get("ALERT_WEBHOOK_URL", "").strip() or
                     os.environ.get("ALERT_SMTP_HOST", "").strip())
    if alerts_enabled and not alert_url and not smtp_host and not env_ready:
        raise ConfigError("alerts is enabled but has no webhook_url or smtp host.")
    ALERTS.clear()
    ALERTS.update({"enabled": alerts_enabled, "webhook_url": alert_url,
                   "smtp": {"host": smtp_host, "port": smtp_port, "user": smtp_user.strip(),
                            "password": smtp_password, "from": smtp_from.strip(),
                            "to": smtp_to}})

    sync = raw.get("sync", {})
    if not isinstance(sync, dict):
        raise ConfigError("sync must be an object.")
    unknown = sorted(set(sync) - {"repo", "branch", "path", "store", "file"})
    if unknown:
        raise ConfigError(f"sync has unknown field {unknown[0]!r}; use repo, branch, path, "
                          "store, file.")
    default_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    repo = sync.get("repo", default_repo)
    if not isinstance(repo, str):
        raise ConfigError("sync repo must be an owner/repo string.")
    repo = repo.strip()
    if repo and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ConfigError(f"sync repo {repo!r} must look like owner/repo.")
    branch = sync.get("branch", "notification-state")
    if (not isinstance(branch, str) or not branch.strip()
            or not re.fullmatch(r"[A-Za-z0-9._/-]+", branch.strip())
            or ".." in branch or branch.strip().startswith("/") or branch.strip().endswith("/")):
        raise ConfigError("sync branch must be a simple branch name.")
    path = sync.get("path", "notification-state.json")
    if (not isinstance(path, str) or not path.strip()
            or not re.fullmatch(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*", path.strip())
            or ".." in path):
        raise ConfigError("sync path must be a relative file path.")
    store = sync.get("store", "branch")
    if store not in ("branch", "file"):
        raise ConfigError("sync store must be branch or file.")
    state_file = sync.get("file", "notification-state.json")
    if (not isinstance(state_file, str) or not state_file.strip()
            or not re.fullmatch(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*", state_file.strip())
            or ".." in state_file):
        raise ConfigError("sync file must be a relative file path.")
    SYNC.clear()
    SYNC.update({"repo": repo, "branch": branch.strip(), "path": path.strip(),
                 "store": store, "file": state_file.strip()})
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


_HTTP = threading.local()


def _http_get(url, headers, timeout=30):
    """GET one URL with one keep-alive connection per thread. Follows redirects.

    One TLS handshake per thread instead of one per request saves a lot of
    time on a full refresh, which sends hundreds of requests.
    """
    for _ in range(4):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc != "api.github.com":
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, response.headers, response.read()
        target = parts.path + ("?" + parts.query if parts.query else "")
        conn = getattr(_HTTP, "conn", None)
        for attempt in (1, 2):
            if conn is None:
                conn = http.client.HTTPSConnection(parts.netloc, timeout=timeout)
                _HTTP.conn = conn
            try:
                conn.request("GET", target, headers=headers)
                response = conn.getresponse()
                body = response.read()
                break
            except (http.client.HTTPException, OSError):
                conn.close()
                conn = _HTTP.conn = None
                if attempt == 2:
                    raise
        if response.status in (301, 302, 303, 307, 308):
            location = response.getheader("Location")
            if not location:
                break
            url = urllib.parse.urljoin(url, location)
            continue
        if (response.getheader("Connection") or "").lower() == "close":
            conn.close()
            _HTTP.conn = None
        return response.status, response.headers, body
    raise RuntimeError("too many redirects: " + url)


def api(url, refresh=True):
    """GET one URL as JSON. Fresh by default; the cache file is only a record."""
    key = hashlib.sha1(url.encode()).hexdigest() + ".json"
    path = CACHE / key
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    if _remaining[0] == 0:
        raise RuntimeError("rate limit reached")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "merge-tracker"}
    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    status, response_headers, body = _http_get(url, headers)
    if status >= 400:
        error = urllib.error.HTTPError(url, status, f"HTTP {status}", response_headers,
                                       io.BytesIO(body))
        if status in (403, 429) and "rate limit" in body.decode(errors="ignore").lower():
            _remaining[0] = 0
            raise RuntimeError("rate limit reached") from error
        raise error
    left = response_headers.get("X-RateLimit-Remaining")
    _remaining[0] = int(left) if left is not None else _remaining[0]
    data = json.loads(body)
    if not TOKEN and _remaining[0] is not None:
        time.sleep(0.1)
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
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
        "updated_at": item.get("updated_at"),
        "comments": item.get("comments", 0),
    }


DETAIL_FIELDS = ("additions", "deletions", "files", "commits", "review_comments",
                 "pull_review_comments", "merge_commit")


def collect_merged(refresh=True, warn=None, jobs=None, previous=None):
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
                    "commits": None, "review_comments": None,
                    "pull_review_comments": None, "merge_commit": None})
        old = previous.get((repo, number))
        # GitHub bumps updated_at on every comment, edit, or commit. When it
        # and merged_at are unchanged, the saved detail is still true.
        if (old and old.get("updated_at") and old.get("updated_at") == row.get("updated_at")
                and old.get("merged_at") == row["merged_at"]
                and all(old.get(key) is not None for key in ("additions", "deletions", "files"))):
            row.update({key: old.get(key) for key in DETAIL_FIELDS})
            return row, None
        try:
            pr = api(f"https://api.github.com/repos/{repo}/pulls/{number}", refresh)
        except Exception as e:  # keep the row, report the gap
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
            "pull_review_comments": pr.get("review_comments"),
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


def collect_closed(refresh=True, warn=None):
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


def is_bot_user(user):
    login = ((user or {}).get("login") or "").lower()
    return ((user or {}).get("type") == "Bot" or login.endswith("[bot]")
            or login in {"coderabbitai", "github-actions", "dependabot", "stale", "codecov",
                         "claassistant"})


def is_bot_comment(comment):
    if is_bot_user(comment.get("user") or comment.get("actor") or {}):
        return True
    body = (comment.get("body") or "").lower()
    return "coderabbit-ai-generated" in body or "<!-- this is an auto-generated comment" in body


def clean_text(value, limit=180):
    """Plain text from a comment body, shortened for a quote."""
    text = re.sub(r"<!--.*?-->", " ", value or "", flags=re.S)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"(?m)^\s*(?:>+|#{1,6}|[-+*])\s*", "", text)
    text = re.sub(r"[*_`]+", "", text)
    text = " ".join(text.split())
    if limit and len(text) > limit:
        text = text[:limit - 3].rstrip() + "..."
    return text


def close_hours_apart(created_at, closed_at):
    created, closed = parse_time(created_at), parse_time(closed_at)
    if not created or not closed:
        return False
    return abs((created - closed).total_seconds()) <= 24 * 3600


def closed_reason(key, closer, author_closed, detail, quote, url, pr_url):
    info = CLOSED_REASONS[key]
    return {
        "closed_by": closer or None,
        "closed_by_you": author_closed,
        "close_reason": key,
        "reason_label": info["label"],
        "reason_detail": detail,
        "reason_quote": quote,
        "reason_url": url or pr_url,
        "revive": info["revive"],
        "next_step": info["next_step"],
    }


def apply_closed_overrides(rows):
    """Apply config.json closed_overrides to closed rows in place."""
    for row in rows:
        override = CLOSED_OVERRIDES.get((row.get("repo"), row.get("number")))
        if not override:
            continue
        key = override.get("reason")
        if key:
            info = CLOSED_REASONS[key]
            row["close_reason"] = key
            row["reason_label"] = info["label"]
            row["revive"] = info["revive"]
            row["next_step"] = info["next_step"]
        if override.get("next_step"):
            row["next_step"] = override["next_step"]


def classify_closed(row, comments=None, reviews=None, events=None, author=None):
    """Explain one closed pull request from its comments, reviews, and close event."""
    author = author or AUTHOR
    pr_url = row.get("url")
    closed_at = row.get("closed_at")
    events = sorted(events or [], key=lambda event: event.get("created_at") or "")
    closed_events = [event for event in events if event.get("event") == "closed"]
    closer_user = {}
    if closed_events:
        last = closed_events[-1]
        closer_user = last.get("actor") or last.get("user") or {}
    closer = closer_user.get("login") or ""
    author_closed = bool(closer) and closer.lower() == author.lower()
    bot_closed = bool(closer) and is_bot_user(closer_user)

    messages = []
    for comment in comments or []:
        if is_bot_comment(comment):
            continue
        user = comment.get("user") or comment.get("actor") or {}
        full = clean_text(comment.get("body"), limit=4000)
        if not full:
            continue
        messages.append({
            "login": user.get("login") or "", "body": full, "text": full.lower(),
            "quote": clean_text(full, limit=180), "created_at": comment.get("created_at") or "",
            "url": comment.get("html_url") or pr_url, "kind": "comment", "state": "",
        })
    for review in reviews or []:
        user = review.get("user") or {}
        if is_bot_user(user):
            continue
        full = clean_text(review.get("body"), limit=4000)
        state = (review.get("state") or "").upper()
        if not full and state != "CHANGES_REQUESTED":
            continue
        text = full.lower()
        if state == "CHANGES_REQUESTED":
            text += " changes requested"
        messages.append({
            "login": user.get("login") or "", "body": full or "Changes requested.",
            "text": text, "quote": clean_text(full, limit=180) or "Changes requested.",
            "created_at": review.get("submitted_at") or "",
            "url": review.get("html_url") or pr_url, "kind": "review", "state": state,
        })
    messages.sort(key=lambda message: message["created_at"])

    def matched_reason(message):
        for key, patterns in REASON_PATTERNS:
            if any(pattern.search(message["text"]) for pattern in patterns):
                return key
        if message["state"] == "CHANGES_REQUESTED":
            return "needs_changes"
        if (message["login"].lower() != author.lower()
                and message["body"].rstrip().endswith("?") and len(message["body"]) <= 500):
            return "needs_info"
        return None

    def detail_for(message):
        who = f"@{message['login']}" if message["login"] else "A reviewer"
        if message["kind"] == "review" and message["state"] == "CHANGES_REQUESTED":
            if not message["body"] or message["body"] == "Changes requested.":
                return f"{who} requested changes."
            return f'{who} requested changes: "{message["quote"]}"'
        if message["quote"]:
            return f'{who}: "{message["quote"]}"'
        return f"Closed by {who}."

    for message in reversed(messages):
        key = matched_reason(message)
        if key:
            return closed_reason(key, closer, author_closed, detail_for(message),
                                 message["quote"], message["url"], pr_url)

    if bot_closed:
        return closed_reason("automatic", closer, author_closed,
                             f"Closed by @{closer}.", "", pr_url, pr_url)
    if author_closed:
        near = [message for message in messages
                if message["login"].lower() == author.lower()
                and close_hours_apart(message["created_at"], closed_at)]
        if near:
            message = near[-1]
            return closed_reason("closed_by_you", closer, True, detail_for(message),
                                 message["quote"], message["url"], pr_url)
        return closed_reason("closed_by_you", closer, True,
                             f"Closed by @{closer} without a closing comment.", "", pr_url, pr_url)

    near_closer = [message for message in messages
                   if closer and message["login"].lower() == closer.lower()
                   and close_hours_apart(message["created_at"], closed_at)]
    if near_closer:
        message = near_closer[-1]
        return closed_reason("unclear", closer, False, detail_for(message),
                             message["quote"], message["url"], pr_url)
    detail = f"Closed by @{closer} without a closing comment." if closer else "No closing comment was found."
    return closed_reason("unclear", closer, False, detail, "", pr_url, pr_url)


def collect_closed_details(rows, refresh=True, warn=None, jobs=None, previous=None):
    """Add a reason and next step to each closed pull request.

    Returns (complete, threads). threads maps (repo, number) to the issue
    comments found in the timeline, so the attention check can reuse them.
    A failed read keeps the last good reason when one exists and warns.
    """
    warn = warn or (lambda message: None)
    jobs = max(1, jobs or JOBS)
    previous = previous or {}

    def detail(row):
        repo, number = row["repo"], row["number"]
        old = previous.get((repo, number))
        # Same rule as merged details: an unchanged updated_at and closed_at
        # mean the timeline and reviews cannot have changed the reason.
        if (old and old.get("close_reason") and old.get("updated_at")
                and old.get("updated_at") == row.get("updated_at")
                and old.get("closed_at") == row.get("closed_at")):
            row.update({key: old.get(key) for key in CLOSED_REASON_FIELDS})
            return "cached", [], None
        try:
            events = get_all(f"https://api.github.com/repos/{repo}/issues/{number}/timeline", refresh)
            reviews = get_all(f"https://api.github.com/repos/{repo}/pulls/{number}/reviews", refresh)
        except Exception as e:
            if old and old.get("close_reason"):
                row.update({key: old.get(key) for key in CLOSED_REASON_FIELDS})
                return "kept", [], f"{repo}#{number}: {e} (kept the last reason)"
            return "failed", [], f"{repo}#{number}: {e}"
        comments = []
        for event in events:
            if event.get("event") == "commented" and event.get("body") is not None:
                comments.append({
                    "id": event.get("id"),
                    "user": event.get("user") or event.get("actor") or {},
                    "body": event.get("body") or "",
                    "created_at": event.get("created_at"),
                    "html_url": event.get("html_url"),
                })
        row.update(classify_closed(row, comments, reviews, events))
        return "ok", comments, None

    if rows:
        with ThreadPoolExecutor(max_workers=min(jobs, len(rows))) as pool:
            results = list(pool.map(detail, rows))
    else:
        results = []
    threads, failures, kept = {}, [], []
    for row, (status, comments, message) in zip(rows, results):
        if status == "ok":
            threads[(row["repo"], row["number"])] = comments
        elif status == "kept":
            kept.append(message)
        elif status == "cached":
            continue
        else:
            failures.append(message)
    for failure in failures[:5]:
        warn(f"closed: {failure}")
    if len(failures) > 5:
        warn(f"closed: {len(failures) - 5} more lookups failed")
    for note in kept[:5]:
        warn(f"closed: {note}")
    if len(kept) > 5:
        warn(f"closed: {len(kept) - 5} more kept old reasons")
    apply_closed_overrides(rows)
    return not failures, threads


SHORT_ACK_VOCAB = frozenset("""
thanks thank you thx ty many big huge a an the lot so much very again for your yours this that these those
fix fixed fixes fixing review reviewed reviews help helped helpful work update updated updates change changes
changed pr patch code lgtm looks look good great nice awesome perfect cool amazing appreciate appreciated
appreciation quick fast promptly patience understanding support info details information feedback response reply
time contribution contributions effort efforts and all cheers ship it to me my from is was are were best
detailed thorough kind clear explanation clarification consideration
""".split())
SHORT_ACK_TRIGGERS = ("thanks", "thank", "thx", "ty", "lgtm")
QUESTION_OPENER = re.compile(
    r"^(?:any (?:update|news|progress|thoughts|chance)\b"
    r"|(?:can|could|would|will) you\b"
    r"|(?:what|why|how|when|where|who|which)\b"
    r"|(?:is|are|was|were|do|does|did|should) (?:you|we|i|this|that|it|there|the|any)\b"
    r"|have you\b|has (?:this|it|anyone)\b)",
    re.I,
)


def plain_comment(body):
    """Comment text without quoted lines, code, or markup noise."""
    lines = [line for line in (body or "").splitlines()
             if not line.lstrip().startswith(">")]
    return " ".join(clean_text("\n".join(lines), limit=0).split())


def short_ack(body):
    """True for a short thanks or LGTM reply that needs no answer."""
    text = re.sub(r"https?://\S+", " ", plain_comment(body).lower())
    if not text or "?" in text or "？" in text or len(text) > 80:
        return False
    words = re.findall(r"[a-z0-9']+", text)
    if not words or len(words) > 8:
        return False
    normalized = " ".join(words)
    if (not any(word in words for word in SHORT_ACK_TRIGGERS)
            and "looks good" not in normalized and "ship it" not in normalized):
        return False
    return all(word in SHORT_ACK_VOCAB for word in words)


def mentions_author(body, author):
    if not author:
        return False
    text = plain_comment(body)
    return bool(re.search(r"(?<![\w-])@" + re.escape(author) + r"(?![\w-])", text, re.I))


def asks_question(body):
    text = re.sub(r"https?://\S+", " ", plain_comment(body)).strip()
    if "?" in text or "？" in text:
        return True
    return bool(QUESTION_OPENER.match(text))


def _stamp(value):
    return parse_time(value) if value else None


def _stamp_or_epoch(value):
    return _stamp(value) or datetime(1970, 1, 1, tzinfo=timezone.utc)


def _login(node):
    return (((node or {}).get("author") or {}).get("login") or "").strip()


def _is_bot_author(author):
    author = author or {}
    return (author.get("__typename") == "Bot"
            or is_bot_user({"login": author.get("login") or "",
                            "type": "Bot" if author.get("__typename") == "Bot" else "User"}))


def bot_needs_reply(author, body):
    """True when a bot comment asks the author for something.

    Bot summaries, progress notes, and auto-replies are ignored unless they
    mention the author, ask a question, or ask for a signature.
    """
    text = clean_text(body, limit=0)
    low = text.lower()
    if not low or any(noise in low for noise in BOT_NOISE):
        return False
    if mentions_author(text, author) or asks_question(body):
        return True
    return any(phrase in low for phrase in ("please sign", "haven't signed",
                                            "have not signed", "action required"))


def short_check(name, limit=44):
    """A check name short enough for one queue row."""
    text = " ".join(str(name or "").split())
    if "(" in text:
        head = text.split("(", 1)[0].strip()
        if head:
            text = head
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return text or "check"


def comment_signal(comment, author, pr_url):
    """One waiting signal from a comment, or None when it needs no answer."""
    who = comment.get("author") or {}
    login = (who.get("login") or "").strip()
    when = comment.get("createdAt")
    body = comment.get("body") or ""
    if not login or login.lower() == author.lower() or not when:
        return None
    if _is_bot_author(who):
        if not bot_needs_reply(author, body):
            return None
    elif short_ack(body) or not plain_comment(body):
        return None
    return {
        "kind": "comment",
        "when": when,
        "login": login,
        "body": body,
        "excerpt": clean_text(body, limit=160),
        "url": comment.get("url") or pr_url,
    }


def failing_checks(pr, updated_at, pr_url):
    """Failed check runs and commit statuses on the pull request's head commit."""
    rollup = pr.get("statusCheckRollup") or {}
    found = {}
    for check in ((rollup.get("contexts") or {}).get("nodes") or []):
        if not isinstance(check, dict):
            continue
        if check.get("__typename") == "StatusContext":
            if (check.get("state") or "").upper() not in ("FAILURE", "ERROR"):
                continue
            name = short_check(check.get("context"))
            when = updated_at
            link = check.get("targetUrl") or pr_url
        else:
            if (check.get("conclusion") or "").upper() not in (
                    "FAILURE", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"):
                continue
            name = short_check(check.get("name"))
            when = check.get("completedAt") or updated_at
            link = check.get("detailsUrl") or pr_url
        key = name.lower()
        if key not in found or _stamp_or_epoch(when) > _stamp_or_epoch(found[key]["when"]):
            found[key] = {"name": name, "when": when, "url": link}
    return sorted(found.values(), key=lambda item: _stamp_or_epoch(item["when"]), reverse=True)


def waiting_for_pr(pr, author, now):
    """Build the queue row, comment alert, open alert, and stale mark for one PR.

    Returns (waiting, comment_alert, open_alert, stale). Only open pull requests
    count, so a merged or closed pull request can never stay in the queue. An
    answer by the author after a comment, review, or change request clears it.
    A stale open pull request shows when it has no newer item that needs action.
    """
    if not isinstance(pr, dict):
        return None, None, None, None
    repo = ((pr.get("repository") or {}).get("nameWithOwner") or "").strip()
    number = pr.get("number")
    state = (pr.get("state") or "OPEN").upper()
    if not repo or number is None or state != "OPEN" or pr.get("merged"):
        return None, None, None, None
    title = pr.get("title") or ""
    url = pr.get("url") or f"https://github.com/{repo}/pull/{number}"
    created_at = pr.get("createdAt") or ""
    updated_at = pr.get("updatedAt") or created_at
    comments = ((pr.get("comments") or {}).get("nodes") or [])
    reviews = ((pr.get("reviews") or {}).get("nodes") or [])
    threads = ((pr.get("reviewThreads") or {}).get("nodes") or [])

    mine = []
    for commit in ((pr.get("commits") or {}).get("nodes") or []):
        stamp = (commit.get("commit") or {}).get("committedDate")
        if stamp:
            mine.append(_stamp_or_epoch(stamp))
    for comment in comments:
        if _login(comment).lower() == author.lower() and comment.get("createdAt"):
            mine.append(_stamp_or_epoch(comment.get("createdAt")))
    for review in reviews:
        if _login(review).lower() == author.lower() and review.get("submittedAt"):
            mine.append(_stamp_or_epoch(review.get("submittedAt")))
    for thread in threads:
        for comment in ((thread.get("comments") or {}).get("nodes") or []):
            if _login(comment).lower() == author.lower() and comment.get("createdAt"):
                mine.append(_stamp_or_epoch(comment.get("createdAt")))
    last_mine = max(mine) if mine else _stamp_or_epoch("")

    signals = []
    for comment in comments:
        signal = comment_signal(comment, author, url)
        if signal and _stamp_or_epoch(signal["when"]) > last_mine:
            signals.append(signal)
    for thread in threads:
        if not isinstance(thread, dict) or thread.get("isResolved") or thread.get("isOutdated"):
            continue
        latest = None
        for comment in ((thread.get("comments") or {}).get("nodes") or []):
            signal = comment_signal(comment, author, url)
            if not signal or _stamp_or_epoch(signal["when"]) <= last_mine:
                continue
            if latest is None or _stamp_or_epoch(signal["when"]) > _stamp_or_epoch(latest["when"]):
                latest = signal
        if latest:
            signals.append(latest)

    decisions = {}
    for review in reviews:
        login = _login(review)
        decision = (review.get("state") or "").upper()
        when = review.get("submittedAt")
        if (not login or login.lower() == author.lower() or not when
                or decision not in ("CHANGES_REQUESTED", "APPROVED", "DISMISSED")):
            continue
        old = decisions.get(login.lower())
        if old is None or _stamp_or_epoch(when) > _stamp_or_epoch(old["when"]):
            decisions[login.lower()] = {"login": login, "decision": decision,
                                        "when": when, "body": review.get("body") or ""}
    for item in decisions.values():
        if item["decision"] == "CHANGES_REQUESTED" and _stamp_or_epoch(item["when"]) > last_mine:
            signals.append({"kind": "changes_requested", "when": item["when"],
                            "login": item["login"], "body": item["body"],
                            "excerpt": clean_text(item["body"], limit=160)
                                       or "Changes requested.",
                            "url": url})

    failed = failing_checks(pr, updated_at, url)
    if failed:
        names = [check["name"] for check in failed]
        action = (f"Fix failing check: {names[0]}" if len(names) == 1
                  else f"Fix {len(names)} failing checks")
        shown = ", ".join(names[:3]) + (f" +{len(names) - 3} more" if len(names) > 3 else "")
        signals.append({"kind": "check_failed", "when": failed[0]["when"],
                        "login": "", "body": "", "excerpt": shown,
                        "url": url, "detail_url": failed[0]["url"],
                        "action": action, "waiting_on": "CI"})

    updated = _stamp(updated_at)
    days = round(max(0.0, (now - updated).total_seconds() / 86400), 1) if updated else 0.0
    is_stale = days >= STALE_DAYS
    if not signals and is_stale:
        draft = bool(pr.get("isDraft"))
        signals.append({
            "kind": "stale", "when": updated_at, "login": "", "body": "",
            "excerpt": (f"Draft, no activity for {int(days + 0.5)} days." if draft
                        else f"No activity for {int(days + 0.5)} days."),
            "url": url,
            "action": ("Update or close this draft" if draft
                       else "Nudge reviewer or update the PR"),
            "waiting_on": "Maintainer review",
        })

    comment_alert = None
    comment_signals = [signal for signal in signals if signal["kind"] == "comment"]
    if comment_signals:
        top_comment = max(comment_signals, key=lambda signal: _stamp_or_epoch(signal["when"]))
        excerpt = top_comment["excerpt"]
        detail = f"@{top_comment['login']} commented on {repo}#{number}"
        detail += f': "{excerpt}"' if excerpt else "."
        comment_alert = {
            "id": (f"comment:{repo}#{number}:{top_comment['login']}:"
                   f"{top_comment['when']}"),
            "kind": "comment",
            "title": "Comment needs a review",
            "detail": detail,
            "repo": repo,
            "number": number,
            "author": top_comment["login"],
            "created_at": top_comment["when"],
            "url": top_comment["url"],
        }

    waiting = None
    if signals:
        top = sorted(signals, key=lambda signal: (
            WAITING_ORDER.get(signal["kind"], 9),
            -_stamp_or_epoch(signal["when"]).timestamp()))[0]
        kind = top["kind"]
        if kind == "comment":
            action = f"Reply to @{top['login']}"
            waiting_on = f"@{top['login']}"
        elif kind == "changes_requested":
            action = f"Address changes from @{top['login']}"
            waiting_on = f"@{top['login']}"
        else:
            action = top["action"]
            waiting_on = top["waiting_on"]
        waiting = {
            "id": f"wait:{repo}#{number}",
            "kind": kind,
            "repo": repo,
            "number": number,
            "title": title,
            "url": top["url"] or url,
            "waiting_on": waiting_on,
            "action": action,
            "detail": top["excerpt"],
            "created_at": top["when"],
            "updated_at": updated_at,
            "stale": is_stale,
        }
        if top.get("detail_url"):
            waiting["detail_url"] = top["detail_url"]
        if is_stale:
            waiting["days_inactive"] = days

    opened = created_at[:10]
    open_alert = {
        "id": f"open:{repo}#{number}",
        "kind": "open_pr",
        "title": "Open pull request",
        "detail": f"{repo}#{number} is open and waits for review"
                  + (f" (opened {opened})." if opened else "."),
        "repo": repo,
        "number": number,
        "created_at": created_at,
        "updated_at": updated_at,
        "url": url,
    }
    # A stale mark is only its own wait when nothing newer needs action, so the
    # stale list matches the rows whose waiting kind is stale.
    stale_item = None
    if waiting and waiting["kind"] == "stale":
        who = waiting.get("waiting_on", "Maintainer review")
        open_alert.update({"stale": True, "days_inactive": days, "waiting_on": who})
        stale_item = {
            "kind": "pr", "repo": repo, "number": number, "title": title, "url": url,
            "days_inactive": days, "waiting_on": who,
            "reason": f"no activity for {int(days + 0.5)} days",
        }
    return waiting, comment_alert, open_alert, stale_item


def graphql(query, variables=None, attempts=3):
    """POST one GraphQL query. Retry a short server error."""
    if not TOKEN:
        raise RuntimeError("GITHUB_TOKEN is not set")
    body = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    headers = {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json",
               "Accept": "application/json", "User-Agent": "merge-tracker"}
    last = None
    for attempt in range(attempts):
        request = urllib.request.Request(GRAPHQL_URL, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="ignore")
            if error.code in (502, 503, 504) and attempt + 1 < attempts:
                time.sleep(1.5 * (attempt + 1))
                continue
            if error.code in (403, 429) and "rate limit" in detail.lower():
                raise RuntimeError("rate limit reached") from error
            raise RuntimeError(f"GitHub GraphQL error {error.code}: {detail[:160]}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            last = error
            if attempt + 1 < attempts:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise RuntimeError(f"GitHub GraphQL error: {error}") from error
        errors = data.get("errors") or []
        if errors:
            messages = [str(item.get("message") if isinstance(item, dict) else item)
                        for item in errors]
            raise RuntimeError("GitHub GraphQL error: " + "; ".join(messages[:3]))
        return data.get("data") or {}
    raise RuntimeError(f"GitHub GraphQL error: {last}")


def fetch_open_prs(warn=None):
    """Every open pull request by AUTHOR, fresh from GitHub. Returns (nodes, total, complete)."""
    warn = warn or (lambda message: None)
    if not TOKEN:
        warn("open pull requests: set GITHUB_TOKEN to check reviews, comments, and checks")
        return [], 0, False
    nodes, total, cursor, pages = [], None, None, 0
    try:
        while True:
            data = graphql(OPEN_PRS_QUERY, {"login": AUTHOR, "cursor": cursor})
            user = data.get("user")
            if not user:
                raise RuntimeError(f"GitHub user not found: {AUTHOR}")
            found = user.get("pullRequests") or {}
            total = found.get("totalCount")
            nodes += [node for node in (found.get("nodes") or []) if isinstance(node, dict)]
            pages += 1
            page = found.get("pageInfo") or {}
            if not page.get("hasNextPage") or not page.get("endCursor") or pages >= 10:
                break
            cursor = page.get("endCursor")
    except Exception as error:
        warn(f"open pull requests: {error}")
        return [], 0, False
    seen, unique = set(), []
    for node in nodes:
        repo = (node.get("repository") or {}).get("nameWithOwner") or ""
        if not repo or node.get("number") is None:
            continue
        if (node.get("state") or "OPEN").upper() != "OPEN" or node.get("merged"):
            continue
        key = (repo.lower(), node.get("number"))
        if key not in seen:
            seen.add(key)
            unique.append(node)
    complete = total is not None and len(unique) == total
    if not complete:
        warn(f"open pull requests: read {len(unique)} of {total if total is not None else '?'}")
    return unique, total if total is not None else 0, complete


def collect_review_requests(refresh=True, warn=None):
    """Pull requests that ask for AUTHOR's review. Returns (items, complete)."""
    warn = warn or (lambda message: None)
    found = search(f"review-requested:{AUTHOR}+is:pr+is:open", refresh, warn)
    if found.total is None:
        return [], False
    complete = len(found.rows) >= min(found.total, MAX_SEARCH_RESULTS)
    if not complete:
        warn(f"review requests: read {len(found.rows)} of {found.total}")
    if found.total > MAX_SEARCH_RESULTS:
        warn(f"review requests: GitHub returns only the first {MAX_SEARCH_RESULTS} results")
        complete = False
    items = []
    for item in found.rows:
        row = base_row(item)
        opener = ((item.get("user") or {}).get("login") or "")
        detail = f"{row['repo']}#{row['number']} asks for your review."
        if opener:
            detail += f" Opened by @{opener}."
        items.append({
            "id": f"review:{row['repo']}#{row['number']}",
            "kind": "review_requested",
            "title": "Review requested",
            "detail": detail,
            "repo": row["repo"],
            "number": row["number"],
            "created_at": row["created_at"],
            "url": row["url"],
        })
    return items, complete


def collect_open(refresh=True, warn=None):
    """Open pull request checks: the Waiting on you queue and open PR alerts.

    Returns (waiting, attention, stale, complete). One GraphQL query covers all
    open pull requests, so the queue is fast and current. Attention keeps the
    comment, review request, and open pull request kinds for the bell and
    notifications, limited to open pull requests that are not merged.
    """
    warn = warn or (lambda message: None)
    nodes, _, complete = fetch_open_prs(warn)
    if not complete:
        return [], [], [], False
    now = datetime.now(timezone.utc)
    waiting, comments, opens, stale = [], [], [], []
    for pr in nodes:
        row, comment, open_item, stale_item = waiting_for_pr(pr, AUTHOR, now)
        if row:
            waiting.append(row)
        if comment:
            comments.append(comment)
        if open_item:
            opens.append(open_item)
        if stale_item:
            stale.append(stale_item)
    review_items, review_complete = collect_review_requests(refresh, warn)
    waiting.sort(key=lambda item: (item.get("created_at") or "", item.get("repo") or ""),
                 reverse=True)
    stale.sort(key=lambda item: item.get("days_inactive") or 0, reverse=True)
    attention = comments + review_items + opens
    return waiting, attention, stale, review_complete


def fetch_clone(dest):
    """Fetch the clone's default branch into its local branch."""
    branch = subprocess.run(["git", "-C", str(dest), "symbolic-ref", "--short", "HEAD"],
                            check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()
    subprocess.run(["git", "-C", str(dest), "fetch", "--quiet", "--prune", "origin",
                    f"+refs/heads/{branch}:refs/heads/{branch}"],
                   check=True, capture_output=True, text=True, encoding="utf-8", timeout=300)


def ensure_clone(repo, warn):
    """A bare, blob-less clone in repos/. Returns (path, fresh), or (None, False)."""
    dest = REPOS / repo.replace("/", "__")
    if dest.exists():
        try:
            fetch_clone(dest)
            return dest, True
        except Exception as e:
            warn(f"{repo}: fetch failed ({e}); using the last clone")
            return dest, False
    REPOS.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(["git", "clone", "--quiet", "--bare", "--filter=blob:none",
                        "--single-branch", f"https://github.com/{repo}.git", str(dest)],
                       check=True, capture_output=True, text=True, encoding="utf-8", timeout=300)
    except Exception as e:
        warn(f"{repo}: clone failed: {e}")
        return None, False
    return dest, True


def revert_commits(repo_dir):
    """Commits on the default branch whose message mentions a revert."""
    branch = subprocess.run(["git", "-C", str(repo_dir), "symbolic-ref", "--short", "HEAD"],
                            check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()
    out = subprocess.run(["git", "-C", str(repo_dir), "log", "--format=%H%x1f%cI%x1f%B%x1e",
                          "--regexp-ignore-case", "--grep=Revert", "--grep=Reapply", branch],
                         check=True, capture_output=True, text=True, encoding="utf-8").stdout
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
        return json.loads((HERE / "merges.json").read_text(encoding="utf-8"))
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


def notification_muted(item):
    """True when config.json mutes this item's repo or type."""
    repo = (item.get("repo") or "").lower()
    if repo and repo in (NOTIFICATIONS.get("mute_repos") or set()):
        return True
    return item.get("kind") in (NOTIFICATIONS.get("mute_types") or set())


def build_doc(merged, closed, reverts_complete=True, attention=None,
              attention_complete=True, closed_reasons_complete=True,
              waiting=None, waiting_complete=True, stale=None):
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
    reason_counts = {}
    for row in closed.rows:
        key = row.get("close_reason")
        if key:
            reason_counts[key] = reason_counts.get(key, 0) + 1
    totals["closed_reasons"] = reason_counts
    totals["closed_revivable"] = sum(1 for row in closed.rows
                                      if row.get("revive") in ("yes", "maybe"))
    totals["closed_with_reason"] = sum(1 for row in closed.rows if row.get("reason_quote"))
    totals["closed_reasons_complete"] = closed_reasons_complete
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
    if not totals["closed_reasons_complete"]:
        gaps.append("some closed pull request reasons were not read")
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
    if not closed_reasons_complete:
        add({
            "id": "incomplete:closed",
            "kind": "incomplete",
            "title": "Closed pull request reasons incomplete",
            "detail": "Some closed pull request details did not load. Run the refresh again.",
            "created_at": generated,
        })
    if not waiting_complete:
        add({
            "id": "incomplete:waiting",
            "kind": "incomplete",
            "title": "Waiting-on-you check incomplete",
            "detail": "The open pull request review, comment, or check read did not "
                      "finish. Run the refresh again.",
            "created_at": generated,
        })
    attention_items = [item for item in attention_items if not notification_muted(item)]
    attention_items.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    attention_items.sort(key=lambda item: ATTENTION_ORDER.get(item.get("kind"), 9))
    totals["attention"] = len(attention_items)
    totals["attention_complete"] = attention_complete
    waiting_items = [dict(item) for item in (waiting or [])]
    waiting_items.sort(key=lambda item: (item.get("created_at") or "", item.get("repo") or ""),
                       reverse=True)
    totals["waiting"] = len(waiting_items)
    totals["waiting_complete"] = waiting_complete
    stale_items = [dict(item) for item in (stale or [])]
    if stale_items:
        totals["stale"] = len(stale_items)
    doc = {
        "author": AUTHOR,
        "generated_at": generated,
        "weights": WEIGHTS,
        "reference_points": REF,
        "totals": totals,
        "repos": merged.repos,
        "merges": rows,
        "closed": closed.rows,
        "waiting": waiting_items,
        "attention": attention_items,
        "notification_settings": {
            "badge_open_prs": bool(NOTIFICATIONS.get("badge_open_prs", False)),
        },
        "sync": dict(SYNC),
    }
    if stale_items:
        doc["stale"] = stale_items
    return doc


SITE_MERGE_FIELDS = ("repo", "number", "title", "url", "merged_at", "additions", "deletions",
                     "files", "score", "tier", "reverted")
SITE_CLOSED_FIELDS = ("repo", "number", "title", "url", "closed_at", "close_reason", "revive",
                      "reason_label", "reason_detail", "reason_quote", "reason_url", "next_step")
SITE_WAITING_FIELDS = ("id", "kind", "repo", "number", "title", "url", "waiting_on", "action",
                       "detail", "created_at", "updated_at", "stale", "detail_url")
SITE_ATTENTION_FIELDS = ("id", "kind", "title", "detail", "repo", "number", "created_at", "url")


def site_doc(doc):
    """Only the fields the dashboard reads, so phones download much less."""
    def pick(item, fields):
        return {key: item[key] for key in fields if key in item}
    return {
        "author": doc["author"],
        "generated_at": doc["generated_at"],
        "weights": doc["weights"],
        "totals": doc["totals"],
        "notification_settings": doc["notification_settings"],
        "sync": doc["sync"],
        "merges": [pick(row, SITE_MERGE_FIELDS) for row in doc.get("merges") or []],
        "closed": [pick(row, SITE_CLOSED_FIELDS) for row in doc.get("closed") or []],
        "waiting": [pick(row, SITE_WAITING_FIELDS) for row in doc.get("waiting") or []],
        "attention": [pick(row, SITE_ATTENTION_FIELDS) for row in doc.get("attention") or []],
    }


def write_files(doc):
    text = json.dumps(doc, indent=2) + "\n"
    (HERE / "merges.json").write_text(text, encoding="utf-8", newline="\n")
    site = HERE / "site" / "public"
    site.mkdir(parents=True, exist_ok=True)
    compact = json.dumps(site_doc(doc), separators=(",", ":"), ensure_ascii=False) + "\n"
    (site / "data.json").write_text(compact, encoding="utf-8", newline="\n")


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
    if not totals.get("closed_reasons_complete", True):
        gaps.append("some closed pull request reasons were not read")
    if gaps:
        out += ["**Incomplete:** " + "; ".join(gaps) + ".", ""]

    waiting = doc.get("waiting") or []
    if waiting:
        out += ["## Waiting on you", "",
                f"{len(waiting)} item(s) need you today. Newest first.", ""]
        for item in waiting:
            line = (f"- **{item.get('repo')}#{item.get('number')}** {item.get('title', '')} — "
                    f"{item.get('action', '')} (waiting on {item.get('waiting_on', '')})")
            if item.get("url"):
                line += f" [Open]({item['url']})"
            out.append(line)
        out.append("")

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
            f"{len(closed)} pull requests were closed and never merged. "
            f"{totals.get('closed_with_reason', 0)} quote a public reason; "
            f"{totals.get('closed_revivable', 0)} could get another try.", ""]
    reason_counts = totals.get("closed_reasons") or {}
    if reason_counts:
        order = {key: index for index, key in enumerate(CLOSED_REASON_ORDER)}
        parts = [f"{CLOSED_REASONS.get(key, {}).get('label', key)} ({count})"
                 for key, count in sorted(reason_counts.items(),
                                           key=lambda pair: order.get(pair[0], 99))]
        out += ["Reasons: " + ", ".join(parts) + ".", ""]

    def cell(value):
        return str(value or "").replace("|", "/").replace("\n", " ")

    out += ["| PR | Title | Repo | Closed | Why it closed | Next step |",
            "|---:|---|---|---|---|---|"]
    for r in closed:
        why = (f"{r.get('reason_label') or CLOSED_REASONS['unclear']['label']} — "
               f"{r.get('reason_detail') or 'No closing comment was found.'}")
        if r.get("reason_url"):
            why += f" ([source]({r['reason_url']}))"
        out.append(f"| [#{r['number']}]({r['url']}) | {cell(r['title'])} "
                   f"| `{r['repo']}` | {(r['closed_at'] or '')[:10]} "
                   f"| {cell(why)} | {cell(r.get('next_step') or '')} |")

    reverted = [r for r in rows if r.get("reverted")]
    if reverted:
        out += ["", "## Reverted later", "",
                f"{len(reverted)} merges were reverted on the default branch. They score 0.", "",
                "| PR | Title | Reverted by | When |", "|---:|---|---|---|"]
        for r in reverted:
            mark = r["reverted_by"]
            out.append(f"| [#{r['number']}]({r['url']}) | {r['title'].replace('|', '/')} "
                       f"| [{mark['sha'][:8]}]({mark['url']}) | {(mark['date'] or '')[:10]} |")

    (HERE / "MERGES.md").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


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
    (site / "badge.svg").write_text(badge, encoding="utf-8", newline="\n")
    (site / "card.svg").write_text(card, encoding="utf-8", newline="\n")


NOTIFY_STATE_FILE = "notify_state.json"


def load_notify_state():
    """Read saved notification state, or start a fresh one."""
    path = HERE / NOTIFY_STATE_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"initialized": False, "last_digest": "", "sent": []}
    if not isinstance(raw, dict):
        return {"initialized": False, "last_digest": "", "sent": []}
    sent = raw.get("sent")
    sent = ([value for value in sent if isinstance(value, str)]
            if isinstance(sent, list) else [])
    last_digest = raw.get("last_digest") if isinstance(raw.get("last_digest"), str) else ""
    return {"initialized": raw.get("initialized") is True,
            "last_digest": last_digest, "sent": sent}


def save_notify_state(state):
    """Write the notification state, keeping the most recent 2000 item IDs."""
    sent = list(dict.fromkeys(str(value) for value in state.get("sent") or []))
    payload = {
        "initialized": bool(state.get("initialized")),
        "last_digest": state.get("last_digest") or "",
        "sent": sent[-2000:],
    }
    (HERE / NOTIFY_STATE_FILE).write_text(json.dumps(payload, indent=2) + "\n",
                                         encoding="utf-8", newline="\n")


def load_alert_state():
    """Read saved alert state, or start a fresh one."""
    path = HERE / ALERT_STATE_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"initialized": False, "sent": []}
    if not isinstance(raw, dict):
        return {"initialized": False, "sent": []}
    sent = raw.get("sent")
    sent = [value for value in sent if isinstance(value, str)] if isinstance(sent, list) else []
    return {"initialized": raw.get("initialized") is True, "sent": sent}


def save_alert_state(state):
    """Write the alert state, keeping the most recent 2000 event IDs."""
    sent = list(dict.fromkeys(str(value) for value in state.get("sent") or []))
    payload = {"initialized": bool(state.get("initialized")), "sent": sent[-2000:]}
    (HERE / ALERT_STATE_FILE).write_text(json.dumps(payload, indent=2) + "\n",
                                         encoding="utf-8", newline="\n")


def notification_items(doc):
    """Attention items that go to external messages."""
    chosen = NOTIFICATIONS.get("open_prs") or set()
    hidden = dashboard_hidden()
    items = []
    for item in doc.get("attention") or []:
        if item.get("id") in hidden or notification_muted(item):
            continue
        kind = item.get("kind")
        if kind in ("comment", "review_requested"):
            items.append(item)
        elif kind == "open_pr" and (item.get("repo"), item.get("number")) in chosen:
            items.append(item)
    return items


def format_notification(items, author, generated_at):
    """Plain text for the email digest or webhook message."""
    lines = [f"Merge tracker for {author} — {generated_at[:10]}", ""]
    groups = (
        ("Comments and review requests", [item for item in items
                                           if item.get("kind") in ("comment", "review_requested")]),
        ("Chosen open pull requests", [item for item in items if item.get("kind") == "open_pr"]),
    )
    for heading, group in groups:
        if not group:
            continue
        lines.append(heading + ":")
        for item in group:
            lines.append(f"- {item.get('title', 'Item')}: {item.get('detail', '')}")
            if item.get("url"):
                lines.append(f"  {item['url']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def clip_text(text, limit):
    """Shorten a message to fit a webhook limit."""
    if len(text) <= limit:
        return text
    return text[:max(0, limit - 3)].rstrip() + "..."


def webhook_format_for(url, configured="auto"):
    """Pick a webhook payload shape from the URL or the config value."""
    if configured and configured != "auto":
        return configured
    low = url.lower()
    if "hooks.slack.com" in low or "slack.com/services" in low:
        return "slack"
    if "discord.com/api/webhooks" in low or "discordapp.com/api/webhooks" in low:
        return "discord"
    return "json"


def webhook_payload(fmt, text, items, doc):
    """Build the JSON body for Slack, Discord, or a generic webhook."""
    if fmt == "slack":
        return {"text": clip_text(text, 3900)}
    if fmt == "discord":
        return {"content": clip_text(text, 1900)}
    return {
        "author": doc.get("author"),
        "generated_at": doc.get("generated_at"),
        "count": len(items),
        "text": text,
        "items": items,
    }


def post_webhook(url, payload):
    """POST one JSON body to a webhook URL."""
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "merge-tracker"})
    with urllib.request.urlopen(request, timeout=30) as response:
        response.read()


def send_webhook(doc, items, text):
    """Send new items to the configured webhook. Returns the payload format."""
    url = os.environ.get("NOTIFY_WEBHOOK_URL", "").strip()
    if not url:
        raise RuntimeError("NOTIFY_WEBHOOK_URL is not set")
    fmt = webhook_format_for(url, NOTIFICATIONS.get("webhook_format") or "auto")
    post_webhook(url, webhook_payload(fmt, text, items, doc))
    return fmt


def send_email_digest(subject, body):
    """Send one plain-text digest email through the SMTP settings in the env."""
    host = os.environ.get("NOTIFY_SMTP_HOST", "").strip()
    to = [address.strip() for address in os.environ.get("NOTIFY_EMAIL_TO", "").split(",")
          if address.strip()]
    user = os.environ.get("NOTIFY_SMTP_USER", "").strip()
    sender = os.environ.get("NOTIFY_EMAIL_FROM", "").strip() or user
    if not host or not to or not sender:
        raise RuntimeError("set NOTIFY_SMTP_HOST, NOTIFY_EMAIL_TO, and "
                           "NOTIFY_EMAIL_FROM or NOTIFY_SMTP_USER")
    port_text = os.environ.get("NOTIFY_SMTP_PORT", "587").strip() or "587"
    try:
        port = int(port_text)
    except ValueError as error:
        raise RuntimeError("NOTIFY_SMTP_PORT must be a number") from error
    password = os.environ.get("NOTIFY_SMTP_PASSWORD", "")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = ", ".join(to)
    message.set_content(body)
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30) as server:
            if user:
                server.login(user, password)
            server.send_message(message)
    else:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.ehlo()
            if server.has_extn("starttls"):
                server.starttls()
                server.ehlo()
            if user:
                server.login(user, password)
            server.send_message(message)


ALERT_STATE_FILE = "alert_state.json"
STALE_DATA_HOURS = 24
DASHBOARD_STATE_FIELDS = ("read_at", "snoozed_until", "dismissed_at", "updated_at")


def dashboard_state_path():
    return HERE / (SYNC.get("file") or "notification-state.json")


def clean_dashboard_state(raw):
    """Keep the same shape as the synced state: version 1 plus items."""
    items = {}
    if isinstance(raw, dict) and isinstance(raw.get("items"), dict):
        for key, rec in raw["items"].items():
            if not isinstance(key, str) or not isinstance(rec, dict):
                continue
            clean = {field: rec[field] for field in DASHBOARD_STATE_FIELDS
                     if isinstance(rec.get(field), str) and rec[field]}
            if clean:
                clean.setdefault("updated_at",
                                 datetime.now(timezone.utc).isoformat(timespec="seconds"))
                items[key] = clean
    if len(items) > 1000:
        keep = sorted(items, key=lambda key: items[key].get("updated_at") or "",
                      reverse=True)[:1000]
        items = {key: items[key] for key in keep}
    return {"version": 1, "items": items}


def load_dashboard_state():
    """The file store for dashboard state when sync.store is "file"."""
    if SYNC.get("store") != "file":
        return {"version": 1, "items": {}}
    try:
        raw = json.loads(dashboard_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "items": {}}
    return clean_dashboard_state(raw)


def save_dashboard_state(state):
    """Write the file store, same shape as the GitHub copy. Returns True when saved."""
    if SYNC.get("store") != "file":
        return False
    path = dashboard_state_path()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(clean_dashboard_state(state), indent=2) + "\n",
                   encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return True


def ensure_dashboard_state():
    """Create an empty file store when it is missing; keep existing items."""
    if SYNC.get("store") != "file":
        return
    if not dashboard_state_path().exists():
        save_dashboard_state({"version": 1, "items": {}})


def dashboard_hidden(now=None):
    """Item IDs that the dashboard marks read, dismissed, or snoozed."""
    state = load_dashboard_state()
    now = now or datetime.now(timezone.utc)
    hidden = set()
    for key, rec in state["items"].items():
        if rec.get("read_at") or rec.get("dismissed_at"):
            hidden.add(key)
            continue
        when = parse_time(rec.get("snoozed_until")) if rec.get("snoozed_until") else None
        if when and when > now:
            hidden.add(key)
    return hidden


def alert_settings():
    """Config values first; ALERT_* environment variables fill empty fields."""
    smtp = ALERTS.get("smtp") or {}
    env = os.environ
    to = list(smtp.get("to") or [])
    if not to:
        to = [a.strip() for a in env.get("ALERT_EMAIL_TO", "").split(",") if a.strip()]
    port = smtp.get("port") or 587
    if not smtp.get("port") and env.get("ALERT_SMTP_PORT", "").strip():
        try:
            port = int(env["ALERT_SMTP_PORT"].strip())
        except ValueError:
            port = 587
    return {
        "webhook_url": (ALERTS.get("webhook_url") or env.get("ALERT_WEBHOOK_URL", "")).strip(),
        "smtp": {
            "host": (smtp.get("host") or env.get("ALERT_SMTP_HOST", "")).strip(),
            "port": port,
            "user": (smtp.get("user") or env.get("ALERT_SMTP_USER", "")).strip(),
            "password": smtp.get("password") or env.get("ALERT_SMTP_PASSWORD", ""),
            "from": (smtp.get("from") or env.get("ALERT_EMAIL_FROM", "")).strip(),
            "to": to,
        },
    }


def alert_events(doc, notes=None, previous=None, now=None):
    """Reverted merges and tracker data gaps, one short event each."""
    now = now or datetime.now(timezone.utc)
    hidden = dashboard_hidden(now)
    events, seen = [], set()

    def add(key, kind, text):
        if not key or key in seen or key in hidden:
            return
        seen.add(key)
        events.append({"id": key, "kind": kind, "text": text})

    for item in doc.get("attention") or []:
        if item.get("kind") != "reverted" or notification_muted(item):
            continue
        line = item.get("detail") or item.get("title") or "Merge was reverted"
        if item.get("url"):
            line += " " + item["url"]
        add(item.get("id") or "", "reverted", "Reverted: " + line)
    for row in doc.get("merges") or []:
        if not row.get("reverted"):
            continue
        mark = row.get("reverted_by") or {}
        if not mark.get("url") or not str(mark.get("sha") or "").strip():
            add(f"gap:revert_unlinked:{row.get('repo')}#{row.get('number')}", "gap",
                f"Data gap: {row.get('repo')}#{row.get('number')} is marked reverted, "
                "but there is no linked revert commit. Check the default branch.")
    for note in notes or []:
        text = str(note)
        head, sep, rest = text.partition(": ")
        if not sep:
            continue
        if "#" in head and head.rsplit("#", 1)[1].isdigit():
            repo, number = head.rsplit("#", 1)
            if "404" in rest or "not found" in rest.lower():
                add(f"gap:pr_gone:{repo}#{number}", "gap",
                    f"Data gap: {repo}#{number} disappeared from the API: {rest}")
        else:
            add(f"gap:repo_failed:{head}", "gap",
                f"Data gap: could not fetch {head}: {rest}")
    if previous and (doc.get("totals") or {}).get("search_complete", False):
        current = {(r.get("repo"), r.get("number")) for r in doc.get("merges") or []}
        for repo, number in sorted(previous_rows(previous)):
            if (repo, number) not in current:
                add(f"gap:pr_gone:{repo}#{number}", "gap",
                    f"Data gap: {repo}#{number} was in the last data file, but the "
                    "API search no longer returns it.")
    generated = parse_time(doc.get("generated_at"))
    if generated:
        hours = (now - generated).total_seconds() / 3600
        if hours > STALE_DATA_HOURS:
            add("gap:stale", "gap",
                f"Data gap: the data file is stale ({int(hours)} hours old). Run the refresh again.")
    return events


def send_alert_webhook(url, event):
    """Send one alert event. Slack and Discord get text; other webhooks get JSON."""
    fmt = webhook_format_for(url, NOTIFICATIONS.get("webhook_format") or "auto")
    if fmt == "slack":
        payload = {"text": clip_text(event["text"], 3900)}
    elif fmt == "discord":
        payload = {"content": clip_text(event["text"], 1900)}
    else:
        payload = {"id": event["id"], "kind": event["kind"], "text": event["text"]}
    post_webhook(url, payload)
    return fmt


def deliver_alert_email(smtp, subject, body):
    """Send one plain-text alert email through the SMTP block in the config."""
    host, port = smtp["host"], int(smtp["port"])
    user, password = smtp["user"], smtp["password"]
    sender = smtp["from"] or user
    to = smtp["to"]
    if not host or not to or not sender:
        raise RuntimeError("alerts smtp needs host, to, and from or user")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = ", ".join(to)
    message.set_content(body)
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30) as server:
            if user:
                server.login(user, password)
            server.send_message(message)
    else:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.ehlo()
            if server.has_extn("starttls"):
                server.starttls()
                server.ehlo()
            if user:
                server.login(user, password)
            server.send_message(message)


def send_alerts(doc, notes=None, previous=None, now=None, dry_run=False,
                out=print, warn=None):
    """One short message per reverted merge or tracker data gap.

    Off unless alerts.enabled is true. The first run saves a baseline and sends
    nothing. A dry run prints each message and changes no state. A failed send
    keeps the saved state, so the next run tries again.
    """
    warn = warn or (lambda message: None)
    if not ALERTS.get("enabled"):
        if dry_run:
            out("Alerts dry run: alerts are disabled, nothing would go out.")
            return "dry run: disabled"
        return "disabled"
    settings = alert_settings()
    webhook, smtp = settings["webhook_url"], settings["smtp"]
    mail_ready = bool(smtp["host"] and smtp["to"] and (smtp["from"] or smtp["user"]))
    events = alert_events(doc, notes=notes, previous=previous, now=now)
    if dry_run:
        channels = []
        if webhook:
            channels.append("webhook")
        if mail_ready:
            channels.append("email to " + ", ".join(smtp["to"]))
        label = " + ".join(channels) if channels else "no target set"
        if not events:
            out("Alerts dry run: no events would go out.")
            return "dry run: no events"
        for event in events:
            out(f"Alerts dry run [{label}]: {event['text']}")
        return f"dry run: {len(events)} event(s) would go out"
    if not webhook and not mail_ready:
        warn("alerts: set webhook_url or the smtp block in config.json")
        return "failed; will retry next run"
    state = load_alert_state()
    if not state.get("initialized"):
        ids = [event["id"] for event in events]
        save_alert_state({"initialized": True, "sent": list(dict.fromkeys(ids))})
        return f"saved baseline ({len(ids)} event(s)); no message sent"
    sent = set(state.get("sent") or [])
    new_events = [event for event in events if event["id"] not in sent]
    if not new_events:
        return "no new events"
    try:
        for event in new_events:
            if webhook:
                send_alert_webhook(webhook, event)
            if mail_ready:
                subject = "Merge tracker alert: " + event["text"].split(":")[0]
                deliver_alert_email(smtp, subject, event["text"] + "\n")
    except Exception as error:
        warn(f"alerts: {error}")
        return "failed; will retry next run"
    state = {"initialized": True,
             "sent": list(dict.fromkeys(list(state.get("sent") or []) +
                                        [event["id"] for event in new_events]))}
    save_alert_state(state)
    return f"sent {len(new_events)} alert(s)"


def send_notifications(doc, now=None, warn=None):
    """Send new comments and review requests by daily digest or webhook.

    Returns a short status string. A failed send leaves the saved state alone,
    so the next run tries again. The first run saves a baseline and sends
    nothing for comments and review requests that already exist.
    """
    warn = warn or (lambda message: None)
    mode = NOTIFICATIONS.get("mode", "none")
    if mode == "none":
        return "disabled"
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    state = load_notify_state()
    eligible = notification_items(doc)
    if not state.get("initialized"):
        baseline = [item["id"] for item in eligible
                    if item.get("kind") in ("comment", "review_requested")]
        state = {
            "initialized": True,
            "last_digest": today if mode == "digest" else "",
            "sent": list(dict.fromkeys(list(state.get("sent") or []) + baseline)),
        }
        save_notify_state(state)
        return f"saved baseline ({len(baseline)} existing item(s)); no message sent"
    if mode == "digest" and state.get("last_digest") == today:
        return "skipped; digest already sent today"
    sent = set(state.get("sent") or [])
    new_items = [item for item in eligible if item.get("id") not in sent]
    if not new_items:
        if mode == "digest":
            state["last_digest"] = today
            save_notify_state(state)
        return "no new items"
    text = format_notification(new_items, doc.get("author") or AUTHOR,
                               doc.get("generated_at") or now.isoformat(timespec="seconds"))
    try:
        if mode == "webhook":
            fmt = send_webhook(doc, new_items, text)
            status = f"sent {len(new_items)} item(s) to the {fmt} webhook"
        else:
            subject = (f"Merge tracker daily digest: {len(new_items)} new item(s) "
                       f"for {doc.get('author') or AUTHOR}")
            send_email_digest(subject, text)
            status = f"sent {len(new_items)} item(s) by email digest"
    except Exception as error:
        warn(f"notifications: {error}")
        return "failed; will retry next run"
    state["initialized"] = True
    state["sent"] = list(dict.fromkeys(list(state.get("sent") or []) +
                                       [item["id"] for item in new_items]))
    if mode == "digest":
        state["last_digest"] = today
    save_notify_state(state)
    return status


def main():
    global AUTHOR
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Refresh the merge tracker.")
    parser.add_argument("--refresh", action="store_true",
                        help="fetch fresh from GitHub (always on; kept for compatibility)")
    parser.add_argument("--jobs", type=int, default=JOBS,
                        help=f"parallel requests (default {JOBS})")
    parser.add_argument("--config", type=Path,
                        help="config file (default: contributions/config.json)")
    parser.add_argument("--user", help="GitHub login to track (overrides the config author)")
    parser.add_argument("--timings", action="store_true",
                        help="print the seconds spent in each refresh step")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the alert messages and send nothing")
    args = parser.parse_args()
    steps = []

    def done(name, since):
        steps.append((name, round(time.time() - since, 2)))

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
    step = time.time()
    merged = collect_merged(True, warn=print, jobs=args.jobs,
                            previous=previous_rows(past))
    done("merges", step)
    # A failed read must not replace the last good files with an empty set.
    if not merged.rows or merged.total is None:
        print("Nothing was read, so no output file was changed.")
        return 1

    old_closed, old_closed_total = previous_closed(past)

    # The closed list, the revert check, and the open pull requests do not
    # depend on each other, so they run at the same time.
    def closed_work():
        closed = collect_closed(True, warn=print)
        if closed.total is None or len(closed.rows) < closed.total:
            if not old_closed:
                return closed, None
            print(f"The closed list is short or missing; kept the last {len(old_closed)} rows.")
            closed = Result(old_closed, old_closed_total, closed.pages)
        old_closed_rows = {(r["repo"], r["number"]): r for r in old_closed}
        complete, _ = collect_closed_details(
            closed.rows, refresh=True, warn=print, jobs=args.jobs,
            previous=old_closed_rows)
        return closed, complete

    def revert_work():
        marks, complete = collect_reverts(merged.rows, warn=print, jobs=args.jobs)
        if not complete:
            old = previous_reverts(past)
            if not old and not marks:
                return None, False
            print(f"The revert check did not finish; kept {len(old)} old marks and "
                  f"{len(marks)} new ones.")
            marks = {**old, **marks}
        return marks, complete

    step = time.time()
    with ThreadPoolExecutor(max_workers=3) as pool:
        closed_future = pool.submit(closed_work)
        revert_future = pool.submit(revert_work)
        open_future = pool.submit(collect_open, True, warn=print)
        closed, closed_reasons_complete = closed_future.result()
        marks, reverts_complete = revert_future.result()
        waiting, attention, stale, open_complete = open_future.result()
    done("closed, reverts, open (together)", step)

    if closed_reasons_complete is None:
        print("Nothing was read, so no output file was changed.")
        return 1
    if marks is None:
        print("The revert check did not finish, so no output file was changed.")
        return 1
    apply_reverts(merged.rows, marks)
    if not open_complete:
        print("The open pull request check did not finish, so no output file was changed.")
        return 1
    doc = build_doc(merged, closed, reverts_complete, attention=attention,
                    attention_complete=True,
                    closed_reasons_complete=closed_reasons_complete,
                    waiting=waiting, waiting_complete=True, stale=stale)
    step = time.time()
    write_files(doc)
    write_md(doc)
    write_badges(doc)
    done("write files", step)

    step = time.time()
    ensure_dashboard_state()
    if args.dry_run:
        alert_status = send_alerts(doc, notes=merged.notes, previous=past,
                                   dry_run=True, out=print)
        if (NOTIFICATIONS.get("mode") or "none") != "none":
            print("Notifications: skipped in dry run")
        notification_status = "disabled"
    else:
        notification_status = send_notifications(doc, warn=print)
        alert_status = send_alerts(doc, notes=merged.notes, previous=past, warn=print)
    done("notifications", step)
    if notification_status != "disabled":
        print(f"Notifications: {notification_status}")
    if alert_status != "disabled":
        print(f"Alerts: {alert_status}")

    if args.timings:
        print("Step times (s): " + ", ".join(f"{name} {sec}" for name, sec in steps))
    print(f"{len(merged.rows)} merges (search said {merged.total}, {merged.pages} page(s)), "
          f"{len(closed.rows)} closed without a merge (said {closed.total}), "
          f"{doc['totals']['reverted']} reverted later, {len(merged.repos)} repos, "
          f"{doc['totals']['lines']} lines, {doc['totals']['files']} files, "
          f"{len(doc['waiting'])} waiting on you, {len(doc['attention'])} notifications, "
          f"took {time.time() - started:.1f}s")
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
    if not closed_reasons_complete:
        print("WARNING: one or more closed pull request reason lookups did not finish; "
              "some reasons may be missing.")
    return 0 if core_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
