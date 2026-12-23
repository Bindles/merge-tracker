# Roadmap: merge-tracker

Goal: small test and doc hardening for the dashboard, refresh script and GPUI search from README.md and HOW_IT_WORKS.md.
Hours: 0 of 5 done

## Cards

- [x] A1 Closed PR reason and next step tests
  Add tests for each closed-PR reason mapping and its short quote and next step.
  files: contributions/refresh.py, contributions/test_tracker.py
  done when: `cd contributions && python3 test_tracker.py` passes with a case for every reason in the README table.

- [ ] A2 Shared notification state tests
  Test that read, snooze and dismiss state merges from the shared state file without dropping another browser's change.
  files: contributions/site/public/index.html, contributions/test_tracker.py
  done when: tests cover read, snooze, dismiss and a merge conflict; `python3 test_tracker.py` passes.

- [ ] A3 GPUI search edge cases
  Test the trigram index against the prepared scan for short queries, separators, case and non-ASCII text.
  files: gpui-merge-tracker/src/main.rs
  done when: both paths return the same row positions for every case; `cd gpui-merge-tracker && cargo test` passes.

- [ ] A4 Config errors and README
  Give a clear error when author is missing and no `--user` is passed, and keep the README commands true.
  files: contributions/refresh.py, contributions/test_tracker.py, README.md
  done when: a test covers the missing author error and the README test commands run clean.
