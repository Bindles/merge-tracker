//! A small GPUI app: show the merge tracker's data.json as a native window.
//!
//! Run it from this folder:
//!   cargo run
//! Or pass a data file:
//!   cargo run -- ../contributions/site/public/data.json
//!
//! Type in the search box to filter merges by repository, title, or number.
//! The tutorial that explains every part is in README.md.

use std::path::Path;

use gpui::{
    AnyElement, App, Bounds, Context, Div, FocusHandle, KeyDownEvent, Role, ScrollStrategy,
    UniformListScrollHandle, Window, WindowBounds, WindowOptions, div, prelude::*, px, rgb, size,
    uniform_list,
};
use gpui_platform::application;
use serde::Deserialize;

const BG: u32 = 0xf7f7f5;
const INK: u32 = 0x14161a;
const DIM: u32 = 0x6b7280;
const LINE: u32 = 0xe5e7eb;
const BLUE: u32 = 0x2563eb;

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

/// Everything the window needs. `data` and `error` are exclusive: a read
/// either produces a data set or a message that says what went wrong.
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

    /// Change the search text. The list goes back to the top and the window
    /// redraws only when the text really changed.
    fn set_query(&mut self, query: String, cx: &mut Context<Self>) {
        self.query = query;
        self.list_scroll.scroll_to_item(0, ScrollStrategy::Top);
        cx.notify();
    }

    /// Add, remove, paste, or clear text. `key_char` is the character that the
    /// key produces, so it already includes Shift and the keyboard layout.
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
            div()
                .text_sm()
                .text_color(rgb(DIM))
                .child("Esc clears")
                .into_any_element()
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

    fn dashboard(
        &self,
        data: &Data,
        reload: impl IntoElement,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Div {
        let merges = visible_merges(data, &self.query);
        let count = merges.len();
        let total = data.merges.len();
        let heading = if self.query.trim().is_empty() {
            "Every merge"
        } else {
            "Search results"
        };
        let count_label = if count > 8 {
            format!("{count} of {total} · scroll")
        } else {
            format!("{count} of {total}")
        };

        let rows = uniform_list("all-merges", count, move |range, _, _| {
            range
                .map(|index| merge_row(&merges[index]))
                .collect::<Vec<_>>()
        })
        .track_scroll(&self.list_scroll)
        .h_full();

        let list_body = if count == 0 {
            div()
                .p_6()
                .text_sm()
                .text_color(rgb(DIM))
                .child(if self.query.trim().is_empty() {
                    "No merges in this data file.".to_string()
                } else {
                    format!(
                        "No merge matches \"{}\". Press Esc to clear the search.",
                        self.query.trim()
                    )
                })
                .into_any_element()
        } else {
            rows.into_any_element()
        };

        let built = data.generated_at.replace('T', " ");
        let built = built.trim_end_matches('Z');

        div()
            .flex()
            .flex_col()
            .gap_6()
            .size_full()
            .child(
                div()
                    .flex()
                    .items_center()
                    .justify_between()
                    .child(
                        div()
                            .flex()
                            .flex_col()
                            .gap_1()
                            .child(
                                div()
                                    .text_3xl()
                                    .font_weight(gpui::FontWeight::BOLD)
                                    .child(data.author.clone()),
                            )
                            .child(div().text_sm().text_color(rgb(DIM)).child(format!(
                                "{} merged · {} closed · {} lines changed · {} files · built {}",
                                format_number(data.totals.merges),
                                format_number(data.totals.closed),
                                format_number(data.totals.lines),
                                format_number(data.totals.files),
                                built,
                            ))),
                    )
                    .child(reload),
            )
            .child(div().flex().gap_4().children([
                stat(format_number(data.totals.merges), "merged"),
                stat(format_number(data.totals.closed), "closed"),
                stat(format_number(data.totals.lines), "lines changed"),
                stat(format!("{:.0}", data.totals.score), "score"),
            ]))
            .child(self.search_box(window, cx))
            .child(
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
                            .child(
                                div()
                                    .text_sm()
                                    .font_weight(gpui::FontWeight::BOLD)
                                    .text_color(rgb(DIM))
                                    .child(heading),
                            )
                            .child(div().text_sm().text_color(rgb(DIM)).child(count_label)),
                    )
                    .child(div().flex_1().min_h(px(0.)).child(list_body)),
            )
            .child(
                div()
                    .text_sm()
                    .text_color(rgb(DIM))
                    .child("Read from data.json. Run the tracker again, then press Reload."),
            )
    }
}

impl Render for Tracker {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let reload = reload_button(cx);
        let body = if let Some(data) = &self.data {
            self.dashboard(data, reload, window, cx).into_any_element()
        } else {
            error_card(
                &self.path,
                self.error.as_deref().unwrap_or("The file is empty."),
                reload,
            )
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

/// Search is case-insensitive. It looks at the repository, the title, and the
/// pull request number, so "#2312" and "2312" both work.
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

/// Each row has a fixed height, because `uniform_list` measures the first row
/// and uses that height for every row.
fn merge_row(merge: &Merge) -> Div {
    div()
        .flex()
        .items_center()
        .gap_4()
        .h(px(44.))
        .border_b_1()
        .border_color(rgb(LINE))
        .child(
            div()
                .w(px(230.))
                .text_sm()
                .text_color(rgb(DIM))
                .truncate()
                .child(merge.repo.clone()),
        )
        .child(div().flex_1().truncate().child(merge.title.clone()))
        .child(
            div()
                .text_sm()
                .text_color(rgb(DIM))
                .child(format!("#{}", merge.number)),
        )
        .child(
            div()
                .w(px(52.))
                .text_right()
                .font_weight(gpui::FontWeight::BOLD)
                .child(format!("{:.1}", merge.score)),
        )
}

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

fn error_card(path: &str, error: &str, reload: impl IntoElement) -> Div {
    div()
        .flex()
        .flex_col()
        .gap_4()
        .p_6()
        .rounded_lg()
        .bg(gpui::white())
        .border_1()
        .border_color(rgb(LINE))
        .child(div().text_xl().child("No data yet"))
        .child(
            div()
                .text_sm()
                .text_color(rgb(DIM))
                .child(format!("Looked for {path}.")),
        )
        .child(
            div()
                .text_sm()
                .text_color(rgb(0xb91c1c))
                .child(error.to_string()),
        )
        .child(
            div()
                .text_sm()
                .child("Run the web tracker, copy data.json into this folder, or pass a path: cargo run -- path/to/data.json"),
        )
        .child(reload)
}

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

/// 5976 -> "5,976". A small detail that makes the numbers easy to read.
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

fn main() {
    let path = data_path();
    application().run(move |cx: &mut App| {
        let bounds = Bounds::centered(None, size(px(1000.), px(800.)), cx);
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                ..Default::default()
            },
            move |window, cx| {
                let tracker = cx.new(|cx| Tracker::new(path, cx));
                let focus = tracker.read(cx).search_focus.clone();
                window.focus(&focus, cx);
                tracker
            },
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
