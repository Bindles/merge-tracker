Now: A3 GPUI search edge cases

- [ ] Read rules/RULES.md, HOW_IT_WORKS.md "The search contract", "The trigram index" and "The tests", and gpui-merge-tracker/src/main.rs tests.
- [ ] Add a failing-first test in gpui-merge-tracker/src/main.rs that compares search_indices (index path) and search_indices_scan (scan path) exact row positions for short queries, separators, case and non-ASCII text.
- [ ] Run `cd gpui-merge-tracker && cargo test`.
- [ ] Update rules/ROADMAP.md (tick A3) and move card A4 steps into rules/TASKS.md.

## Done: A2 Shared notification state tests

- [x] Read rules/RULES.md, README.md sync section and the notification state code in contributions/site/public/index.html.
- [x] Added `test_notification_state_merge` in contributions/test_tracker.py; it runs normalizeState, touchItem, isRead, isSnoozed, isDismissed and mergeStates from index.html in Node.
- [x] Tests cover read, snooze, dismiss, changes from two browsers kept together, and a same-item merge conflict where the newer updated_at wins both ways.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0).
- [x] Ticked A2 in rules/ROADMAP.md and moved card A3 steps into rules/TASKS.md.
