# Make your first app with Rust and GPUI

This is a small native desktop app. It reads the merge tracker's `data.json`
and shows the author, four totals (merged, closed, lines changed, score), a
search box, and a scrollable list with three tabs: **Merged** (sorted by score
or newest first), **Closed** without merging, and **Waiting** on you. It is the
second app in this repository; the first is the web dashboard in
[`../contributions/`](../contributions/).

It does not show the notification panel, sync, or the share cards. Those live
in the web dashboard. See the open ideas in [`../TODO.md`](../TODO.md).

It is also a tutorial. You build the app one idea at a time: a window, a data
type, state, a layout, a search box, a scrollable list, and a button. The
finished code is in [`src/main.rs`](src/main.rs), and this page explains every
part.

## Why GPUI?

[GPUI](https://github.com/zed-industries/gpui) is the GPU-accelerated UI
framework from the makers of [Zed](https://zed.dev). You describe the window
with Rust values, and GPUI paints it on the GPU. There is no web view, no
JavaScript bridge and no HTML. GPUI rebuilds a window only when its state
changes. This app is small, so it has little work to do; the framework is built
for much larger element trees.

It is a good first app because the data is already a file. You do not need a
server, a database or an account.

## What you need

- Rust stable, installed with [rustup](https://rustup.rs).
- A desktop session. GPUI opens a real window, so a headless SSH session will
  not show it.
- On Linux, the development packages for the window system, input, GPU and
  fonts. On Ubuntu or Debian:

  ```sh
  sudo apt install build-essential clang cmake pkg-config \
    libxkbcommon-dev libwayland-dev libvulkan-dev libgbm-dev \
    libx11-xcb-dev libfontconfig1-dev libssl-dev
  ```

  Other distributions use the same libraries under their own package names.
  If a build script names a missing package, install its development package.

On macOS, install the Xcode command line tools:

```sh
xcode-select --install
```

On Windows, install the Visual Studio Build Tools with the "Desktop
development with C++" workload.

## Get the data

The app reads `data.json` from the merge tracker. A sample is already in this
folder. To use your own data, run the tracker in the repository root and copy
the result:

```sh
python3 contributions/refresh.py
cp contributions/site/public/data.json gpui-merge-tracker/data.json
```

The file is a snapshot. Run the tracker again and press **Reload data** in the
app to see the new numbers. The tracker now writes `data.json` as compact JSON
with only the fields the web page reads. It still holds the author, the build
time, the totals, and each merge's repo, number, title, score, merge date, and
reverted flag, so the app reads it without changes.

## Step 1: create the project

From the repository root:

```sh
cargo new gpui-merge-tracker
cd gpui-merge-tracker
```

This folder is already that project, so you can skip this step here. On your
own machine, `cargo new` creates `Cargo.toml` and `src/main.rs`.

## Step 2: add the dependencies

Open `Cargo.toml` and add:

```toml
[dependencies]
gpui = "0.3.0"
gpui_platform = "0.3.0"
serde = { version = "1", features = ["derive"] }
serde_json = "1"
```

- `gpui` is the UI framework.
- `gpui_platform` starts the right backend for your operating system.
- `serde` and `serde_json` turn the JSON file into Rust values.

## Step 3: open your first window

Replace `src/main.rs` with this. Run it with `cargo run`.

```rust
use gpui::{
    App, Bounds, Context, Window, WindowBounds, WindowOptions, div, prelude::*, px, size,
};
use gpui_platform::application;

struct Hello;

impl Render for Hello {
    fn render(&mut self, _window: &mut Window, _cx: &mut Context<Self>) -> impl IntoElement {
        div()
            .size_full()
            .bg(gpui::white())
            .p_8()
            .child("Hello, merge tracker!")
    }
}

fn main() {
    application().run(|cx: &mut App| {
        let bounds = Bounds::centered(None, size(px(600.), px(400.)), cx);
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                ..Default::default()
            },
            |_, cx| cx.new(|_| Hello),
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
```

What each part does:

- `application()` creates the GPUI application. `run` gives you an `App`.
- `Bounds::centered` makes a 600 by 400 window in the middle of the screen.
- `cx.new` creates an **entity**: a value that GPUI can render and update. The
  closure returns your state, here the unit struct `Hello`.
- `Render` says how to draw that state. It returns an element tree.
- `div()` is a flexbox container. `.size_full()` fills the window, `.bg()` sets
  the color, `.p_8()` adds 32 pixels of padding, and `.child()` adds text.
- `detach_and_log_err` keeps the window handle alive and logs an error instead
  of crashing if the window cannot open.

The first build compiles GPUI and its dependencies. It can take several
minutes. Later builds are much faster.

## Step 4: describe the data

The tracker writes a JSON object. The app only needs a few fields:

```json
{
  "author": "Bindles",
  "generated_at": "2026-12-14T01:24:00Z",
  "totals": {"merges": 32, "closed": 53, "lines": 5976, "files": 90, "score": 2143.6},
  "merges": [
    {"repo": "owner/project", "number": 42, "title": "fix: a bug", "score": 87.2}
  ]
}
```

Serde can build Rust values from it. The types go above `Tracker`:

```rust
use serde::Deserialize;

#[derive(Debug, Deserialize)]
struct Data {
    author: String,
    generated_at: String,
    totals: Totals,
    merges: Vec<Merge>,
}

#[derive(Debug, Deserialize)]
struct Totals {
    merges: u64,
    closed: u64,
    lines: u64,
    files: u64,
    score: f64,
}

#[derive(Clone, Debug, Deserialize)]
struct Merge {
    repo: String,
    number: u64,
    title: String,
    score: f64,
}
```

Serde ignores the fields it does not know about, so the app keeps working when
the tracker adds new data. `u64` is an unsigned 64-bit integer; `f64` is a
floating-point number. `Clone` is on `Merge` because the search creates a new
list of merges that match.

## Step 5: load the file and keep state

The window needs the file path, the data, and a place for an error message.
These two fields are exclusive: a read either succeeds or explains what went
wrong.

The app also keeps the search text, a focus handle for the search box, and a
scroll handle for the list:

```rust
use gpui::{FocusHandle, UniformListScrollHandle};

struct Tracker {
    path: String,
    data: Option<Data>,
    error: Option<String>,
    query: String,
    search_focus: FocusHandle,
    list_scroll: UniformListScrollHandle,
}

impl Tracker {
    fn new(path: String, cx: &mut Context<Self>) -> Self {
        let (data, error) = Self::read(&path);
        Self {
            path,
            data,
            error,
            query: String::new(),
            search_focus: cx.focus_handle(),
            list_scroll: UniformListScrollHandle::new(),
        }
    }

    fn read(path: &str) -> (Option<Data>, Option<String>) {
        match std::fs::read_to_string(path) {
            Ok(text) => match serde_json::from_str(&text) {
                Ok(data) => (Some(data), None),
                Err(error) => (None, Some(format!("Could not parse {path}: {error}"))),
            },
            Err(error) => (None, Some(format!("Could not read {path}: {error}"))),
        }
    }
}
```

`Option<T>` is Rust's "a value or nothing". Matching on it forces you to handle
the error case, so the app never panics just because a file is missing.

A `FocusHandle` is a name for one focusable element in the window. Keyboard
events go to the element with this handle. A `UniformListScrollHandle` stores
the scroll position of a list, so the app can also move the list to the top
when the search changes.

`data_path` makes the app work from this folder or from the repository root:

```rust
fn data_path() -> String {
    if let Some(path) = std::env::args().nth(1) {
        return path;
    }
    for candidate in [
        "data.json",
        "gpui-merge-tracker/data.json",
        "../contributions/site/public/data.json",
    ] {
        if Path::new(candidate).exists() {
            return candidate.to_string();
        }
    }
    "data.json".to_string()
}
```

The first command-line argument wins, so `cargo run -- path/to/data.json` works
too. Add `use std::path::Path;` at the top for `Path::new`.

## Step 6: draw the header and the totals

`render` builds one tree. The outer `div` fills the window; the rows inside it
use flexbox.

```rust
impl Render for Tracker {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let reload = reload_button(cx);
        let body = if let Some(data) = &self.data {
            self.dashboard(data, reload, window, cx).into_any_element()
        } else {
            error_card(&self.path, self.error.as_deref().unwrap_or(""), reload)
                .into_any_element()
        };

        div()
            .size_full()
            .bg(rgb(BG))
            .text_color(rgb(INK))
            .p_8()
            .child(body)
    }
}
```

`into_any_element()` lets the two branches return the same type. `dashboard`
is a method on `Tracker`, so it can read the search text and the focus handle.
It takes the window and the context because the search box needs both.

The header is a row with the author on the left and the button on the right:

```rust
div()
    .flex()
    .items_center()
    .justify_between()
    .child(
        div()
            .flex()
            .flex_col()
            .gap_1()
            .child(div().text_3xl().font_weight(gpui::FontWeight::BOLD).child(data.author.clone())),
    )
    .child(reload)
```

The four cards use a helper. Each card is a column with a big number and a
small label. Add `Div` to the `use gpui::{...}` list for the return type:

```rust
fn stat(value: String, label: &'static str) -> Div {
    div()
        .flex()
        .flex_col()
        .gap_1()
        .p_4()
        .rounded_lg()
        .bg(gpui::white())
        .border_1()
        .border_color(rgb(LINE))
        .child(div().text_2xl().child(value))
        .child(div().text_sm().text_color(rgb(DIM)).child(label))
}

// In Tracker::dashboard:
div().flex().gap_4().children([
    stat(format_number(data.totals.merges), "merged"),
    stat(format_number(data.totals.closed), "closed"),
    stat(format_number(data.totals.lines), "lines changed"),
    stat(format!("{:.0}", data.totals.score), "score"),
])
```

The colors are constants at the top of the file:

```rust
const BG: u32 = 0xf7f7f5;
const INK: u32 = 0x14161a;
const DIM: u32 = 0x6b7280;
const LINE: u32 = 0xe5e7eb;
const BLUE: u32 = 0x2563eb;
```

`rgb(0xf7f7f5)` takes a 24-bit color. Changing these five values changes the
whole app.

## Step 7: add a search box

GPUI has no ready-made text field in the core crate. A small search box is a
`div` that can take focus, listens for key presses, and draws the text itself.
That is enough for this app: it adds and removes characters at the end of the
line.

Add the search text and focus handle to `Tracker` (step 5 did this), then add
three methods:

```rust
impl Tracker {
    fn set_query(&mut self, query: String, cx: &mut Context<Self>) {
        self.query = query;
        self.list_scroll.scroll_to_item(0, ScrollStrategy::Top);
        cx.notify();
    }

    fn edit_query(&mut self, event: &KeyDownEvent, cx: &mut Context<Self>) {
        let key = &event.keystroke;
        let mut query = self.query.clone();
        if key.key == "escape" {
            query.clear();
        } else if key.key == "backspace" {
            query.pop();
        } else if key.key == "v"
            && !key.modifiers.alt
            && (key.modifiers.control || key.modifiers.platform)
        {
            if let Some(text) = cx.read_from_clipboard().and_then(|item| item.text()) {
                let text: String = text
                    .chars()
                    .map(|c| if c.is_control() { ' ' } else { c })
                    .collect();
                query.push_str(text.trim());
            }
        } else if let Some(text) = key.key_char.as_deref() {
            if !text.chars().any(char::is_control) {
                query.push_str(text);
            }
        } else if key.key == "space" {
            query.push(' ');
        }
        if query != self.query {
            self.set_query(query, cx);
        }
    }

    fn search_box(&self, window: &Window, cx: &mut Context<Self>) -> AnyElement {
        let focused = self.search_focus.is_focused(window);
        let placeholder = self.query.is_empty();

        let cursor = || div().w(px(2.)).h(px(18.)).bg(rgb(BLUE));
        let mut text = div().flex_1().flex().items_center().gap_1();
        if placeholder {
            if focused {
                text = text.child(cursor());
            }
            text = text.child(div().text_color(rgb(DIM)).child("repo, title, or #number"));
        } else {
            text = text.child(div().text_color(rgb(INK)).child(self.query.clone()));
            if focused {
                text = text.child(cursor());
            }
        }

        let action = if placeholder {
            div().text_sm().text_color(rgb(DIM)).child("Esc clears").into_any_element()
        } else {
            div()
                .id("clear-search")
                .cursor_pointer()
                .text_sm()
                .text_color(rgb(DIM))
                .child("Clear")
                .on_click(cx.listener(|this, _, window, cx| {
                    this.set_query(String::new(), cx);
                    window.focus(&this.search_focus, cx);
                }))
                .into_any_element()
        };

        div()
            .id("search")
            .role(Role::TextInput)
            .aria_label("Search merges")
            .aria_description("Filter merges by repository, title, or number")
            .track_focus(&self.search_focus)
            .on_key_down(cx.listener(|this, event: &KeyDownEvent, _, cx| {
                this.edit_query(event, cx);
            }))
            .flex()
            .items_center()
            .gap_3()
            .px_4()
            .py_3()
            .rounded_lg()
            .bg(gpui::white())
            .border_1()
            .border_color(if focused { rgb(BLUE) } else { rgb(LINE) })
            .child(div().text_sm().text_color(rgb(DIM)).child("Search"))
            .child(text)
            .child(action)
            .into_any_element()
    }
}
```

How the parts work:

- `.track_focus(&self.search_focus)` makes the row focusable and ties it to
  the handle. GPUI already moves focus to a tracked element when you click it.
  The blue border shows when it has focus.
- `.on_key_down` receives the keys. `event.keystroke.key` is the name of the
  key, such as `"backspace"` or `"escape"`.
- `key_char` is the character that the key produces. It already includes Shift
  and the keyboard layout, so `A` and `a` arrive correctly.
- Control-V and Command-V paste text from the clipboard. Control characters
  become spaces, so a pasted pull request title stays on one line.
- The narrow blue `div` is the cursor. It comes before the placeholder when
  the box is empty, and after your text when it is not. It has a fixed height,
  so it does not change the height of the search box.
- `set_query` puts the list back at the top and redraws the window. It runs
  only when the text changed, so a key that leaves the text alone does not
  redraw the list.
- The Clear button clears the text, moves the list to the top, and keeps the
  focus in the box.
- `.role` and `.aria_label` give the box a name for screen readers.

The app focuses the box at start. The window closure creates the `Tracker`,
reads its focus handle, and gives focus to it:

```rust
move |window, cx| {
    let tracker = cx.new(|cx| Tracker::new(path, cx));
    let focus = tracker.read(cx).search_focus.clone();
    window.focus(&focus, cx);
    tracker
}
```

This is a small text field. It has no arrow-key cursor movement, no text
selection, and no input method editor (IME) support. Paste works. A full
editor is much more code. A search box only needs to add and remove characters
at the end, so this version stays short.

Add these imports for the search box:

```rust
use gpui::{AnyElement, FocusHandle, KeyDownEvent, Role, ScrollStrategy};
```

## Step 8: draw every merge in a scrollable list

The first version showed only the top eight merges. The finished app shows all
of them and filters them by the search text. Start with the filter:

```rust
fn visible_merges(data: &Data, query: &str) -> Vec<Merge> {
    let needle = query.trim().to_lowercase();
    let mut merges: Vec<Merge> = data
        .merges
        .iter()
        .filter(|merge| {
            needle.is_empty()
                || merge.repo.to_lowercase().contains(&needle)
                || merge.title.to_lowercase().contains(&needle)
                || format!("#{}", merge.number).contains(&needle)
        })
        .cloned()
        .collect();
    merges.sort_by(|a, b| b.score.total_cmp(&a.score));
    merges
}
```

The search ignores case. It looks in the repository, the title, and the pull
request number. `"#2312"` and `"2312"` both find the same merge. The result is
sorted by score, highest first.

Each row has a fixed height, because the list measures the first row and uses
that height for every row:

```rust
fn merge_row(merge: &Merge) -> Div {
    div()
        .flex()
        .items_center()
        .gap_4()
        .h(px(44.))
        .border_b_1()
        .border_color(rgb(LINE))
        .child(div().w(px(230.)).text_sm().text_color(rgb(DIM)).truncate().child(merge.repo.clone()))
        .child(div().flex_1().truncate().child(merge.title.clone()))
        .child(div().text_sm().text_color(rgb(DIM)).child(format!("#{}", merge.number)))
        .child(div().w(px(52.)).text_right().font_weight(gpui::FontWeight::BOLD).child(format!("{:.1}", merge.score)))
}
```

The repo has a fixed width. The title uses `.flex_1()`, so it takes the rest of
the row, and `.truncate()` cuts it with an ellipsis instead of pushing the score
off the window.

Now build the list with `uniform_list`:

```rust
use gpui::uniform_list;

let merges = visible_merges(data, &self.query);
let count = merges.len();
let total = data.merges.len();

let rows = uniform_list("all-merges", count, move |range, _, _| {
    range.map(|index| merge_row(&merges[index])).collect::<Vec<_>>()
})
.track_scroll(&self.list_scroll)
.h_full();
```

`uniform_list` builds only the rows that are on screen. It needs three things:

1. An id, here `"all-merges"`.
2. The number of rows.
3. A closure that returns the rows for a range of indexes.

The closure must be `'static`, so it owns the filtered `merges` vector. GPUI
calls it again for each visible range while you scroll. `track_scroll` connects
the list to the handle from step 5, and `.h_full()` fills the space that the
parent gives it.

Put the list inside a card that uses the free height of the window:

```rust
div()
    .flex()
    .flex_col()
    .flex_1()
    .min_h(px(0.))
    .p_6()
    .rounded_lg()
    .bg(gpui::white())
    .border_1()
    .border_color(rgb(LINE))
    .child(
        div()
            .flex()
            .items_center()
            .justify_between()
            .pb_3()
            .child(div().text_sm().font_weight(gpui::FontWeight::BOLD).text_color(rgb(DIM)).child(if self.query.trim().is_empty() { "Every merge" } else { "Search results" }))
            .child(div().text_sm().text_color(rgb(DIM)).child(count_label)),
    )
    .child(div().flex_1().min_h(px(0.)).child(list_body))
```

`flex_1` makes the card take the space that the header, totals, and search box
do not use. `min_h(px(0.))` lets it shrink when the window is short. The inner
`div` gives the list a bounded height, which scrolling needs.

The header label shows the count and a scroll hint:

```rust
let count_label = if count > 8 {
    format!("{count} of {total} · scroll")
} else {
    format!("{count} of {total}")
};
```

When more than eight rows match, the label ends with `scroll`, so you know that
more rows are below. `uniform_list` has no scrollbar of its own.

`list_body` is either the list or a message:

```rust
let list_body = if count == 0 {
    div()
        .p_6()
        .text_sm()
        .text_color(rgb(DIM))
        .child(format!("No merge matches \"{}\". Press Esc to clear the search.", self.query.trim()))
        .into_any_element()
} else {
    rows.into_any_element()
};
```

The header shows `count of total`, so the search result is always clear. The
whole dashboard is a column with `.size_full()`, so the card has a height to
fill. Add `.gap_6()` to keep the sections apart. The full code also shows a
special message when the data file has no merges at all.

The full dashboard method is in [`src/main.rs`](src/main.rs). It is the same
code from steps 6 to 8, in one place. This version is correct. Step 10 makes
the search fast for large data sets.

## Step 9: make the Reload button work

A GPUI button is a `div` with an id and an `on_click` handler. The `id` makes
it a stateful element that can receive input. `cx.listener` turns a method on
`Tracker` into a handler:

```rust
fn reload_button(cx: &mut Context<Tracker>) -> AnyElement {
    div()
        .id("reload")
        .cursor_pointer()
        .px_4()
        .py_2()
        .rounded_md()
        .bg(rgb(BLUE))
        .text_color(gpui::white())
        .child("Reload data")
        .on_click(cx.listener(|this, _, _, cx| {
            let (data, error) = Tracker::read(&this.path);
            this.data = data;
            this.error = error;
            cx.notify();
        }))
        .into_any_element()
}
```

The handler gets four values: the `Tracker`, the click event (unused here), the
window, and the context. It reads the file again and calls `cx.notify()`. That
tells GPUI the state changed, so it runs `render` again. Without `notify`, the
window keeps the old picture.

The search text stays in `query` during a reload. The list is filtered again
with the new data, and the search box keeps the text that you typed.

`.id()` changes the type from `Div` to `Stateful<Div>`, so the function returns
`AnyElement` through `.into_any_element()`.

## Step 10: make the search fast

The first version searches well, but it does extra work on every redraw. For
each query it lowercases every repository and title, copies every match, and
sorts all matches again. The list is small here, but a real account can have
thousands of rows.

The finished app prepares the data once, then searches numbers (indexes)
instead of merge rows. A large file also gets a byte-trigram index; a small
file keeps the prepared scan. The behaviour is the same: the benchmark checks
that both paths find the same rows.

First, add a search field to `Merge` and build it when the file is read:

```rust
#[derive(Debug, Deserialize)]
struct Merge {
    repo: String,
    number: u64,
    title: String,
    score: f64,
    #[serde(skip)]
    search: String,
}

/// Build the search text and score order once, when the file is read.
fn prepare(mut data: Data) -> Data {
    for merge in &mut data.merges {
        let repo = merge.repo.to_lowercase();
        let title = merge.title.to_lowercase();
        // Unit separator between fields. A query with a space cannot match
        // across the repo and title, because the separator is not a space.
        merge.search = format!("{repo}\u{1f}{title}\u{1f}#{}", merge.number);
    }
    data.merges.sort_by(|a, b| b.score.total_cmp(&a.score));
    data
}
```

`#[serde(skip)]` fills `search` with an empty string. `prepare` fills it after
the JSON is read. `"#2312"` and `"2312"` still match because the number is in
the search text. The unit separator keeps the old field-by-field behavior, so
`"project3 fix"` cannot match across the repository and the title.

Next, return indexes instead of copied rows:

```rust
fn search_indices(data: &Data, query: &str) -> Vec<usize> {
    let needle = query.trim().to_lowercase();
    if needle.is_empty() {
        return (0..data.merges.len()).collect();
    }
    if needle.contains('\u{1f}') {
        return Vec::new();
    }
    scan_prepared(data, &needle)
}

fn scan_prepared(data: &Data, needle: &str) -> Vec<usize> {
    data.merges
        .iter()
        .enumerate()
        .filter(|(_, merge)| merge.search.contains(needle))
        .map(|(index, _)| index)
        .collect()
}
```

A `usize` is a number that indexes into a vector. The data is already sorted,
so this scan does not sort. An empty query returns every index. `scan_prepared`
is the fallback; the next section adds a faster path for large files.

Now store the data behind a shared pointer, and keep the indexes in the state:

```rust
use std::rc::Rc;

struct Tracker {
    path: String,
    data: Option<Rc<Data>>,
    error: Option<String>,
    query: String,
    visible: Rc<Vec<usize>>,
    search_focus: FocusHandle,
    list_scroll: UniformListScrollHandle,
}
```

`Rc<T>` is a reference-counted pointer. A clone of an `Rc` is one small
counter change, not a copy of the data. The list closure can own both `Rc`
values, so a redraw copies two pointers, not every merge.

A small helper builds the visible indexes in one place:

```rust
fn visible_for(data: &Option<Rc<Data>>, query: &str) -> Rc<Vec<usize>> {
    Rc::new(
        data.as_ref()
            .map(|data| search_indices(data, query))
            .unwrap_or_default(),
    )
}
```

`new` and `reload` call `prepare`; all three methods call `visible_for`:

```rust
fn new(path: String, cx: &mut Context<Self>) -> Self {
    let (data, error) = Self::read(&path);
    let data = data.map(prepare).map(Rc::new);
    let visible = visible_for(&data, "");
    Self {
        path,
        data,
        error,
        query: String::new(),
        visible,
        search_focus: cx.focus_handle(),
        list_scroll: UniformListScrollHandle::new(),
    }
}

fn set_query(&mut self, query: String, cx: &mut Context<Self>) {
    self.query = query;
    self.visible = visible_for(&self.data, &self.query);
    self.list_scroll.scroll_to_item(0, ScrollStrategy::Top);
    cx.notify();
}

fn reload(&mut self, cx: &mut Context<Self>) {
    let (data, error) = Self::read(&self.path);
    let data = data.map(prepare).map(Rc::new);
    let visible = visible_for(&data, &self.query);
    self.data = data;
    self.visible = visible;
    self.error = error;
    cx.notify();
}
```

The Reload button now calls `this.reload(cx)`, so a reload also prepares the
new data and applies the current search.

`dashboard` uses the cached indexes in the list:

```rust
let data = self.data.as_ref().expect("dashboard needs data").clone();
let visible = self.visible.clone();
let rows_data = data.clone();
let count = visible.len();

let rows = uniform_list("all-merges", count, move |range, _, _| {
    range
        .map(|index| merge_row(&rows_data.merges[visible[index]]))
        .collect::<Vec<_>>()
})
.track_scroll(&self.list_scroll)
.h_full();
```

The closure builds only the visible rows. It reads each merge by index and
copies only the ten or so rows that are on screen.

### Add a trigram index for large files

A scan is fast for a small file, but it touches every row. For 10,000 or more
rows, add a byte-trigram index. A query of three or more bytes contains at
least one trigram. If the trigram is absent, no row can match.

Add the index to `Data`:

```rust
#[serde(skip)]
search_index: Option<SearchIndex>,
```

`SearchIndex` stores one sorted pair for each trigram and row, plus the
prepared text in one buffer:

```rust
struct SearchIndex {
    entries: Vec<(u32, u32)>,
    haystack: String,
    starts: Vec<u32>,
}

const INDEX_MIN_ROWS: usize = 10_000;
const TRIGRAM_BYTES: usize = 3;
```

The build collects each row's unique trigrams, appends `(key, row)`, and sorts
by key and then row. A query picks the rarest trigram, does one binary search,
and checks only those rows. The final `contains` keeps the separator rules
exact. The haystack makes the candidate checks contiguous.

The full build and search are in [`src/main.rs`](src/main.rs). The dispatch is
small:

```rust
match &data.search_index {
    Some(index) => index.search(data, &needle),
    None => scan_prepared(data, &needle),
}
```

Rename the earlier `prepare` function to `prepare_unindexed`, then add a new
`prepare` wrapper that builds the index after the sort:

```rust
fn prepare(data: Data) -> Data {
    let mut data = prepare_unindexed(data);
    if data.merges.len() >= INDEX_MIN_ROWS {
        data.search_index = Some(SearchIndex::build(&data.merges));
    }
    data
}
```

Short queries and common trigrams use `SearchIndex::scan`, which reads the
haystack. A file under 10,000 rows uses `scan_prepared` and pays no index cost.
At 50,000 rows, the index costs 99.1 ms and 22.4 MB once; the search becomes
0.116 ms.

### The measured result

These numbers come from a release build on 50,000 generated demo merges, over
110 searches. They are the search code, not GPU frame time.

| | Time per search | Searches per second |
| --- | ---: | ---: |
| old: copy and sort every match | 9.117 ms | 110 |
| prepared scan | 2.850 ms | 351 |
| trigram index | 0.116 ms | 8,621 |

The median gain is **24.6x** over the prepared scan and **78.6x** over the old
path. These are medians of five release runs; the five runs ranged from 18.2x
to 26.2x vs the scan and 65.9x to 81.7x vs old. The first prepared-only pass
measured 5.841 ms to 0.623 ms (9.4x) on a quieter VM; the later set is slower in
absolute time, so compare paths from the same run.

Preparing the 50,000 rows costs 14.3 ms once. The index build costs 99.1 ms and
22.4 MB. On the real 32-merge demo file, one search takes **0.35 microseconds**
(0.00035 ms), and parsing plus preparing the file takes 0.07 ms. The demo is
below 10,000 rows, so it does not build an index.

Run the same test on your machine:

```sh
cargo run --release -- --bench
```

The app also uses a release profile that makes the binary smaller:

```toml
[profile.release]
lto = "thin"
codegen-units = 1
strip = true
```

On this machine, the release binary went from 17 MB to **11 MB**. This is a
size result, not a measured startup time. The benchmark above measures search
only. The benchmark code is in [`src/bench.rs`](src/bench.rs); it is not part
of the window.

See [`../PERFORMANCE.md`](../PERFORMANCE.md) for the full method and the page
fetch numbers for the web tracker.

### Keep the separator safe with a test

The separator is easy to break by accident. A later change could replace it
with a space, and a small data file would hide the problem. Seven unit tests
call `prepare`, `search_indices`, and `search_indices_scan` directly. They need
no window and no display.

The separator tests use a three-row data set; the index test adds seven rows.
A small helper returns `(repo, number)` values instead of internal indexes. The
test bodies are:

```rust
#[test]
fn prepare_puts_a_unit_separator_between_fields() {
    let data = demo_data();
    let merge = data.merges.iter().find(|merge| merge.number == 42).unwrap();
    assert_eq!(merge.search, "owner/project3\u{1f}fix a bug\u{1f}#42");
}

#[test]
fn empty_text_shows_every_merge_in_score_order() {
    let data = demo_data();
    assert_eq!(found(&data, "").len(), 3);
    assert_eq!(found(&data, "   "), found(&data, ""));
}

#[test]
fn number_query_finds_hash_and_bare_number() {
    let data = demo_data();
    assert_eq!(found(&data, "#2312"), found(&data, "2312"));
    assert_eq!(
        found(&data, "2312"),
        vec![("owner/other".to_string(), 2312)]
    );
}

#[test]
fn cross_field_query_does_not_match_across_fields() {
    let data = demo_data();
    // A space must not cross the separator.
    assert_eq!(found(&data, "project3 fix"), Vec::new());
    assert_eq!(found(&data, "only #2312"), Vec::new());
}

#[test]
fn separator_in_query_finds_nothing() {
    let data = demo_data();
    assert_eq!(found(&data, "\u{1f}"), Vec::new());
}

#[test]
fn prepare_adds_an_index_only_at_the_row_threshold() {
    assert!(prepare_with_index_min(demo_data(), 4)
        .search_index
        .is_none());
    assert!(prepare_with_index_min(demo_data(), 3)
        .search_index
        .is_some());
}

#[test]
fn the_index_returns_the_same_rows_as_the_scan() {
    let mut data = demo_data();
    for i in 0..7 {
        data.merges
            .push(row("filler/repo", 100 + i, "filler entry", 0.0));
    }
    data = prepare(data);
    data.search_index = Some(SearchIndex::build(&data.merges));
    for query in ["", "f", "fix", "docs", "#2312", "project3 fix", "\u{1f}"] {
        assert_eq!(found(&data, query), found_scan(&data, query), "query {query:?}");
    }
}
```

`demo_data` builds the three rows and calls `prepare`. `found` maps the result
indexes back to `(repo, number)` values; `found_scan` does the same for
`search_indices_scan`. The full helpers are at the bottom of
[`src/main.rs`](src/main.rs).

The threshold test uses the same three rows with a minimum of 4 and 3, so it
checks the automatic branch without a 10,000-row fixture. `prepare_with_index_min`
is the small helper that lets the test choose the minimum. The last test adds
seven filler rows, builds the index by hand, and compares both paths. The full
list has 17 queries: empty, one and two characters, numbers, a cross-field
query, a separator query, and no match. It catches a candidate range that is
too small, or a final check that was removed.

Run the tests with:

```sh
cargo test
```

The test build still compiles GPUI, so the first run is slow. It does not open
a window.

Read [`../BLOG.md`](../BLOG.md) for the measured story and
[`../HOW_IT_WORKS.md`](../HOW_IT_WORKS.md) for the full search contract.

## Step 11: run it

Run the search tests first:

```sh
cd gpui-merge-tracker
cargo test
```

They do not open a window. Then start the app:

```sh
cargo run
```

You should see the author name, four totals, a search box, and every merge in a
scrollable list. The cursor starts in the search box. Type part of a repository
name, a title, or a pull request number, and the list filters as you type. Press
Esc or click Clear to show every merge again.

Run `python3 contributions/refresh.py` from the repository root, then press
**Reload data**. The totals and the list update, and your search text stays.

For a release build, use `cargo run --release`. Release builds are faster
after a longer first compile. To print the benchmark numbers, run
`cargo run --release -- --bench`. To check the search rules without a window,
run `cargo test`.

To use another file:

```sh
cargo run -- ../contributions/site/public/data.json
```

## How the pieces fit

| GPUI idea | In this app |
| --- | --- |
| `Application` | starts the event loop and the window |
| entity | `Tracker`, created with `cx.new` |
| `Render` | turns `Tracker` into elements |
| `Context<Tracker>` | creates listeners and calls `cx.notify()` |
| elements | `div`, text, `px`, colors |
| flexbox | rows with `.flex()`, columns with `.flex_col()` |
| `FocusHandle` | gives the search box the keyboard |
| `on_key_down` | reads typed characters and Backspace |
| `uniform_list` | builds only the visible merge rows |
| `UniformListScrollHandle` | resets the list to the top when the search changes |
| `Rc<Data>` and `Rc<Vec<usize>>` | share data and indexes without copying rows |
| `prepare` | builds search text, score order, and the index for large files |
| `prepare_with_index_min` | the same prepare with a testable threshold |
| `SearchIndex` | byte-trigram ranges and a contiguous haystack |
| `INDEX_MIN_ROWS` | 10,000; smaller files use the scan |
| unit separator `U+001F` | keeps a query from matching across repo, title, and number |
| `#[cfg(test)]` tests | check the search without a window |

GPUI keeps the entity alive and rebuilds only the changed window. The element
tree is cheap to build; the GPU does the painting.

## Troubleshooting

**`failed to run custom build command` for xkbcommon, wayland or Vulkan.**
A Linux development package is missing. Install the packages in "What you
need", then run `cargo clean` and `cargo run` again. `pkg-config --libs
xkbcommon wayland-client vulkan` should print flags when the packages are
found.

**`No data yet`.** The app could not find `data.json`. Run it from this folder,
or pass the path after `--`.

**The window does not open over SSH.** GPUI needs a display. Use a desktop
session, or connect with X11 forwarding and set `DISPLAY`.

**The first build is slow.** GPUI is a large dependency. The second build uses
the cache.

**Typing does nothing.** Click the search box. It needs focus before it can
receive keys. The app focuses it at start, but the window manager may not give
the window focus.

**The list does not scroll.** Move the mouse wheel or trackpad over the list.
If it still does not move, make the window taller. The list uses the free
height below the header, totals, and search box. A very short window leaves
little room for rows.

**Text looks wrong or missing.** Install fontconfig and a font package such as
`fonts-dejavu-core` on Linux.

## What the app does now, and what is open

What works: reading `data.json` (or a path you pass), the four totals, three
tabs (**Merged**, **Closed**, **Waiting**) with their own row counts, the merged
list in score order or newest merge first via the **Sort** button,
case-insensitive search across repo, title, and `#number` (on the active tab),
Esc to clear, Clear button, Up and Down to pick a row and Enter or a click to
open that pull request in your browser, **Copy summary** for a one-line
clipboard summary, Reload data with a status line under the list, a `reverted`
tag on reverted merges, remembered search text, sort choice, and tab (saved to
`~/.config/merge-tracker/gpui-state.json`, under `$XDG_CONFIG_HOME` when set),
the empty and error cards, and the trigram index for files with 10,000 or more
merges. The closed rows show repo, title, reason, close date, and number; the
waiting rows show repo, next action, kind, who it waits on, and number. The 10
tests run without a window: `cargo test`. The benchmark runs without a window:
`cargo run --release -- --bench`.

Open ideas, not built yet (also in [`../TODO.md`](../TODO.md)):

- A notification panel like the web dashboard; today the app reads the data
  snapshot and does not track read, snooze, or dismiss state.

When you change the app, keep the loop: change state, call `cx.notify()`, and
let `render` describe the result. That is the whole pattern.
