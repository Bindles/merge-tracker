# TODO

What is done lives in the README and the tests. This page lists what is still
open.

## Web dashboard

- Let the waiting queue filters live in the URL (`#wait=...`) so a filtered
  link can be shared. Copy link copies the pull request URL today.
- Add a test that checks the sync conflict retry path in a browser. The merge
  logic is covered by reading, not by the browser test.

## Desktop app (gpui-merge-tracker)

- Add the closed-without-merge list and the waiting queue tabs.
- Open a pull request on a row click; today Enter opens the selected row, which
  keeps the search box focused.

## Data and checks

- Notify on reverted merges and data gaps by webhook or email. Today external
  messages cover new comments and review requests, plus chosen open pull
  requests.
- Add a second notification-state store for people who do not want to use a
  GitHub token in the browser.
