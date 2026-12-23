Now: B2 Dashboard state actions and escaping tests

- [ ] Read rules/RULES.md and dashboard state/action functions in contributions/site/public/index.html.
- [ ] Add Node-backed tests for prune cap, legacy read load, corrupt state, actions, unread/badge, base64 and esc.
- [ ] Run both test commands, tick B2 and move B3 steps in.

Next safe: B3 GPUI data loading and number formatting tests

- [ ] Read rules/RULES.md, Tracker::read, format_number and visible_for in gpui-merge-tracker/src/main.rs.
- [ ] Add tests for missing/malformed/valid reads, missing fields, format_number and empty visible_for.
- [ ] Run both test commands, tick B3 and move B4 steps in.

Next safe: B4 GPUI test docs truth pass

- [ ] Read rules/RULES.md, README, HOW_IT_WORKS.md and gpui-merge-tracker/README.md test notes.
- [ ] Add a doc test against actual #[test] count/names and edge query count; update the three docs.
- [ ] Run both test commands, tick B4.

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
