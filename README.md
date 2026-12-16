# Merge tracker

[![Merged work badge](https://bindles.github.io/merge-tracker/badge.svg)](https://bindles.github.io/merge-tracker/)
[![Refresh merge tracker](https://github.com/Bindles/merge-tracker/actions/workflows/refresh.yml/badge.svg)](https://github.com/Bindles/merge-tracker/actions/workflows/refresh.yml)

[![Merge tracker card](https://bindles.github.io/merge-tracker/card.svg)](https://bindles.github.io/merge-tracker/)

A record of your merged pull requests: size, score, the ones that closed
without a merge, and the ones a later commit reverted. Closed pull requests
get a reason, a short quote, and a next step, so you can see what to fix or
what can still be reopened. The dashboard has light and dark mode. It also
shows notifications when a comment needs a reply, a review waits for you, or
another item needs your attention. It can also send new comments and review
requests by a daily email digest or a webhook. One Python script builds the static
dashboard, a live badge, and a profile card. There is no server and no
database, and the data stays in your repository.

Live demo: <https://bindles.github.io/merge-tracker/>.

## Quick start

You need Python 3.10 or newer and git. A GitHub token is optional but useful.

1. Set `"author"` in `contributions/config.json` to your GitHub login, or skip
   this and pass `--user` (or another config file with `--config`).
2. Build the data:

   ```sh
   GITHUB_TOKEN=... python3 contributions/refresh.py
   # or: python3 contributions/refresh.py --user your-login
   ```

3. Serve the dashboard:

   ```sh
   python3 -m http.server 8000 --directory contributions/site/public
   ```

   Then open <http://localhost:8000>. The dashboard follows your system theme
   and has a light/dark button in the header. The build also writes
   `badge.svg` and `card.svg` next to the dashboard.

Without a token GitHub allows 60 API requests an hour and 10 search requests a
minute. A token raises both limits. `--refresh` ignores the cache,
`--jobs 16` uses more parallel requests,
`--user you` tracks another login without editing the config, and
`--config path` reads a different config file.

## What it measures

Each merge gets a score out of 100. The weights are in `config.json`:

| Part | Default | What it reads |
| --- | ---: | --- |
| impact | 40% | lines added plus lines deleted |
| reach | 25% | stars of the repo |
| scope | 10% | files touched |
| talk | 10% | issue and review comments |
| kind | 15% | code scores 1.0, chore 0.6, docs 0.5 |

The script normalizes the weights, so they always add up to 1 and the score
stays within 0–100. A bigger number means a bigger change in a bigger repo,
not a better piece of work. A merge that a later commit reverted scores 0, so
the total only counts work that is still in the default branch.

## Light and dark mode

The dashboard follows your system theme on first load. The button in the
header switches between light and dark. The page remembers your choice in
`localStorage` in your browser. There is no server call and no account.

## Notifications and needs attention

Each refresh builds an `attention` list in `merges.json` and `data.json`. The
dashboard shows a bell with an unread count, an alert bar, and a notification
panel. Each item links to the pull request, comment, or commit.

The panel has three tabs. It opens on **Needs action**, which shows comments
and review requests first, then reverted merges and data checks. **Open PRs**
has its own tab, and each open pull request has a **Low priority** tag. **All**
shows both groups in priority order. The tab counts show how many items are in
each group. Unread counts and **Mark all read** cover every group.

The tracker marks these items:

- **Comment needs a review:** someone else wrote the latest comment on one of
  your pull requests after your last reply. Bot comments and your own comments
  do not count.
- **Review requested:** GitHub reports an open pull request with you as a
  requested reviewer.
- **Open pull request:** one of your pull requests is still open.
- **Merge was reverted:** a later commit reverted one of your merged pull
  requests.
- **Incomplete data or checks:** a read or a notification lookup did not
  finish, so the dashboard marks the gap.

Unread state is local to your browser. **Mark all read** keeps the items in the
list but clears the badge. New items show as unread. A failed notification
check warns and adds an incomplete item; it does not stop the core data
refresh.

### Choose what counts as a notification

`config.json` sets which items count as notifications. To mute a repository,
add its name to `notifications.mute_repos`, for example `"owner/repo"`. To mute
an item type, add it to `notifications.mute_types`. The item types are
`comment`, `review_requested`, `open_pr`, `reverted`, and `incomplete`. A mute
removes matching items from the dashboard notification list and from digest or
webhook messages. The merge and closed lists stay complete.

The bell badge and alert bar leave **open pull requests** out by default. The
**Open PRs** tab still lists them. Set `notifications.badge_open_prs` to `true`
to count open pull requests in the bell badge.

### Outside the dashboard: daily digest or webhook

`config.json` can send new items outside the dashboard. External messages
include new **comment** and **review_requested** items. They do not include
**open pull requests** by default. To include chosen open pull requests, list
their keys in `notifications.open_prs`, for example `"o/r#7"`. Reverted merges
and data checks stay on the dashboard. Muted repositories and item types do not
send.

Set `notifications.mode` to `digest`, `webhook`, or `none`:

- `digest` sends one email at most once per UTC day. Use this setting to get a
  daily digest.
- `webhook` sends one JSON message on each refresh when new items exist. Slack
  and Discord URLs are detected from the URL. Other URLs get a generic JSON
  body with `author`, `generated_at`, `count`, `text`, and `items`. Set
  `notifications.webhook_format` to `auto`, `slack`, `discord`, or `json` to
  choose the body yourself.
- `none` turns external messages off. This is the default.

The tracker saves sent item IDs in `contributions/notify_state.json`. The first
run with a mode other than `none` saves a baseline for existing comments and
review requests and sends no message. Later runs send only new items. Chosen
open pull requests are sent once after you add them. A failed send warns, leaves
the state unchanged, and retries on the next run.

Add these secrets under **Settings → Secrets and variables → Actions**:

| Secret | Use |
| --- | --- |
| `NOTIFY_WEBHOOK_URL` | Webhook URL for `webhook` mode. |
| `NOTIFY_EMAIL_TO` | Recipient address for `digest` mode. |
| `NOTIFY_EMAIL_FROM` | Sender address; defaults to `NOTIFY_SMTP_USER`. |
| `NOTIFY_SMTP_HOST` | SMTP server host for `digest` mode. |
| `NOTIFY_SMTP_PORT` | SMTP port; defaults to `587`. Port `465` uses SSL. |
| `NOTIFY_SMTP_USER` | SMTP login; leave empty for a relay without login. |
| `NOTIFY_SMTP_PASSWORD` | SMTP password or app password. |

The workflow passes these secrets to `refresh.py` as environment variables. For
local runs, set the same environment variables before you run the script.

## Why a pull request closed without a merge

Each closed pull request gets a `close_reason`, a short `reason_detail` with a
source link, and a `next_step`. The tracker reads the timeline, comments, and
reviews. Bot comments are ignored. It finds the closer, looks for a matching
closing comment or review, and quotes the source. The dashboard shows a
summary, reason filters, and a **Could retry** chip, so you can find items
worth another try. The closed table also has a text filter.

| Reason | What it means | Next step |
| --- | --- | --- |
| Duplicate or superseded | Another pull request or issue covers the same work. | No need to reopen; follow the other item. |
| Already handled | The change already exists in the code or docs. | No need to reopen; look for a gap that still exists. |
| Needs a reply or fix | A maintainer asked a question, wanted a reproduction, or said it could not be reproduced. | Answer or add the missing detail, then ask to reopen or open a new pull request. |
| Changes or update needed | A rebase, test, or other code change blocked it. | Fix the feedback, then ask to reopen or open a new pull request. |
| Not accepted | A maintainer declined the change, approach, or policy fit. | Do not reopen unless the scope changes. |
| Closed by you | You closed it without a blocking reason. | Reopen it if the change still fits. |
| Closed by a bot | A bot closed it, for example a stale bot. | Check the bot reason, then update and retry if it still fits. |
| No stated reason | Someone else closed it and left no usable comment. | Ask why first; reopen only if it still applies. |

`totals.closed_reasons` counts each reason, `totals.closed_revivable` counts
items marked `yes` or `maybe`, and `totals.closed_with_reason` counts items
with a quote. The reason comes from keyword rules and public text, not a
maintainer's private intent. Read the linked comment before you act on it.

When a keyword match is wrong, fix it in `config.json` with `closed_overrides`.
Give the pull request key, a reason key from the table above, and an optional
custom `next_step`. The quote and source link stay as found. Run the script
again to apply the change.

## Show it on your GitHub

`refresh.py` writes two SVGs to the site:

- `badge.svg`: a compact badge with your login, merged count, and lines.
- `card.svg`: a wide summary card with merges, repos, lines, closed pull
  requests, files, and reverted merges.

Use the live URLs, not the files in the repository, so the images change when
the workflow refreshes the data. The repository README uses them at the top.

Badge Markdown (replace `YOUR-SITE` with your Pages URL):

~~~markdown
[![Merged work](https://YOUR-SITE/badge.svg)](https://YOUR-SITE/)
~~~

Wide card Markdown:

~~~markdown
[![Merge tracker](https://YOUR-SITE/card.svg)](https://YOUR-SITE/)
~~~

For the demo site, the badge URL is
`https://bindles.github.io/merge-tracker/badge.svg` and the card URL is
`https://bindles.github.io/merge-tracker/card.svg`.

To show it on your GitHub profile:

1. Create a public repository with the same name as your GitHub login (for
   example `octocat/octocat`) if one does not exist.
2. Add a `README.md` to that repository.
3. Paste the badge or card Markdown and commit the file.

The live dashboard has a **Show it on your GitHub** card with previews and
copy buttons for the current site. GitHub caches README images, so a new count
can take a few minutes to appear.

## Make it yours

`contributions/config.json` holds five things:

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
  }
}
```

- `author` is the GitHub login to track.
- `weights` is optional; missing keys keep their default.
- `overrides` sets the kind when a title hides what a pull request changed.
  The kind is normally guessed from the title. The file list would cost one
  request per pull request.
- `closed_overrides` fixes a wrong closed reason or next step for one pull
  request. `reason` uses a key from the reason table: `duplicate`,
  `already_done`, `needs_info`, `needs_changes`, `not_accepted`,
  `closed_by_you`, `automatic`, or `unclear`. `next_step` is optional; without
  it, the new reason uses its default next step. If you give only `next_step`,
  the detected reason stays.
- `notifications` controls what counts as a notification. `mode` sends new
  comments and review requests outside the dashboard by `digest` (one email per
  UTC day) or `webhook` (one message per refresh); `none` is the default.
  `open_prs` is a list of `owner/repo#123` pull requests to include in external
  messages; open pull requests stay out when the list is empty.
  `mute_repos` is a list of `owner/repo` names to mute. `mute_types` is a list
  of item types to mute: `comment`, `review_requested`, `open_pr`, `reverted`,
  or `incomplete`. `badge_open_prs` defaults to `false`, so open pull requests
  stay out of the bell badge; set it to `true` to include them.
  `webhook_format` is `auto`, `slack`, `discord`, or `json`. See **Outside the
  dashboard** above for the secrets.

Change a weight and run the script again; the scores update from the cache
without another fetch. To keep several authors, put each one in its own file:

```sh
python3 contributions/refresh.py --config alice.json
```

The output still goes to `contributions/`; the config path changes only the
inputs.

## Run it on GitHub

The included workflow refreshes the data every day and publishes the site with
GitHub Pages (free for public repositories). The page reads the author from
`data.json`, so a new author needs no HTML change.

1. Use this repository as a template, or fork it.
2. Set `author` in `contributions/config.json` to your login.
3. Open **Settings → Pages** and set **Source** to **GitHub Actions**.
4. Optional: add the notification secrets and set `notifications.mode` in
   `config.json`. See **Outside the dashboard** above.
5. Open **Actions → Refresh merge tracker → Run workflow**.
6. Replace the badge and card URLs in `README.md` with your own Pages URL,
   such as `https://your-login.github.io/merge-tracker/`.

The first run builds the data, closed reasons, and attention list, commits the
JSON, Markdown, badge, card, and notification state, and publishes
`contributions/site/public`. Later runs repeat on a schedule. If
GitHub disables Actions on the new repository, enable it in the Actions tab.
The workflow uses the built-in `GITHUB_TOKEN`; add the notification secrets only
if you turn on external messages. Add a license of your choice before you share
the template.

## Website map

The site is one page with no build step. It reads `data.json` for the page and
calls GitHub once for the live count:

| Part | Data | What it shows |
| --- | --- | --- |
| Header | `author` | Page title, heading, theme button, and notification bell |
| Theme button | browser storage | Light/dark switch; follows the system on first load |
| Notifications | `attention`, `totals.attention_complete` | Bell, unread count, alert bar, and item links |
| Summary cards | `totals`, `merges` | Merges, repos, lines, files, last 7 days, closed, reverted |
| Merges over time | `merges[].merged_at` | Cumulative step chart |
| Where they landed | `merges[].repo`, `score` | Repo bars by total score |
| Biggest merges | `merges` | Top five by score |
| Every merge | `merges` | Filter, sort, and score table |
| Closed without merging | `closed`, `totals.closed_reasons`, `totals.closed_revivable` | Reason summary, filters, source quotes, and next steps |
| Show it on your GitHub | site URL, `badge.svg`, `card.svg` | SVG previews and copyable Markdown |
| Footer | `generated_at`, `weights` | Build time and score weights |
| Live count | `author` in a GitHub search | Warning when the page is behind GitHub |

The Markdown merge map is `contributions/MERGES.md`. The same data is in
`contributions/merges.json` and `contributions/site/public/data.json`. The
badge and card are `contributions/site/public/badge.svg` and `card.svg`.

## Speed

The tracker fetches search pages in parallel. A 10-page search with an 80 ms
delay per page went from **804.9 ms to 165.5 ms** in the local test. That is
4.9x faster, with the same 10 requests and the same rows.

The GPUI app prepares the search text and score order once. A file with 10,000+
rows also gets a byte-trigram index, so a search checks a small candidate set
instead of every row. On 50,000 demo merges, medians of five release runs:

| Path | Time per search | Searches/s |
| --- | ---: | ---: |
| old: copy and sort | 9.117 ms | 110 |
| prepared scan | 2.850 ms | 351 |
| trigram index | **0.116 ms** | **8,621** |

The median gain is **24.6x** over the prepared scan and **78.6x** over the old
path. It costs 99.1 ms and 22.4 MB once, when a large file is read. The
32-row demo stays on the scan: 0.35 µs per search and 0.07 ms to load. The
first pass, before the index, measured 5.841 ms to 0.623 ms (9.4x) on a quieter
VM; the full method and the machine note are in [PERFORMANCE.md](PERFORMANCE.md).

The search has seven unit tests. They cover the prepared separator, empty text,
`#number`, a cross-field query, a separator in the query, the index against the
scan, and the row threshold. They call the real search functions and do not
open a window:

```sh
cd gpui-merge-tracker && cargo test
```

Read [BLOG.md](BLOG.md) for the story of the change, and
[HOW_IT_WORKS.md](HOW_IT_WORKS.md) for the search rules and the tests.

## Files

| Path | What it is |
| --- | --- |
| `contributions/refresh.py` | the fetch, score, revert check and writer |
| `contributions/config.json` | author, weights, overrides, and notification settings |
| `contributions/notify_state.json` | saved IDs of sent external notifications (created when a mode is on) |
| `contributions/merges.json` | the database: merges, closed pull requests with reasons, attention, totals |
| `contributions/MERGES.md` | the same record as a Markdown map, with Needs attention and closed reasons |
| `contributions/site/public/` | the dashboard, `data.json`, `badge.svg`, and `card.svg` |
| `contributions/site/manifest.json`, `worker.js` | Freebuff preview wrapper; GitHub Pages does not use it |
| `contributions/test_tracker.py` | tests with a fake API; no network |
| `contributions/bench.py` | speed test for details and search pages |
| `BLOG.md` | how the GPUI search became 78.6x faster |
| `HOW_IT_WORKS.md` | the search rules, trigram index, and tests |
| `PERFORMANCE.md` | measured before and after numbers |
| `gpui-merge-tracker/src/main.rs` | the app, prepared search, trigram index, and tests |
| `.github/workflows/refresh.yml` | daily refresh and Pages deploy |

Run the Python tests with:

```sh
cd contributions && python3 test_tracker.py
```

Run the GPUI search tests with:

```sh
cd gpui-merge-tracker && cargo test
```

Run the speed test with:

```sh
cd contributions && python3 bench.py
```

## Limits

- GitHub search returns at most 1000 results for one query. The page says when
  a list is incomplete.
- The revert check clones each repo once into `contributions/repos/` and reads
  its git log. It needs git and disk space.
- A total failure stops the run without changing the files. A partial read
  keeps the last good rows, marks the affected list incomplete, and exits with
  a non-zero code.
- Notification checks add API requests: two searches for open pull requests
  and review requests, plus comment pages for your pull requests that have
  comments. A failed notification lookup warns and adds an incomplete item;
  it does not block the core refresh. Bots do not trigger alerts. Read state
  stays in your browser's `localStorage`.
- Closed reason checks add two requests per closed pull request: its timeline
  and its reviews. A failed lookup keeps the last good reason when one exists;
  otherwise it warns and adds an incomplete item. The timeline comments are
  reused for the notification check, so they are not fetched twice.
- Closed reasons come from public comments and keyword rules. A silent close
  shows **No stated reason**; it does not guess the maintainer's intent. Use
  `closed_overrides` in `config.json` to correct a wrong match.
- External messages send new comments and review requests only. Open pull
  requests stay out unless `notifications.open_prs` lists them. Muted repos and
  item types are filtered out of the notification list and external messages.
  Open pull requests do not count in the bell badge by default; set
  `notifications.badge_open_prs` to `true` to include them. The first run with
  notifications on saves a baseline and sends nothing. A webhook or email
  failure warns and leaves the saved state unchanged, so the next run retries.

## Rust + GPUI version

`gpui-merge-tracker/` is a native desktop version, built as a step-by-step
"make your first app" tutorial. It reads the same `data.json` and renders it
with GPUI, the GPU-accelerated UI framework behind Zed. Start at
[gpui-merge-tracker/README.md](gpui-merge-tracker/README.md). Run
`cd gpui-merge-tracker && cargo test` for the search tests; they need no
window. To print the search benchmark, run
`cd gpui-merge-tracker && cargo run --release -- --bench`.
