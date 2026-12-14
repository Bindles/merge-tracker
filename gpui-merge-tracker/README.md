# Make your first app with Rust and GPUI

This is a small native desktop app. It reads the merge tracker's `data.json`
and shows the author, four totals, and the highest-scoring merges in a window.

It is also a tutorial. You build the app one idea at a time: a window, a data
type, state, a layout, a list, and a button. The finished code is in
[`src/main.rs`](src/main.rs), and this page explains every part.

## Why GPUI?

[GPUI](https://github.com/zed-industries/gpui) is the GPU-accelerated UI
framework from the makers of [Zed](https://zed.dev). You describe the window
with Rust values, and GPUI paints it on the GPU. There is no web view, no
JavaScript bridge and no HTML. GPUI rebuilds a window only when its state
changes. This app is a small static list, so it has little work to do; the
framework is built for much larger element trees.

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
app to see the new numbers.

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

#[derive(Debug, Deserialize)]
struct Merge {
    repo: String,
    number: u64,
    title: String,
    score: f64,
}
```

Serde ignores the fields it does not know about, so the app keeps working when
the tracker adds new data. `u64` is an unsigned 64-bit integer; `f64` is a
floating-point number.

## Step 5: load the file and keep state

The window needs the file path, the data, and a place for an error message.
These two fields are exclusive: a read either succeeds or explains what went
wrong.

```rust
struct Tracker {
    path: String,
    data: Option<Data>,
    error: Option<String>,
}

impl Tracker {
    fn new(path: String) -> Self {
        let (data, error) = Self::read(&path);
        Self { path, data, error }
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
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let reload = reload_button(cx);
        let body = if let Some(data) = &self.data {
            dashboard(data, reload).into_any_element()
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

`into_any_element()` lets the two branches return the same type. `cx` is the
window's context; it creates the button listener in a moment.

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
small label:

```rust
fn stat(value: String, label: &'static str) -> impl IntoElement {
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

// In dashboard(data, reload):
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

`rgb(0xf7f7f5)` takes a 24-bit color. Changing these four values changes the
whole app.

## Step 7: draw the list

A merge list has one row per merge. Sort by score, keep the first eight, and
build a row for each one:

```rust
let mut merges: Vec<&Merge> = data.merges.iter().collect();
merges.sort_by(|a, b| b.score.total_cmp(&a.score));
merges.truncate(8);

let rows = merges.into_iter().map(|merge| {
    div()
        .flex()
        .items_center()
        .gap_4()
        .py_3()
        .border_b_1()
        .border_color(rgb(LINE))
        .child(div().w(px(230.)).text_sm().text_color(rgb(DIM)).truncate().child(merge.repo.clone()))
        .child(div().flex_1().truncate().child(merge.title.clone()))
        .child(div().text_sm().text_color(rgb(DIM)).child(format!("#{}", merge.number)))
        .child(div().w(px(52.)).text_right().font_weight(gpui::FontWeight::BOLD).child(format!("{:.1}", merge.score)))
});
```

The repo has a fixed width. The title uses `.flex_1()`, so it takes the rest of
the row, and `.truncate()` cuts it with an ellipsis instead of pushing the score
off the window. `.children(rows)` adds the whole iterator in one call.

`format_number` adds commas to the totals:

```rust
fn format_number(number: u64) -> String {
    let digits = number.to_string();
    let mut out = String::new();
    for (index, digit) in digits.chars().enumerate() {
        if index > 0 && (digits.len() - index) % 3 == 0 {
            out.push(',');
        }
        out.push(digit);
    }
    out
}
```

## Step 8: make the Reload button work

A GPUI button is a `div` with an id and an `on_click` handler. The `id` makes
it a stateful element that can receive input. `cx.listener` turns a method on
`Tracker` into a handler:

```rust
fn reload_button(cx: &mut Context<Tracker>) -> impl IntoElement {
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
}
```

The handler gets four values: the `Tracker`, the click event (unused here), the
window, and the context. It reads the file again and calls `cx.notify()`. That
tells GPUI the state changed, so it runs `render` again. Without `notify`, the
window keeps the old picture.

## Step 9: run it

```sh
cd gpui-merge-tracker
cargo run
```

You should see the author name, four totals, the top eight merges and a blue
Reload button. Run `python3 contributions/refresh.py` from the repository
root, then press Reload.

For a release build, use `cargo run --release`. Release builds are faster
after a longer first compile.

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

**Text looks wrong or missing.** Install fontconfig and a font package such as
`fonts-dejavu-core` on Linux.

## Next steps

- Add a search box and filter `merges` before you render it.
- Draw a small bar for each merge's score with `div().w(px(score))`.
- Open a merge in the browser from a click handler.
- Add a second window that shows the closed pull requests.

When you change the app, keep the loop: change state, call `cx.notify()`, and
let `render` describe the result. That is the whole pattern.
