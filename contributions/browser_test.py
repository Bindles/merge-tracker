#!/usr/bin/env python3
"""Browser test for the dashboard. Run: python3 browser_test.py

It loads contributions/site/public in headless Chrome or Chromium, then checks
the waiting queue filters (repo menu, chips, search, Clear filters), the closed
list filters, the theme button, the notification panel, and the error state
when data.json is missing. It needs Chrome or Chromium and no network. It does
not change any file in the repository.
"""

import functools
import http.server
import json
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE / "site" / "public"

BROWSERS = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")

PROBE = """
<script>
const failures = [];
window.addEventListener("error", e => failures.push("script error: " + e.message));
const check = (name, ok, detail) => { if (!ok) failures.push(name + (detail ? ": " + detail : "")); };
const until = (fn, done, ms) => {
  const start = performance.now();
  const timer = setInterval(() => {
    if (fn()) { clearInterval(timer); done(); }
    else if (performance.now() - start > ms) { clearInterval(timer); failures.push("timeout"); done(); }
  }, 10);
};
const visibleWaitRows = () => [...document.querySelectorAll("#wait-list .wait-row")];
const kindGroup = k => ({comment: "you", changes_requested: "you", check_failed: "check", stale: "stale"}[k] || "other");
function matches(w, words) {
  const text = ((w.repo || "") + " #" + w.number + " " + w.number + " " + (w.title || "")).toLowerCase();
  return words.every(word => text.includes(String(word).toLowerCase()));
}
const phase = sessionStorage.getItem("mt-test-phase") || "1";
function send(name) {
  return fetch("/result", {method: "POST", body: JSON.stringify({case: name || "page", failures: failures})});
}
window.addEventListener("load", () => {
  until(() => document.querySelectorAll("#tb tr").length > 1 && document.getElementById("waiting"),
        () => {
          if (phase === "2") {
            try { restored(); } catch (e) { failures.push("exception: " + e.message); }
            send("restored");
            return;
          }
          run().then(() => send("page")).then(() => {
            sessionStorage.setItem("mt-test-phase", "2");
            location.reload();
          }).catch(e => { failures.push("exception: " + e.message); send("page"); });
        }, 8000);
});
function restored() {
  const exp = JSON.parse(sessionStorage.getItem("mt-test-expect") || "{}");
  const q = document.getElementById("wait-q");
  check("queue search is remembered after reload", !!q && q.value === exp.word, q ? q.value : "no input");
  const repo = document.getElementById("wait-repo");
  check("queue repo filter is remembered after reload", !!repo && repo.value === exp.repo, repo ? repo.value : "no menu");
  const qc = document.getElementById("qc");
  check("closed search is remembered after reload", !!qc && qc.value === "policy", qc ? qc.value : "no input");
  if (q) { q.value = ""; q.dispatchEvent(new Event("input", {bubbles: true})); }
  if (repo) { repo.value = ""; repo.dispatchEvent(new Event("change", {bubbles: true})); }
  if (qc) { qc.value = ""; qc.dispatchEvent(new Event("input", {bubbles: true})); }
  document.querySelectorAll('#closed-chips button[data-reason=""]').forEach(b => b.click());
  sessionStorage.removeItem("mt-test-phase");
  sessionStorage.removeItem("mt-test-expect");
}
async function checkControls(items) {
  const copied = [];
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: {writeText: text => { copied.push(text); return Promise.resolve(); }}
  });
  document.getElementById("copy-summary").click();
  await new Promise(r => setTimeout(r, 30));
  check("copy summary copies the totals", copied.length === 1 &&
    copied[0].includes(DATA.author) && copied[0].includes("merged pull requests") &&
    copied[0].includes("waiting on you"), copied[0] || "");
  check("copy summary shows a done label",
    document.getElementById("copy-summary-text").textContent.includes("Copied"));

  const reload = document.getElementById("reload");
  const reloadLabel = document.getElementById("reload-text");
  const msg = document.getElementById("reload-msg");
  check("reload button starts ready", !!reload && !reload.disabled && reloadLabel.textContent === "Reload");
  reload.click();
  check("reload button shows a busy state", reload.disabled && reloadLabel.textContent === "Reloading…", reloadLabel.textContent);
  for (let i = 0; i < 40 && reload.disabled; i++) await new Promise(r => setTimeout(r, 25));
  check("reload button returns to ready", !reload.disabled && reloadLabel.textContent === "Reload");
  check("reload shows a status message", !msg.hidden && msg.textContent.includes("reloaded"), msg.textContent);
  check("reload redraws the rows", document.querySelectorAll("#tb tr").length > 1);

  const word = items.length ? (items[0].repo.split("/")[1] || items[0].repo) : "";
  sessionStorage.setItem("mt-test-expect", JSON.stringify({word: word, repo: items.length ? items[0].repo : ""}));
  const q = document.getElementById("wait-q");
  if (q && items.length) { q.value = word; q.dispatchEvent(new Event("input", {bubbles: true})); }
  const repo = document.getElementById("wait-repo");
  if (repo && items.length) { repo.value = items[0].repo; repo.dispatchEvent(new Event("change", {bubbles: true})); }
  const qc = document.getElementById("qc");
  if (qc) { qc.value = "policy"; qc.dispatchEvent(new Event("input", {bubbles: true})); }
}
async function run() {
  const items = Array.isArray(DATA.waiting) ? DATA.waiting : [];
  const closed = Array.isArray(DATA.closed) ? DATA.closed : [];
  check("author heading", document.querySelector("h1").textContent === DATA.author);
  check("document title", document.title.includes(DATA.author));
  check("waiting rows drawn", visibleWaitRows().length === items.length, visibleWaitRows().length + " vs " + items.length);

  if (items.length) {
    const q = document.getElementById("wait-q");
    const repo = document.getElementById("wait-repo");
    const pill = document.getElementById("wait-count");
    const clearButton = () => document.querySelector("button[data-clear-wait]");
    check("copy link on every row", visibleWaitRows().every(r => r.querySelector("button[data-copy-pr]")));

    const repoName = items[0].repo;
    const repoExpected = items.filter(w => w.repo === repoName).length;
    repo.value = repoName;
    repo.dispatchEvent(new Event("change", {bubbles: true}));
    check("repo filter keeps only that repo", visibleWaitRows().length === repoExpected &&
      visibleWaitRows().every(r => r.querySelector(".wait-repo").textContent === repoName));
    check("repo filter updates the count pill", pill.textContent === repoExpected + " of " + items.length, pill.textContent);
    repo.value = "";
    repo.dispatchEvent(new Event("change", {bubbles: true}));
    check("repo filter clears", visibleWaitRows().length === items.length);

    const kindChip = [...document.querySelectorAll("#wait-kinds button[data-wait-kind]")]
      .find(b => b.dataset.waitKind && items.some(w => kindGroup(w.kind) === b.dataset.waitKind));
    if (kindChip) {
      const kind = kindChip.dataset.waitKind;
      const expected = items.filter(w => kindGroup(w.kind) === kind).length;
      kindChip.click();
      check("kind chip filters rows", visibleWaitRows().length === expected, kind);
      check("kind chip shows as on", kindChip.classList.contains("on"));
      document.querySelector('#wait-kinds button[data-wait-kind=""]').click();
      check("All chip restores rows", visibleWaitRows().length === items.length);
    }

    const words = [repoName.split("/")[1] || repoName];
    const expectedSearch = items.filter(w => matches(w, words)).length;
    q.value = words[0];
    q.dispatchEvent(new Event("input", {bubbles: true}));
    check("search filters rows", visibleWaitRows().length === expectedSearch, q.value);
    check("search updates the count pill", pill.textContent === expectedSearch + " of " + items.length, pill.textContent);

    q.value = "zzzz-no-such-pr";
    q.dispatchEvent(new Event("input", {bubbles: true}));
    check("no-match search shows no rows", visibleWaitRows().length === 0);
    const none = document.querySelector("#wait-list .wait-none");
    check("no-match search explains the empty list", !!none && none.textContent.includes("No pull request matches these filters."));
    check("no-match search offers Clear filters", !!clearButton() && clearButton().textContent === "Clear filters");
    q.value = repoName.split("/")[0] + "/zzz";
    repo.value = repoName;
    q.dispatchEvent(new Event("input", {bubbles: true}));
    check("combined filters can also show Clear filters", !!clearButton());
    if (clearButton()) clearButton().click();
    check("Clear filters restores every row", visibleWaitRows().length === items.length);
    check("Clear filters resets the search box", q.value === "");
    check("Clear filters resets the repo menu", repo.value === "");
    check("Clear filters hides the button", !clearButton());
    check("Clear filters resets the chips", document.querySelector('#wait-kinds button[data-wait-kind=""]').classList.contains("on"));
  }

  if (closed.length) {
    const cq = document.getElementById("qc");
    const cards = () => document.querySelectorAll("#tc .closed-item").length;
    check("closed cards drawn", cards() === closed.length, cards() + " vs " + closed.length);
    const chip = [...document.querySelectorAll("#closed-chips button[data-reason]")]
      .find(b => b.dataset.reason && b.dataset.reason !== "revive");
    if (chip) {
      const key = chip.dataset.reason;
      const expected = closed.filter(r => (r.close_reason || "unclear") === key).length;
      chip.click();
      check("closed reason chip filters cards", cards() === expected, key);
      document.querySelector('#closed-chips button[data-reason=""]').click();
    }
    cq.value = "zzzz-no-such-closed";
    cq.dispatchEvent(new Event("input", {bubbles: true}));
    check("closed search hides all cards", cards() === 0);
    check("closed search explains the empty list",
      (document.getElementById("tc").textContent || "").includes("No closed pull request matches."));
    cq.value = "";
    cq.dispatchEvent(new Event("input", {bubbles: true}));
    check("closed search clears", cards() === closed.length);
  }

  const theme = document.getElementById("theme");
  const before = document.documentElement.dataset.theme;
  const labelBefore = theme.getAttribute("aria-label");
  theme.click();
  check("theme button toggles theme", document.documentElement.dataset.theme !== before);
  check("theme button updates its label", theme.getAttribute("aria-label") !== labelBefore);
  theme.click();
  check("theme button toggles back", document.documentElement.dataset.theme === before);

  const bell = document.getElementById("bell");
  const panel = document.getElementById("notif-panel");
  check("notification panel starts closed", panel.hidden);
  bell.click();
  check("bell opens the panel", !panel.hidden && bell.getAttribute("aria-expanded") === "true");
  document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true}));
  check("Escape closes the panel", panel.hidden && bell.getAttribute("aria-expanded") === "false");
  if ((DATA.attention || []).length) {
    bell.click();
    check("notification tabs drawn", document.querySelectorAll("#notif-tabs button").length === 4);
    const firstTab = document.querySelector("#notif-tabs button");
    firstTab.click();
    check("notification tab becomes active", firstTab.classList.contains("on"));
  }
  await checkControls(items);
}
</script>
"""

ERROR_PROBE = """
<script>
const failures = [];
window.addEventListener("error", e => failures.push("script error: " + e.message));
window.addEventListener("load", () => {
  setTimeout(() => {
    const text = document.getElementById("app").textContent || "";
    if (!text.includes("Could not read data.json")) failures.push("error message missing: " + text);
    if (!(document.getElementById("lede").textContent || "").includes("could not be loaded")) {
      failures.push("error lede missing");
    }
    if (!text.includes("Check your connection")) failures.push("offline hint missing: " + text);
    if (!text.includes("Try again")) failures.push("Try again button missing");
    fetch("/result", {method: "POST", body: JSON.stringify({case: "error", failures: failures})});
  }, 500);
});
</script>
"""


def find_browser():
    for name in BROWSERS:
        path = shutil.which(name)
        if path:
            return path
    return None


def build_site(tmp):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    (tmp / "index.html").write_text(html.replace("</body>", PROBE + "</body>"), encoding="utf-8")
    for name in ("data.json", "badge.svg", "card.svg"):
        (tmp / name).write_bytes((SITE / name).read_bytes())
    missing = tmp / "missing"
    missing.mkdir()
    (missing / "index.html").write_text(
        html.replace("</body>", ERROR_PROBE + "</body>"), encoding="utf-8")


def main():
    browser = find_browser()
    if not browser:
        print("browser test skipped: no Chrome or Chromium found")
        return 0
    missing = [name for name in ("index.html", "data.json", "badge.svg", "card.svg")
               if not (SITE / name).exists()]
    if missing:
        print("browser test failed: missing site files: " + ", ".join(missing))
        return 1
    results = {}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            size = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(size))
            results[data["case"]] = data.get("failures") or []
            self.send_response(204)
            self.end_headers()

    def wait_for(cases, timeout=40):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if cases <= set(results):
                return True
            time.sleep(0.1)
        return False

    with tempfile.TemporaryDirectory(prefix="mt-browser-") as tmp:
        tmp = Path(tmp)
        build_site(tmp)
        httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(tmp)))
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        port = httpd.server_address[1]
        try:
            for path, cases in (("index.html", {"page", "restored"}),
                                ("missing/index.html", {"error"})):
                profile = tempfile.mkdtemp(prefix="mt-chrome-")
                proc = subprocess.Popen(
                    [browser, "--headless=new", "--no-sandbox", "--disable-gpu",
                     "--disable-extensions", "--no-first-run", "--user-data-dir=" + profile,
                     "--window-size=1280,900", f"http://127.0.0.1:{port}/{path}"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    wait_for(cases)
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        proc.kill()
                    shutil.rmtree(profile, ignore_errors=True)
        finally:
            httpd.shutdown()

    failures = []
    for case in ("page", "restored", "error"):
        if case not in results:
            failures.append(f"{case}: the page did not finish the test")
        else:
            failures += [f"{case}: {item}" for item in results[case]]
    if failures:
        print("browser test failed:")
        for failure in failures:
            print("  " + failure)
        return 1
    print("browser test passed: queue filters, Clear filters, remembered filters, reload, "
          "copy summary, closed filters, theme, notifications, error state")
    return 0


if __name__ == "__main__":
    sys.exit(main())
