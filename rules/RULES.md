# Rules for merge-tracker

The spec is README.md, HOW_IT_WORKS.md and PERFORMANCE.md.

- Freecode first for work. Freebuff for planning, review and merges.
- Read rules/RULES.md and rules/TASKS.md first. Open ROADMAP.md only when a card ends.
- Do the top unchecked step in rules/TASKS.md, then tick it.
- Tests before commit. Checks: `cd contributions && python3 test_tracker.py` and `cd gpui-merge-tracker && cargo test`.
- Tests use a fake API and temp files. No network and no real GitHub token in tests.
- Small commits. No server and no database; the data stays in the repo.
- Do not invent scope. Ask when unsure.
- When a card's acceptance tests pass, tick the card in ROADMAP.md and move the next card's steps into TASKS.md.
