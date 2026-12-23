Now: A4 Config errors and README

- [ ] Read rules/RULES.md, README.md "Quick start" and "Files", and contributions/refresh.py main() author checks.
- [ ] Add a failing-first test in contributions/test_tracker.py for a missing author with no --user: clear error, exit code 2 and no API call.
- [ ] Keep the missing-author error clear and update README.md if any command is wrong.
- [ ] Run `cd contributions && python3 test_tracker.py` and `cd gpui-merge-tracker && cargo test`.
- [ ] Tick A4 in rules/ROADMAP.md and finish the merge-tracker roadmap.

## Done: A3 GPUI search edge cases

- [x] Read rules/RULES.md, HOW_IT_WORKS.md search contract, trigram index and test notes, and gpui-merge-tracker/src/main.rs tests.
- [x] Added `the_index_matches_the_scan_for_edge_case_queries` in gpui-merge-tracker/src/main.rs: it forces the index on 5 rows and compares exact row positions from both paths for 23 queries (short, separators, case, accents, Japanese and emoji), plus checks specific matches.
- [x] Ran `cd gpui-merge-tracker && cargo test` (8 passed, 0 failed).
- [x] Ticked A3 in rules/ROADMAP.md and moved card A4 steps into rules/TASKS.md.
