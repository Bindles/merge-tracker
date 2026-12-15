# Merge tracker

A record of your merged pull requests: size, score, the ones that closed
without a merge, and the ones a later commit reverted. One Python script
builds a static dashboard. There is no server and no database, and the data
stays in your repository.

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

   Then open <http://localhost:8000>.

Without a token GitHub allows 60 requests an hour. A token raises the limit.
`--refresh` ignores the cache, `--jobs 16` uses more parallel requests,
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

## Make it yours

`contributions/config.json` holds three things:

```json
{
  "author": "your-login",
  "weights": {"impact": 0.5, "reach": 0.2, "scope": 0.1, "talk": 0.1, "kind": 0.1},
  "overrides": {"owner/repo#123": "docs"}
}
```

- `author` is the GitHub login to track.
- `weights` is optional; missing keys keep their default.
- `overrides` sets the kind when a title hides what a pull request changed.
  The kind is normally guessed from the title. The file list would cost one
  request per pull request.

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
4. Open **Actions → Refresh merge tracker → Run workflow**. Leave `user` empty
   to use the config, or enter a login to run another author.

The workflow passes `user` to `--user`. The first run builds the data, commits
the changed JSON and Markdown, and publishes `contributions/site/public`.
Later runs repeat on a schedule. If GitHub disables Actions on the new
repository, enable it in the Actions tab. The workflow uses the built-in
`GITHUB_TOKEN`; you do not need to add a secret. Add a license of your choice
before you share the template.

The template was tested in a temporary copy against a second public login,
`pjhyett`. The run wrote 1 merge, 1 closed pull request, and 1 repo, exited 0,
and did not change this repository's data.

## Website map

The site is one page with no build step. It reads `data.json` and fills every
part from that file:

| Part | Data | What it shows |
| --- | --- | --- |
| Header | `author` | Page title and heading |
| Summary cards | `totals`, `merges` | Merges, repos, lines, files, last 7 days, closed, reverted |
| Merges over time | `merges[].merged_at` | Cumulative step chart |
| Where they landed | `merges[].repo`, `score` | Repo bars by total score |
| Biggest merges | `merges` | Top five by score |
| Every merge | `merges` | Filter, sort, and score table |
| Closed without merging | `closed` | Closed pull request table |
| Footer | `generated_at`, `weights` | Build time and score weights |
| Live count | `author` in a GitHub search | Warning when the page is behind GitHub |

The Markdown merge map is `contributions/MERGES.md`. The same data is in
`contributions/merges.json` and `contributions/site/public/data.json`.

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
| `contributions/config.json` | author, weights and kind overrides |
| `contributions/merges.json` | the database: merges, closed pull requests, totals |
| `contributions/MERGES.md` | the same record as a Markdown map |
| `contributions/site/public/` | the dashboard and its `data.json` |
| `contributions/site/manifest.json`, `worker.js` | Freebuff preview wrapper; GitHub Pages does not use it |
| `contributions/test_tracker.py` | tests with a fake API; no network |
| `contributions/bench.py` | speed test for details and search pages |
| `BLOG.md` | how the GPUI search became 78.6x faster |
| `HOW_IT_WORKS.md` | the search rules, trigram index, and tests |
| `PERFORMANCE.md` | measured before and after numbers |
| `gpui-merge-tracker/src/main.rs` | the app, prepared search, trigram index, and tests |
| `.github/workflows/refresh.yml` | daily refresh, manual user input, and Pages deploy |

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

## Rust + GPUI version

`gpui-merge-tracker/` is a native desktop version, built as a step-by-step
"make your first app" tutorial. It reads the same `data.json` and renders it
with GPUI, the GPU-accelerated UI framework behind Zed. Start at
[gpui-merge-tracker/README.md](gpui-merge-tracker/README.md). Run
`cd gpui-merge-tracker && cargo test` for the search tests; they need no
window. To print the search benchmark, run
`cd gpui-merge-tracker && cargo run --release -- --bench`.
