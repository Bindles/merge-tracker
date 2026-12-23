# Roadmap: merge-tracker

Goal: small test and doc hardening for the dashboard, refresh script and GPUI search from README.md and HOW_IT_WORKS.md.
Hours: Groups A-C 5 of 5 done each; Group D 0 of 5 done

## Cards

- [x] A1 Closed PR reason and next step tests
  Add tests for each closed-PR reason mapping and its short quote and next step.
  files: contributions/refresh.py, contributions/test_tracker.py
  done when: `cd contributions && python3 test_tracker.py` passes with a case for every reason in the README table.

- [x] A2 Shared notification state tests
  Test that read, snooze and dismiss state merges from the shared state file without dropping another browser's change.
  files: contributions/site/public/index.html, contributions/test_tracker.py
  done when: tests cover read, snooze, dismiss and a merge conflict; `python3 test_tracker.py` passes.

- [x] A3 GPUI search edge cases
  Test the trigram index against the prepared scan for short queries, separators, case and non-ASCII text.
  files: gpui-merge-tracker/src/main.rs
  done when: both paths return the same row positions for every case; `cd gpui-merge-tracker && cargo test` passes.

- [x] A4 Config errors and README
  Give a clear error when author is missing and no `--user` is passed, and keep the README commands true.
  files: contributions/refresh.py, contributions/test_tracker.py, README.md
  done when: a test covers the missing author error and the README test commands run clean.

## Group B

Group B hours: 5 of 5 done (all 4 cards done; no safe cards left)

- [x] B1 Notification state and send failure edges (1h)
  Cover `load_notify_state`/`save_notify_state` on bad files, duplicate IDs and the 2000-ID cap, plus `send_notifications` in `none` mode and retry after a failed digest or webhook send without changing saved state.
  files: contributions/test_tracker.py
  done when: tests cover bad state files, dedupe/cap, disabled mode, failed digest retry and webhook post failure; both tracker and cargo tests pass.

- [x] B2 Dashboard state actions and escaping tests (2h)
  Exercise the dashboard script with Node: 1000-item prune, legacy read-key load, corrupt local state, mark read, snooze/wake, dismiss/restore, unread count with `badge_open_prs`, base64 Unicode round trip and `esc`.
  files: contributions/test_tracker.py
  done when: Node-backed tracker tests cover each path and the prune cap, and both tracker and cargo tests pass.

- [x] B3 GPUI data loading and number formatting tests (1h)
  Test `Tracker::read` on missing, malformed and valid data with missing fields, `format_number` grouping, and `visible_for` with no data.
  files: gpui-merge-tracker/src/main.rs
  done when: unit tests cover each path without opening a window and both tracker and cargo tests pass.

- [x] B4 GPUI test docs truth pass (1h)
  Root README, HOW_IT_WORKS.md and gpui README disagree on the unit test count and the edge-case query count. Update them and add a test that checks the actual `#[test]` count/names and edge query count against the docs.
  files: README.md, HOW_IT_WORKS.md, gpui-merge-tracker/README.md, contributions/test_tracker.py
  done when: the doc test matches the real test list and query count and both tracker and cargo tests pass.

## Group C

Group C hours: 5 of 5 done (all 4 cards done; no safe cards left)

- [x] C1 Dashboard snooze wakes by itself (1h)
  Make an open dashboard repaint when the nearest snooze expires, so a snoozed item returns without a reload or other action.
  files: contributions/site/public/index.html, contributions/test_tracker.py
  done when: a Node-backed test covers the next wake delay, timer scheduling and the repaint call, and both tracker and cargo tests pass.
  closes: README.md lines 91-92 (Snooze hides the item for 1 day, 3 days, or 1 week; it returns by itself when the time is over).

- [x] C2 Empty sync repo falls back to GITHUB_REPOSITORY (1h)
  Treat an empty `sync.repo` the same as a missing one and use `GITHUB_REPOSITORY` from the environment.
  files: contributions/refresh.py, contributions/test_tracker.py
  done when: a test covers missing and empty `sync.repo` with `GITHUB_REPOSITORY` set, and both tracker and cargo tests pass.
  closes: README.md lines 329-331 (repo defaults to GITHUB_REPOSITORY when the field is empty).

- [x] C3 GPUI merge-date order choice (2h)
  Add a button that switches the merge list between score order and merge date order, with undated merges last.
  files: gpui-merge-tracker/src/main.rs, gpui-merge-tracker/src/bench.rs, gpui-merge-tracker/README.md, HOW_IT_WORKS.md, README.md, contributions/test_tracker.py
  done when: a Rust test covers score and date order with a missing date, the docs test still matches the new test list, and both tracker and cargo tests pass.
  closes: gpui-merge-tracker/README.md line 1158 (Add a choice between score order and merge date order).

- [x] C4 GPUI arrow-key result selection (1h)
  Let Up and Down move a highlighted selection through the current results and keep it inside the list.
  files: gpui-merge-tracker/src/main.rs, gpui-merge-tracker/README.md, HOW_IT_WORKS.md, README.md, contributions/test_tracker.py
  done when: a Rust test covers moving and clamping the selection, the selection highlight is wired to the keys, the docs test matches, and both tracker and cargo tests pass.
  closes: gpui-merge-tracker/README.md line 1156 (Add the arrow keys to move through the search results).

## Group D

Group D hours: 5 of 5 done (all 3 cards done; no safe cards left)

- [x] D1 GPUI row click opens the merge in the browser (2h)
  Let a click on a merge row open its GitHub pull request URL in the default browser.
  files: gpui-merge-tracker/src/main.rs, gpui-merge-tracker/README.md, HOW_IT_WORKS.md, README.md, contributions/test_tracker.py
  done when: a Rust test covers the pull request URL for a repo and number, the row click uses it, the docs test matches the new test list, and both tracker and cargo tests pass.
  closes: gpui-merge-tracker/README.md line 1161 (Open a merge in the browser when you click its row).

- [x] D2 GPUI closed pull request list (2h)
  Add a second list beside the merge list for the closed pull requests in `data.json`, with the reason label when present.
  files: gpui-merge-tracker/src/main.rs, gpui-merge-tracker/src/bench.rs, gpui-merge-tracker/README.md, HOW_IT_WORKS.md, README.md, contributions/test_tracker.py
  done when: a Rust test reads both the old closed row shape and the richer site closed rows, the second list renders them with a reason when present, the docs test matches the new test list, and both tracker and cargo tests pass.
  closes: gpui-merge-tracker/README.md line 1163 (Add a second list for the closed pull requests).

- [x] D3 HOW_IT_WORKS test example matches the current row helper (1h)
  Update the `row` helper code example in HOW_IT_WORKS.md so it includes `merged_at` and `search`, and check the example against `src/main.rs` in the docs test.
  files: HOW_IT_WORKS.md, contributions/test_tracker.py
  done when: the docs test checks the helper fields shown in HOW_IT_WORKS.md against the real `row` helper, the example compiles in the reader's head with the current struct, and both tracker and cargo tests pass.
  closes: HOW_IT_WORKS.md lines 217-231 (The `row` helper builds each merge and the set uses the real `prepare` function).
