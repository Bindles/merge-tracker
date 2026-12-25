# TODO

What is done lives in the README and the tests. This page lists what is still
open.

## Web dashboard

- Add a live refresh button to the page? Not planned: the data file is static
  and GitHub Actions refreshes it, so the page stays a plain static file.
- Add a small "last refreshed" hint in the waiting card when the data is more
  than a day old. The footer already shows the build time.
- Let the waiting queue filters live in the URL (`#wait=...`) so a filtered
  link can be shared. Copy link copies the pull request URL today.
- Add a test that checks the sync conflict retry path in a browser. The merge
  logic is covered by reading, not by the browser test.
- Run `browser_test.py` in CI. GitHub-hosted Ubuntu images include Chrome, but
  the workflow does not call it yet.
- Add a license file before publishing the repository as a template.

## Desktop app (gpui-merge-tracker)

- Arrow keys to move through the search results.
- Open a pull request in the browser on click or Enter.
- Sort by merge date as well as by score.
- Add the closed-without-merge list and the waiting queue tabs.
- Show a short "reverted" tag on reverted merges. The score is already 0 and
  the tier reads `reverted`.

## Data and checks

- Notify on reverted merges and data gaps by webhook or email. Today external
  messages cover new comments and review requests, plus chosen open pull
  requests.
- Add a digest recipient list. `NOTIFY_EMAIL_TO` takes one address today.
- Add a second notification-state store for people who do not want to use a
  GitHub token in the browser.
