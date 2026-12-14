//! A small GPUI app: show the merge tracker's data.json as a native window.
//!
//! Run it from this folder:
//!   cargo run
//! Or pass a data file:
//!   cargo run -- ../contributions/site/public/data.json
//!
//! The tutorial that explains every part is in README.md.

use std::path::Path;

use gpui::{
    App, Bounds, Context, Window, WindowBounds, WindowOptions, div, prelude::*, px, rgb, size,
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

#[derive(Debug, Deserialize)]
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

impl Render for Tracker {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let reload = reload_button(cx);
        let body = if let Some(data) = &self.data {
            dashboard(data, reload).into_any_element()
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

fn dashboard(data: &Data, reload: impl IntoElement) -> impl IntoElement {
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
    });

    let built = data.generated_at.replace('T', " ");
    let built = built.trim_end_matches('Z');

    div()
        .flex()
        .flex_col()
        .gap_6()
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
        .child(
            div()
                .flex()
                .flex_col()
                .p_6()
                .rounded_lg()
                .bg(gpui::white())
                .border_1()
                .border_color(rgb(LINE))
                .child(
                    div()
                        .text_sm()
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(rgb(DIM))
                        .child("Top merges by score"),
                )
                .children(rows),
        )
        .child(
            div()
                .text_sm()
                .text_color(rgb(DIM))
                .child("Read from data.json. Run the tracker again, then press Reload."),
        )
}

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

fn error_card(path: &str, error: &str, reload: impl IntoElement) -> impl IntoElement {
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
            move |_, cx| cx.new(|_| Tracker::new(path)),
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
