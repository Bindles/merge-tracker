Now: A2 Shared notification state tests

- [ ] Read rules/RULES.md, README.md "Sync read, snooze, and dismiss state across browsers", and the notification state code in contributions/site/public/index.html.
- [ ] Add tests in contributions/test_tracker.py that run the shared state merge with read, snooze and dismiss records from two browsers and a same-item conflict.
- [ ] Check a change on one browser is kept with another browser's change, and the newer updated_at wins a conflict.
- [ ] Run `cd contributions && python3 test_tracker.py`.
- [ ] Update rules/ROADMAP.md (tick A2) and move card A3 steps into rules/TASKS.md.

## Done: A1 Closed PR reason and next step tests

- [x] Read rules/RULES.md, README.md "What it measures" and the closed-PR section, and contributions/test_tracker.py.
- [x] Listed all 8 closed-PR reasons and next steps from the README table (duplicate, already_done, needs_info, needs_changes, not_accepted, closed_by_you, automatic, unclear).
- [x] Added `test_closed_reason_table_cases` in contributions/test_tracker.py: one fake-API case per reason checks reason key, label, short quote, next step, revive value and the README table row.
- [x] README reason and next step text did not change; no README edit was needed. Fixed the site HTML test read to use UTF-8 so the command also passes on Windows.
- [x] Ran `cd contributions && python3 test_tracker.py` (all tracker tests passed, exit 0).
- [x] Ticked A1 in rules/ROADMAP.md and moved card A2 steps into rules/TASKS.md.
