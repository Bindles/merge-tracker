## Done: MT-1 branch sync

- [x] Merged main into rules/night-project (branch was 15 commits behind), kept both the branch tests and main's test_site_queue_controls in contributions/test_tracker.py, and fixed the stale ROADMAP header (Group D 0 of 5 -> Groups A-D 5 of 5 done each).
- [x] Ran `cd contributions && python test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (15 passed, 0 failed, exit 0).
- [x] Pushed rules/night-project to origin.

## Done: Group C (5 of 5 hours done; no safe cards left)

Now: merge-tracker Group D complete (5 of 5 hours done; no safe cards left)

- [x] Read the `row` helper code example in HOW_IT_WORKS.md and the real helper in gpui-merge-tracker/src/main.rs.
- [x] Added a failing docs-test check for the helper fields shown in HOW_IT_WORKS.md.
- [x] Updated the HOW_IT_WORKS.md example to include `merged_at`, `search` and `closed`.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (15 passed, 0 failed).
- [x] Ticked D3 in rules/ROADMAP.md; all Group D cards are done.

## Done: D2 GPUI closed pull request list

- [x] Read the GPUI data structs, dashboard layout, row helper and gpui README line 1163.
- [x] Added a failing Rust test that reads old and richer closed rows with a reason label.
- [x] Added the `closed` data field and second closed pull request list with reason labels, and updated docs/test counts.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (15 passed, 0 failed).
- [x] Ticked D2 in rules/ROADMAP.md and moved D3 steps into rules/TASKS.md.

## Done: D1 GPUI row click opens the merge in the browser

- [x] Read the GPUI row rendering, `uniform_list` closure and gpui README line 1161.
- [x] Added a failing Rust test for the pull request URL built from repo and number.
- [x] Added the `merge_url` helper, wired the row click to `cx.open_url`, and updated docs/test counts.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (14 passed, 0 failed).
- [x] Ticked D1 in rules/ROADMAP.md and moved D2 steps into rules/TASKS.md.

- [x] Read the GPUI key handler, list row rendering and gpui README line 1156.
- [x] Added a failing Rust test for moving and clamping the selected result index.
- [x] Added `selected` state, Up/Down key handling, row highlight and scroll-to-selection in gpui-merge-tracker/src/main.rs.
- [x] Updated contributions/test_tracker.py and the GPUI test docs to list 13 tests and the arrow-key test.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (13 passed, 0 failed).
- [x] Ticked C4 in rules/ROADMAP.md; all Group C cards are done.

## Done: C3 GPUI merge-date order choice

- [x] Read the GPUI merge struct, prepare, visible list and header in gpui-merge-tracker/src/main.rs, plus gpui README line 1158.
- [x] Added a failing Rust test for score/date order including an undated merge.
- [x] Added `merged_at`, a score/date sort toggle button and date ordering in gpui-merge-tracker/src/main.rs and updated the bench row literal.
- [x] Updated contributions/test_tracker.py and the GPUI test docs to list 12 tests and the date-order test.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (12 passed, 0 failed).
- [x] Ticked C3 in rules/ROADMAP.md and moved C4 steps into rules/TASKS.md.

## Done: C2 Empty sync repo falls back to GITHUB_REPOSITORY

- [x] Read config sync defaults in contributions/refresh.py and README.md lines 329-331.
- [x] Added a failing test for missing and empty `sync.repo` with `GITHUB_REPOSITORY` set in contributions/test_tracker.py.
- [x] Made an empty `sync.repo` use `GITHUB_REPOSITORY` in contributions/refresh.py.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (11 passed, 0 failed).
- [x] Ticked C2 in rules/ROADMAP.md and moved C3 steps into rules/TASKS.md.

## Done: C1 Dashboard snooze wakes by itself

- [x] Read the site snooze code and README.md lines 89-92.
- [x] Added a failing Node-backed test for the next snooze delay, timer scheduling and repaint call in contributions/test_tracker.py.
- [x] Added `nextSnoozeDelay`, `scheduleSnoozeWake` and a paint-time wake timer in contributions/site/public/index.html.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (11 passed, 0 failed).
- [x] Ticked C1 in rules/ROADMAP.md and moved C2 steps into rules/TASKS.md.

## Done: B4 GPUI test docs truth pass

- [x] Read rules/RULES.md, README, HOW_IT_WORKS.md and gpui-merge-tracker/README.md test notes.
- [x] Added `test_gpui_docs_match_tests` to contributions/test_tracker.py: it parses the 11 `#[test]` names and checks the root README, HOW_IT_WORKS.md and gpui README for the test count, names and 17/23 query counts.
- [x] Updated the three docs to list all 11 tests, the 23-query edge-case test and the new read/number/no-data coverage.
- [x] Ran `cd contributions && python3 test_tracker.py` (53 tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (11 passed, 0 failed).
- [x] Ticked B4 in rules/ROADMAP.md; all Group B cards are done.

## Done: A4 Config errors and README

- [x] Read rules/RULES.md, README.md "Quick start" and "Files", and contributions/refresh.py main() author checks.
- [x] Added `test_missing_author_error` in contributions/test_tracker.py: missing author with no --user prints a clear error with "Set an author" and "--user", exits 2, and does not call collect_merged.
- [x] The missing-author error was already clear; no refresh.py change was needed. Updated README.md to say the GPUI search has eight unit tests and list the new edge-case coverage.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0) and `cd gpui-merge-tracker && cargo test` (8 passed, 0 failed).
- [x] Ticked A4 in rules/ROADMAP.md; all merge-tracker cards are done.

## Done: A3 GPUI search edge cases

- [x] Read rules/RULES.md, HOW_IT_WORKS.md search contract, trigram index and test notes, and gpui-merge-tracker/src/main.rs tests.
- [x] Added `the_index_matches_the_scan_for_edge_case_queries` in gpui-merge-tracker/src/main.rs: it forces the index on 5 rows and compares exact row positions from both paths for 23 queries (short, separators, case, accents, Japanese and emoji), plus checks specific matches.
- [x] Ran `cd gpui-merge-tracker && cargo test` (8 passed, 0 failed).
- [x] Ticked A3 in rules/ROADMAP.md and moved card A4 steps into rules/TASKS.md.
