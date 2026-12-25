# Merge tracker

[![Merged work badge](https://bindles.github.io/merge-tracker/badge.svg)](https://bindles.github.io/merge-tracker/)
[![Refresh merge tracker](https://github.com/Bindles/merge-tracker/actions/workflows/refresh.yml/badge.svg)](https://github.com/Bindles/merge-tracker/actions/workflows/refresh.yml)

[![Merge tracker card](https://bindles.github.io/merge-tracker/card.svg)](https://bindles.github.io/merge-tracker/)

Merge tracker is a record of your open source pull requests. One Python script
reads the GitHub API, scores the pull requests that merged, explains the ones
that closed without a merge, and lists the open ones that wait on you. It writes
a static dashboard, a Markdown map, a badge, and a profile card. There is no
server and no database; all data stays in your repository.

Live demo: <https://bindles.github.io/merge-tracker/>.

The repository has two apps:

- **Web dashboard** in `contributions/`: Python builds `data.json`, and one
  static `index.html` shows it. GitHub Actions refreshes and publishes it.
- **Desktop app** in `gpui-merge-tracker/`: a small Rust + GPUI app that reads
  the same `data.json` and searches the merges. It is also a tutorial. See
  [gpui-merge-tracker/README.md](gpui-merge-tracker/README.md).

## What the dashboard shows

- **Waiting on you** is the first card. It lists open pull requests that need
  one thing from you: an answer to a comment, a change request, a failing
  check, or a nudge when nothing changed for 7 days. Each row shows the repo,
  a type label (Waiting on you, Failing checks, or Stale), the number, title,
  who is waiting, the one thing to do, the age, a Copy link button, and a
  link. The queue has a repo menu, chips for what is waiting, and a search box
  for PR number, title, or repo. If a filter shows no rows, a **Clear
  filters** button resets the menu, the chips, and the search box. Answered
  comments and merged or closed pull requests are hidden.
- **Header summary**: a row of counts under the title: merged pull requests,
  waiting on you, closed without a merge, reverted later, repos, lines changed,
  files touched, and merges in the last 7 days. The waiting count jumps to the
  queue.
- **Merges over time**: a step chart of cumulative merges by date.
- **Where they landed**: repo bars ranked by total score.
- **Biggest merges**: the top five by score.
- **Every merge**: a table with repo chips, a text filter, and sortable
  columns for repo, PR, title, merge date, lines (+/-), files, and score.
- **Closed without merging**: a reason summary, chips per reason, a **Could
  retry** chip, a text filter, and one card per pull request with the reason,
  a quoted source link, and a next step.
- **Show it on your GitHub**: live previews of the badge and the card, with
  copy buttons for their Markdown.
- **Notifications**: a bell with an unread count, an alert bar, and a panel
  with tabs for **Needs action**, **Open PRs**, **All**, and **Hidden**. Each
  item can be marked read, snoozed for 1 day, 3 days, or 1 week, or dismissed
  and restored. Read, snooze, and dismiss state stays in the browser unless
  you turn on sync.
- **Live count**: one public GitHub search on page load warns when GitHub
  reports more merged pull requests than the page was built with.
- **Light and dark mode**: the page follows the system theme on first load; the
  header button switches it and remembers the choice in the browser.
- **Reload and copy summary**: the header has **Reload**, which reads
  `data.json` again and shows **Reloading…** and a short status line (if the
  file cannot be read the page keeps the old rows and says why), and **Copy
  summary**, which copies one plain-text line of totals for a chat or issue.
- **Remembered view**: the page keeps the last queue repo, kind chips, search
  text, merge sort, and closed filters in the browser's `localStorage`
  (`merge-tracker-view`), so a reload or a later visit shows the same view.
- **Shareable queue filters**: the queue filters also live in the URL hash
  (`#wait=check&repo=owner/name&q=text`). A shared link opens with those
  filters, the URL updates as you filter, and **Copy filter link** copies the
  whole link.
- **Incomplete warning**: if a check did not finish, a line near the top says
  which part is incomplete.

## What the scores mean

Each merged pull request gets a score from 0 to 100. The weights are in
`contributions/config.json` and are normalized so they always add up to 1:

| Part | Default | What it reads | Reference value |
| --- | ---: | --- | ---: |
| impact | 40% | lines added plus lines deleted | 600 |
| reach | 25% | stars of the repo | 20,000 |
| scope | 10% | files touched | 12 |
| talk | 10% | issue comments plus review comments | 15 |
| kind | 15% | code 1.0, chore 0.6, docs 0.5 | — |

Each part is scaled with a log curve from 0 to 1 against its reference value,
so the first lines or stars add more than the next thousand. The kind comes
from the title, or from `overrides` in the config. A merge that a later commit
reverted scores 0, so the total only counts work that is still in the default
branch. Tiers are `standout` (55+), `large` (45+), `medium` (35+), `small`
(25+), `tiny`, and `reverted`. A bigger number means a bigger change in a
bigger repo, not a better piece of work.

## Closed pull requests and reasons

Each closed, unmerged pull request gets a reason, a short quote with a source
link, and a next step. The tracker reads the timeline, comments, and reviews,
ignores bot comments, and finds who closed it. The reasons are:
**Duplicate or superseded**, **Already handled**, **Needs a reply or fix**,
**Changes or update needed**, **Not accepted**, **Closed by you**,
**Closed by a bot**, and **No stated reason**. The reason comes from keyword
rules on public text, not from a maintainer's private intent. Read the linked
comment before you act on it. To fix a wrong match, add the pull request key to
`closed_overrides` in `config.json` with a reason and an optional `next_step`.

## Set it up on GitHub

The repository is a template you can copy for your own login.

1. Use this repository as a template, or fork it.
2. Set `author` in `contributions/config.json` to your GitHub login.
3. Enable Actions if GitHub disabled them on the new repository.
4. Open **Settings → Pages** and set **Source** to **GitHub Actions**.
5. Open **Actions → Refresh merge tracker → Run workflow**.
6. Replace the badge and card URLs in `README.md` with your own Pages URL,
   such as `https://your-login.github.io/merge-tracker/`.

No secret is needed for a normal run. The workflow uses the built-in
`GITHUB_TOKEN` for the data refresh and for publishing. Its permissions are in
`.github/workflows/refresh.yml`: `contents: write`, `pages: write`, and
`id-token: write`.

The workflow has three jobs:

- **test** runs `python3 contributions/test_tracker.py` on every push and
  schedule run.
- **refresh** runs on the daily schedule (03:17 UTC) and on a manual run. It
  runs `python3 contributions/refresh.py --refresh`, then commits
  `contributions/merges.json`, `MERGES.md`, and the site files when they
  changed.
- **deploy** publishes `contributions/site/public` with GitHub Pages. A push
  to `main` that changes the site files, the tracker script, the tests, or the
  workflow runs the tests and deploys without a data refresh.

### Optional: outside notifications

`notifications.mode` in `config.json` can send new comments and review
requests outside the dashboard. `none` is the default, `digest` sends one
email at most once per UTC day, and `webhook` sends one message per refresh
when new items exist. Add these secrets under **Settings → Secrets and
variables → Actions** only if you use them:

| Secret | Use |
| --- | --- |
| `NOTIFY_WEBHOOK_URL` | Webhook URL for `webhook` mode. Slack and Discord URLs are detected. |
| `NOTIFY_EMAIL_TO` | Recipient address, or a comma-separated list, for `digest` mode. |
| `NOTIFY_EMAIL_FROM` | Sender address; defaults to `NOTIFY_SMTP_USER`. |
| `NOTIFY_SMTP_HOST` | SMTP server host for `digest` mode. |
| `NOTIFY_SMTP_PORT` | SMTP port; defaults to `587`. Port `465` uses SSL. |
| `NOTIFY_SMTP_USER` | SMTP login; leave empty for a relay without login. |
| `NOTIFY_SMTP_PASSWORD` | SMTP password or app password. |

The first run with a mode other than `none` saves a baseline and sends nothing.
Later runs send only new items. `notifications.open_prs` lists chosen open pull
requests (`owner/repo#123`) to include; other open pull requests stay out.
`mute_repos` and `mute_types` remove matching items from the dashboard list and
from external messages. A failed send warns, keeps the saved state, and retries
on the next run. Sent IDs are saved in `contributions/notify_state.json`.

### Optional: alerts for reverts and data gaps

`alerts.enabled` in `config.json` sends one short message for each reverted
merge and each tracker data gap. It is off by default. Each event goes to the
webhook URL and to the SMTP block when they are set. A data gap is one of:

- a pull request that disappeared from the API (a 404, or a row that the fresh
  search no longer returns)
- a repo that fails to fetch
- a merge marked reverted with no linked revert commit
- a stale data file (built more than 24 hours ago)

```json
"alerts": {
  "enabled": false,
  "webhook_url": "",
  "smtp": {
    "host": "", "port": 587, "user": "", "password": "",
    "from": "", "to": []
  }
}
```

Put a real webhook URL or SMTP details in your own config file and keep it
out of git; in GitHub Actions you can use the `ALERT_WEBHOOK_URL`,
`ALERT_SMTP_HOST`, `ALERT_SMTP_PORT`, `ALERT_SMTP_USER`, `ALERT_SMTP_PASSWORD`,
`ALERT_EMAIL_FROM`, and `ALERT_EMAIL_TO` secrets instead, and they fill empty
fields. The first run saves a baseline and sends nothing. Later runs send one
message per new event and save the IDs in `contributions/alert_state.json`.
Run `python3 contributions/refresh.py --dry-run` to print each message that
would go out and send nothing (the data files still update).

### Optional: sync read, snooze, and dismiss across browsers

By default that state stays in one browser. To share it between a phone and a
desktop, the page writes `notification-state.json` to a separate
`notification-state` branch with the GitHub Contents API.

1. On GitHub, make a fine-grained personal access token for your tracker
   repository with **Contents: Read and write** access. Nothing else is needed.
2. Open the notification panel, select **Sync…**, paste the token, and select
   **Save and sync**.
3. Do the same on each browser or device.

**Without a GitHub token (file store).** Set `sync.store` to `"file"` and leave
`sync.repo` empty. The state then lives in a plain JSON file,
`contributions/notification-state.json` next to `notify_state.json`, with the
same shape (`{"version": 1, "items": {...}}`). In the notification panel,
**Sync…** shows **Save state file** and **Load state file**: save the file and
keep it in the `contributions` folder, or load one to bring state back on a
new browser. The tracker creates the file when it is missing and reads it, so
items marked read, snoozed, or dismissed are left out of external messages. No
token is needed.

The token stays in that browser's `localStorage`. It is never committed, sent
to the site owner, or written to the state file; the page sends it only to
`api.github.com`. Sync runs on load, after each action, every 30 seconds while
the page is visible, and when the tab regains focus. Local and remote state
merge per item by the latest `updated_at`. **Stop syncing** removes the token
from that browser. `config.json` sets the `sync` repo, branch, and path; an
empty repo uses `GITHUB_REPOSITORY` in the workflow.

## Run it locally

You need Python 3.10 or newer and git. A GitHub token is required in practice:
the waiting check needs it, and without it GitHub allows only 60 API requests
an hour while a full refresh sends hundreds. With `gh`, get one with
`gh auth token`.

```sh
cd contributions
GITHUB_TOKEN=... python3 refresh.py
# or: GITHUB_TOKEN=$(gh auth token) python3 refresh.py
```

Options:

- `--user your-login` tracks another login without editing the config.
- `--config path.json` reads another config file.
- `--jobs N` sets parallel requests (default 8).
- `--timings` prints the seconds spent in each refresh step.
- `--refresh` is kept for old scripts and does the same as a normal run.

Serve the dashboard locally:

```sh
python3 -m http.server 8000 --directory contributions/site/public
```

Then open <http://localhost:8000>.

### What one refresh does

1. Search every merged pull request by the author, then read each pull request
   for lines, files, commits, and comments. Read each repo for stars, language,
   and forks.
2. Search every closed, unmerged pull request, then read its timeline and
   reviews to find the close reason.
3. Clone or fetch each repo once into `contributions/repos/` and read the
   default branch log for revert and reapply commits.
4. One GraphQL query reads every open pull request with comments, reviews,
   review threads, commits, and checks. One search reads review requests. This
   builds the Waiting on you queue and the open pull request alerts.
5. Write `merges.json`, `MERGES.md`, `data.json`, `badge.svg`, and `card.svg`,
   then send notifications if a mode is on.

Every run reads fresh from GitHub. The local `cache/` folder is only a record
and is never read. Saved values are reused only when GitHub says the pull
request did not change: if a merged pull request's `updated_at` and
`merged_at` match the saved row, its detail request is skipped; the same holds
for a closed pull request's reason when `updated_at` and `closed_at` match.
Any comment, review, edit, or commit changes `updated_at`, so the row is read
again. A total failure stops the run without changing files. A partial read
keeps the last good rows, marks the list incomplete, and exits with a non-zero
code.

## Speed

Measured on 2026-12-24 with the real `Bindles` account (183 merged, 92 closed,
20 waiting) on a Linux workstation, one warm run after another:

| Step | Calls | JSON | Time |
| --- | ---: | ---: | ---: |
| before: full fresh run | 392 | 7.2 MB | 47.2 s |
| after: same full read (new code, first run) | 392 | 7.2 MB | 29.5 s |
| after: steady run (unchanged rows reused) | 25 | 1.4 MB | 12.7 s |

The gains come from one kept-open HTTPS connection per thread instead of a new
handshake per request, running the closed list, revert check, and open pull
request read at the same time, and skipping detail reads for unchanged rows.

The dashboard data file got smaller too. `data.json` holds only the fields the
page reads, in compact JSON: 299,551 bytes before, 156,251 bytes after (48%
smaller). On this fast local setup, headless Chrome took the same time to draw
the full page before and after (median 182.8 ms and 182.6 ms, five runs each),
so the gain is on the download side, which matters on a phone. Filtering is
already small: queue search about 0.1 to 0.3 ms, merge search about 0.9 ms,
closed search about 0.2 ms. The page is one HTML file with inline CSS and
JavaScript and one data file. The method and numbers are in
[PERFORMANCE.md](PERFORMANCE.md).

## Run the tests and checks

```sh
cd contributions
python3 test_tracker.py      # tracker and site tests, fake API, no network
python3 browser_test.py      # real headless Chrome; needs Chrome or Chromium
python3 bench.py             # speed test for search and detail fetches
```

The tracker tests cover the fake GitHub reads, scoring, reverts, closed
reasons, the waiting queue, notifications, alerts (with a local fake webhook
server and fake SMTP server), the notification-state file store, config
errors, the workflow file, and the site's HTML controls. The browser test opens the real page and checks
the queue repo menu, kind chips, search, Clear filters, shared filter links in
`#wait=...`, Copy filter link, remembered filters and hash after a reload, the
sync conflict retry path with a fake GitHub response, the Reload button states,
Copy summary, the closed list filters, the theme button, the notification
panel, and the missing-data error state with its Try again button, and the file store save/load controls. The
`test` job in the GitHub Actions workflow
runs both `test_tracker.py` and `browser_test.py`; Ubuntu runners include
Chrome, and the browser test takes a few seconds. The benchmark compares the
serial and parallel search paths. The speed tests use no network.

For the desktop app:

```sh
cd gpui-merge-tracker
cargo test                   # 10 tests, no window
cargo run --release -- --bench
```

Read [HOW_IT_WORKS.md](HOW_IT_WORKS.md) for the desktop search rules,
[PERFORMANCE.md](PERFORMANCE.md) for the benchmark method, and
[BLOG.md](BLOG.md) for the search story.

## Make it yours

`contributions/config.json` holds the author, the score weights, the kind
overrides, the closed reason overrides, the notification settings, the alert
settings, and the sync settings. Change a weight and run the script again; the
scores come from the new fetch, because every run reads fresh from GitHub.

```json
{
  "author": "your-login",
  "weights": {"impact": 0.5, "reach": 0.2, "scope": 0.1, "talk": 0.1, "kind": 0.1},
  "overrides": {"owner/repo#123": "docs"},
  "closed_overrides": {
    "owner/repo#456": {
      "reason": "not_accepted",
      "next_step": "Do not reopen. Open an issue instead."
    }
  },
  "notifications": {
    "mode": "none",
    "webhook_format": "auto",
    "open_prs": [],
    "mute_repos": [],
    "mute_types": [],
    "badge_open_prs": false
  },
  "alerts": {
    "enabled": false,
    "webhook_url": "",
    "smtp": {"host": "", "port": 587, "user": "", "password": "", "from": "", "to": []}
  },
  "sync": {
    "repo": "owner/merge-tracker",
    "branch": "notification-state",
    "path": "notification-state.json",
    "store": "branch",
    "file": "notification-state.json"
  }
}
```

To keep several authors, put each one in its own file and pass
`--config alice.json`. The output still goes to `contributions/`; the config
path changes only the inputs.

## Files

| Path | What it is |
| --- | --- |
| `contributions/refresh.py` | fetch, score, revert check, waiting queue, notifications, and writers |
| `contributions/config.json` | author, weights, overrides, notification and sync settings |
| `contributions/merges.json` | full database: merges, closed pull requests, waiting queue, attention, totals |
| `contributions/site/public/data.json` | the same data in compact form, with only the fields the page reads |
| `contributions/MERGES.md` | the same record as a Markdown map |
| `contributions/site/public/` | the dashboard, `data.json`, `badge.svg`, and `card.svg` |
| `contributions/site/manifest.json`, `worker.js` | preview wrapper for a Freebuff preview; GitHub Pages does not use it |
| `contributions/cache/` (ignored) | a record of API responses; the refresh never reads it |
| `contributions/repos/` (ignored) | bare clones used for the revert check |
| `contributions/test_tracker.py` | tracker and site tests with a fake API; no network |
| `contributions/browser_test.py` | headless browser test for the dashboard controls; runs in CI |
| `contributions/bench.py` | speed test for search pages and detail fetches |
| `contributions/alert_state.json` | sent alert IDs, when alerts are on |
| `contributions/notification-state.json` | dashboard state file, when `sync.store` is `file` |
| `LICENSE` | MIT license |
| `TODO.md` | remaining ideas and known gaps |
| `.github/workflows/refresh.yml` | tests, daily refresh, push-to-main Pages deploy, manual run |
| `gpui-merge-tracker/` | the Rust + GPUI desktop app and tutorial |
| `HOW_IT_WORKS.md` | desktop search rules, index, and tests |
| `PERFORMANCE.md` | measured before and after numbers |
| `BLOG.md` | the story of the desktop search speedup |
| `notification-state` branch | shared read, snooze, and dismiss state from the dashboard; separate from `main` |

## Limits and known gaps

- GitHub search returns at most 1000 results for one query. The page says when
  a list is incomplete.
- The waiting check needs `GITHUB_TOKEN`. If the open pull request read or the
  review request search does not finish, the run stops and changes no file, so
  stale queue rows never stay on the page.
- The revert check clones each repo once into `contributions/repos/` and needs
  git, network, and disk space. A new revert is found on the next refresh; the
  page does not watch repositories live.
- Closed reasons and bot comments come from keyword rules over public text.
  Use `closed_overrides` or `notifications.mute_repos` / `mute_types` when a
  rule gets one wrong.
- Sync and notification state are per browser unless you add a token. The
  token stays in `localStorage` of that browser.
- External messages cover new comments and review requests, plus chosen open
  pull requests. Reverted merges and tracker data gaps go out through the
  optional `alerts` block instead; off by default.
- The live count check is one public GitHub search per page load. Shared IPs
  can hit its 10-per-minute limit; the check fails silently then.
- The desktop app is a small tutorial app. It shows the merged list, the
  closed list, and the waiting queue as three tabs, with a fast search,
  arrow-key selection, Enter or a click to open a pull request, a score or
  newest-first sort, Copy summary, and a reverted tag; it does not show
  notifications, sync, or the share cards. It reads `data.json` but ignores the
  extra fields it does not use.

See [TODO.md](TODO.md) for the next ideas.

## License

MIT. See [LICENSE](LICENSE).

## Desktop app

`gpui-merge-tracker/` is a native desktop app built as a step-by-step "make
your first app" tutorial. It reads `data.json` from this repository (or a path
you pass), shows the author and totals, and lists Merged, Closed, and Waiting
rows in tabs with a fast search. Start at
[gpui-merge-tracker/README.md](gpui-merge-tracker/README.md).
