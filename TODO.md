# TODO

What is done lives in the README and the tests. This page lists what is still
open.

Nothing is open on `polish-queue-and-site` right now. The last two items are
done:

- Alerts for reverted merges and tracker data gaps by webhook or email, with
  `--dry-run` (`alerts` in `config.json`, tests with a fake webhook and a fake
  SMTP server).
- A second notification-state store: a plain JSON file next to the tracker
  state, same shape, chosen with `sync.store: "file"`, with Save and Load state
  file controls in the dashboard.

Known limits stay in the README under "Limits and known gaps".
