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
use std::rc::Rc;

use gpui::{
    AnyElement, App, Bounds, Context, Div, FocusHandle, KeyDownEvent, Role, ScrollStrategy,
    UniformListScrollHandle, Window, WindowBounds, WindowOptions, div, prelude::*, px, rgb, size,
    uniform_list,
};
use gpui_platform::application;
use serde::Deserialize;

mod bench;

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
    /// Only built for large files. It turns a 3+ byte query into a small
    /// candidate range, then the search checks each candidate.
    #[serde(skip)]
    search_index: Option<SearchIndex>,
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
    #[serde(default)]
    merged_at: String,
    #[serde(default)]
    reverted: bool,
    /// Lower-case search text, with one separator between each field. It is
    /// built once, not on every key press.
    #[serde(skip)]
    search: String,
}

/// Rows are small, so the index uses byte trigrams. A query of three or more
/// bytes must contain at least one trigram, so a missing trigram proves that
/// no row can match. The search picks the rarest trigram and checks only those
/// rows. Short queries use a scan.
struct SearchIndex {
    /// `(trigram, row)` pairs, sorted by trigram and then row. A query range
    /// is one contiguous slice in row order, so it needs one binary search.
    entries: Vec<(u32, u32)>,
    /// All prepared row text in one buffer. A candidate row is a slice here,
    /// so checking a few thousand candidates does not chase 50,000 separate
    /// heap allocations.
    haystack: String,
    /// Start of each row in `haystack`, plus one end sentinel.
    starts: Vec<u32>,
}

impl std::fmt::Debug for SearchIndex {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("SearchIndex")
            .field("entries", &self.entries.len())
            .field("haystack_bytes", &self.haystack.len())
            .finish()
    }
}

/// Build the index only when a scan is large enough to feel slow. A small file
/// keeps its 0.07 ms load time.
const INDEX_MIN_ROWS: usize = 10_000;
const TRIGRAM_BYTES: usize = 3;

impl SearchIndex {
    fn build(merges: &[Merge]) -> Self {
        let mut entries = Vec::with_capacity(merges.len() * 52);
        let mut haystack =
            String::with_capacity(merges.iter().map(|merge| merge.search.len()).sum());
        let mut starts = Vec::with_capacity(merges.len() + 1);
        let mut keys = Vec::new();
        for (row, merge) in merges.iter().enumerate() {
            starts.push(haystack.len() as u32);
            haystack.push_str(&merge.search);
            let bytes = merge.search.as_bytes();
            if bytes.len() < TRIGRAM_BYTES {
                continue;
            }
            keys.clear();
            keys.extend(bytes.windows(TRIGRAM_BYTES).map(trigram));
            keys.sort_unstable();
            keys.dedup();
            let row = row as u32;
            entries.extend(keys.iter().map(|&key| (key, row)));
        }
        starts.push(haystack.len() as u32);
        entries.sort_unstable();
        entries.shrink_to_fit();
        Self {
            entries,
            haystack,
            starts,
        }
    }

    /// Allocated bytes for the three buffers, not only the used length.
    fn memory_bytes(&self) -> usize {
        self.entries.capacity() * std::mem::size_of::<(u32, u32)>()
            + self.haystack.capacity()
            + self.starts.capacity() * std::mem::size_of::<u32>()
    }

    /// Scan the contiguous buffer. It returns rows in score order.
    fn scan(&self, needle: &str) -> Vec<usize> {
        let rows = self.starts.len().saturating_sub(1);
        (0..rows)
            .filter(|&row| {
                let start = self.starts[row] as usize;
                let end = self.starts[row + 1] as usize;
                self.haystack[start..end].contains(needle)
            })
            .collect()
    }

    fn range(&self, key: u32) -> &[(u32, u32)] {
        let start = self.entries.partition_point(|&(k, _)| k < key);
        let end = self.entries.partition_point(|&(k, _)| k <= key);
        &self.entries[start..end]
    }

    fn search(&self, data: &Data, needle: &str) -> Vec<usize> {
        let bytes = needle.as_bytes();
        if bytes.len() < TRIGRAM_BYTES {
            return self.scan(needle);
        }
        let mut best: Option<&[(u32, u32)]> = None;
        for window in bytes.windows(TRIGRAM_BYTES) {
            let range = self.range(trigram(window));
            if range.is_empty() {
                return Vec::new();
            }
            if best.is_none_or(|best| range.len() < best.len()) {
                best = Some(range);
            }
        }
        let Some(range) = best else {
            return Vec::new();
        };
        // A common trigram can cover most rows. The scan is smaller than
        // collecting the whole candidate list.
        if range.len() * 4 > data.merges.len() {
            return self.scan(needle);
        }
        // The range is already in row order and has one entry per row.
        let mut rows: Vec<usize> = range.iter().map(|&(_, row)| row as usize).collect();
        rows.retain(|&row| {
            let start = self.starts[row] as usize;
            let end = self.starts[row + 1] as usize;
            self.haystack[start..end].contains(needle)
        });
        rows
    }
}

fn trigram(window: &[u8]) -> u32 {
    ((window[0] as u32) << 16) | ((window[1] as u32) << 8) | window[2] as u32
}

/// Everything the window needs. `data` and `error` are exclusive: a read
/// either produces a data set or a message that says what went wrong.
///
/// `visible` holds indexes into `data.merges`, so a search does not copy the
/// merge rows. Both values use `Rc`, so a redraw clones only a pointer.
/// The search text and sort choice that the app remembers between runs.
#[derive(serde::Serialize, serde::Deserialize, Default)]
struct SavedView {
    #[serde(default)]
    query: String,
    #[serde(default)]
    by_date: bool,
}

fn state_path() -> Option<std::path::PathBuf> {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .map(std::path::PathBuf::from)
        .or_else(|| {
            std::env::var_os("HOME").map(|home| std::path::PathBuf::from(home).join(".config"))
        })
        .or_else(|| std::env::var_os("APPDATA").map(std::path::PathBuf::from))?;
    Some(base.join("merge-tracker").join("gpui-state.json"))
}

fn load_view() -> SavedView {
    state_path()
        .and_then(|path| std::fs::read_to_string(path).ok())
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_default()
}

fn save_view(view: &SavedView) {
    if let Some(path) = state_path() {
        if let Some(dir) = path.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let _ = std::fs::write(path, serde_json::to_string(view).unwrap_or_default());
    }
}

struct Tracker {
    path: String,
    data: Option<Rc<Data>>,
    error: Option<String>,
    query: String,
    visible: Rc<Vec<usize>>,
    selected: Option<usize>,
    by_date: bool,
    notice: Option<String>,
    search_focus: FocusHandle,
    list_scroll: UniformListScrollHandle,
}

impl Tracker {
    fn new(path: String, cx: &mut Context<Self>) -> Self {
        let (data, error) = Self::read(&path);
        let data = data.map(prepare).map(Rc::new);
        let saved = load_view();
        let visible = visible_sorted(&data, &saved.query, saved.by_date);
        Self {
            path,
            data,
            error,
            query: saved.query,
            visible,
            selected: None,
            by_date: saved.by_date,
            notice: None,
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

    fn reload(&mut self, cx: &mut Context<Self>) {
        let (data, error) = Self::read(&self.path);
        let data = data.map(prepare).map(Rc::new);
        let visible = visible_sorted(&data, &self.query, self.by_date);
        self.data = data;
        self.visible = visible;
        self.selected = None;
        self.error = error;
        self.notice = Some(if self.error.is_none() {
            format!(
                "Reloaded {} merges from {}.",
                self.data.as_ref().map(|data| data.merges.len()).unwrap_or(0),
                self.path
            )
        } else {
            "Reload failed. Check the file and try Reload data again.".to_string()
        });
        cx.notify();
    }

    /// Change the search text. The list goes back to the top and the window
    /// redraws only when the text really changed.
    fn set_query(&mut self, query: String, cx: &mut Context<Self>) {
        self.query = query;
        self.visible = visible_sorted(&self.data, &self.query, self.by_date);
        self.selected = None;
        self.list_scroll.scroll_to_item(0, ScrollStrategy::Top);
        save_view(&SavedView {
            query: self.query.clone(),
            by_date: self.by_date,
        });
        cx.notify();
    }

    /// Move the selected row with the Up and Down keys.
    fn move_selection(&mut self, step: isize, cx: &mut Context<Self>) {
        let count = self.visible.len();
        if count == 0 {
            self.selected = None;
            cx.notify();
            return;
        }
        let next = match self.selected {
            None if step > 0 => 0,
            None => count - 1,
            Some(index) => (index as isize + step).clamp(0, count as isize - 1) as usize,
        };
        self.selected = Some(next);
        self.list_scroll
            .scroll_to_item(next, ScrollStrategy::Center);
        cx.notify();
    }

    /// Open the selected row's pull request in the default browser.
    fn open_selected(&mut self, cx: &mut Context<Self>) {
        let Some(index) = self.selected else {
            return;
        };
        let Some(data) = self.data.as_ref() else {
            return;
        };
        let Some(&row) = self.visible.get(index) else {
            return;
        };
        let merge = &data.merges[row];
        let url = format!("https://github.com/{}/pull/{}", merge.repo, merge.number);
        let spawned = if cfg!(target_os = "macos") {
            std::process::Command::new("open").arg(&url).spawn()
        } else if cfg!(target_os = "windows") {
            std::process::Command::new("cmd")
                .args(["/C", "start", "", &url])
                .spawn()
        } else {
            std::process::Command::new("xdg-open").arg(&url).spawn()
        };
        self.notice = Some(if spawned.is_ok() {
            format!("Opened {}#{} in the browser.", merge.repo, merge.number)
        } else {
            "Could not open a browser. Select the row again and check xdg-open.".to_string()
        });
        cx.notify();
    }

    /// Switch between score order and newest merge first.
    fn toggle_sort(&mut self, cx: &mut Context<Self>) {
        self.by_date = !self.by_date;
        self.visible = visible_sorted(&self.data, &self.query, self.by_date);
        self.selected = None;
        self.list_scroll.scroll_to_item(0, ScrollStrategy::Top);
        save_view(&SavedView {
            query: self.query.clone(),
            by_date: self.by_date,
        });
        self.notice = Some(if self.by_date {
            "Sorted by newest merge first.".to_string()
        } else {
            "Sorted by score, highest first.".to_string()
        });
        cx.notify();
    }

    /// Copy a short plain-text summary to the clipboard.
    fn copy_summary(&mut self, cx: &mut Context<Self>) {
        if let Some(data) = self.data.as_ref() {
            cx.write_to_clipboard(gpui::ClipboardItem::new_string(summary_text(data)));
            self.notice = Some("Summary copied to the clipboard.".to_string());
        }
        cx.notify();
    }

    /// Add, remove, paste, or clear text. `key_char` is the character that the
    /// key produces, so it already includes Shift and the keyboard layout.
    fn edit_query(&mut self, event: &KeyDownEvent, cx: &mut Context<Self>) {
        let key = &event.keystroke;
        if key.key == "down" {
            self.move_selection(1, cx);
            return;
        }
        if key.key == "up" {
            self.move_selection(-1, cx);
            return;
        }
        if key.key == "enter" {
            self.open_selected(cx);
            return;
        }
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
        reload: impl IntoElement,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Div {
        let data = self.data.as_ref().expect("dashboard needs data").clone();
        let visible = self.visible.clone();
        let rows_data = data.clone();
        let count = visible.len();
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

        let selected_row = self.selected;
        let rows = uniform_list("all-merges", count, move |range, _, _| {
            range
                .map(|index| {
                    merge_row(
                        &rows_data.merges[visible[index]],
                        selected_row == Some(index),
                    )
                })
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
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .gap_3()
                            .child(
                                div()
                                    .id("sort")
                                    .cursor_pointer()
                                    .px_3()
                                    .py_2()
                                    .rounded_md()
                                    .border_1()
                                    .border_color(rgb(LINE))
                                    .bg(gpui::white())
                                    .text_sm()
                                    .child(if self.by_date {
                                        "Sort: newest first"
                                    } else {
                                        "Sort: score"
                                    })
                                    .on_click(cx.listener(|this, _, _, cx| this.toggle_sort(cx))),
                            )
                            .child(
                                div()
                                    .id("copy-summary")
                                    .cursor_pointer()
                                    .px_3()
                                    .py_2()
                                    .rounded_md()
                                    .border_1()
                                    .border_color(rgb(LINE))
                                    .bg(gpui::white())
                                    .text_sm()
                                    .child("Copy summary")
                                    .on_click(cx.listener(|this, _, _, cx| this.copy_summary(cx))),
                            )
                            .child(reload),
                    ),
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
                    .child(match &self.notice {
                        Some(text) => text.clone(),
                        None => "Read from data.json. Press Reload after a new build. Up and Down pick a row; Enter opens it.".to_string(),
                    }),
            )
    }
}

impl Render for Tracker {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let reload = reload_button(cx);
        let body = if self.data.is_some() {
            self.dashboard(reload, window, cx).into_any_element()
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

/// Build the lowercase fields and the score order once, when the file is read.
/// A large file also gets a trigram index for the search.
fn prepare(data: Data) -> Data {
    prepare_with_index_min(data, INDEX_MIN_ROWS)
}

/// The same prepare with a caller-chosen threshold. Tests use a small value.
fn prepare_with_index_min(data: Data, min_rows: usize) -> Data {
    let mut data = prepare_unindexed(data);
    data.search_index = None;
    if data.merges.len() >= min_rows {
        data.search_index = Some(SearchIndex::build(&data.merges));
    }
    data
}

/// The text and sort work, without the index. The benchmark uses this to
/// compare the prepared scan with the indexed path.
fn prepare_unindexed(mut data: Data) -> Data {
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

/// Search is case-insensitive. It looks at the repository, the title, and the
/// pull request number, so "#2312" and "2312" both work.
///
/// The unit separator between fields keeps the old field-by-field behaviour. A
/// query like "project3 fix" does not match a repository ending in "project3"
/// and a title starting with "fix".
///
/// The result holds indexes, not merge rows. A large file uses its trigram
/// index to check a small set of rows; a small file scans the prepared text.
fn search_indices(data: &Data, query: &str) -> Vec<usize> {
    let needle = query.trim().to_lowercase();
    if needle.is_empty() {
        return (0..data.merges.len()).collect();
    }
    // U+001F cannot appear in a GitHub repository name or title. If a query
    // has one, no field can contain it.
    if needle.contains('\u{1f}') {
        return Vec::new();
    }
    match &data.search_index {
        Some(index) => index.search(data, &needle),
        None => scan_prepared(data, &needle),
    }
}

/// The same search without the index. Tests and the benchmark use it to prove
/// that the index returns the same rows.
fn search_indices_scan(data: &Data, query: &str) -> Vec<usize> {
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

/// The one place that builds the visible indexes for a data set and query.
/// Search results stay in score order, or newest merge first when `by_date` is set.
fn visible_sorted(data: &Option<Rc<Data>>, query: &str, by_date: bool) -> Rc<Vec<usize>> {
    let mut indexes = match data.as_ref() {
        Some(data) => search_indices(data, query),
        None => Vec::new(),
    };
    if by_date {
        if let Some(data) = data.as_ref() {
            indexes.sort_by(|a, b| {
                let left = &data.merges[*a];
                let right = &data.merges[*b];
                right.merged_at.cmp(&left.merged_at)
            });
        }
    }
    Rc::new(indexes)
}

/// Each row has a fixed height, because `uniform_list` measures the first row
/// and uses that height for every row.
fn merge_row(merge: &Merge, selected: bool) -> Div {
    let row = div()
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
                .w(px(64.))
                .text_xs()
                .text_color(rgb(DIM))
                .child(if merge.reverted { "reverted" } else { "" }),
        )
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
        );
    if selected {
        row.bg(rgb(0xeef4ff))
    } else {
        row
    }
}

/// A one-line summary for the clipboard.
fn summary_text(data: &Data) -> String {
    format!(
        "{}: {} merged pull requests, {} closed without a merge, {} lines changed, {} files touched, score {:.0}.",
        data.author,
        format_number(data.totals.merges),
        format_number(data.totals.closed),
        format_number(data.totals.lines),
        format_number(data.totals.files),
        data.totals.score,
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
        .on_click(cx.listener(|this, _, _, cx| this.reload(cx)))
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
    if std::env::args().any(|arg| arg == "--bench") {
        bench::run();
        return;
    }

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

#[cfg(test)]
mod tests {
    use super::*;

    /// One merge row. The search text is empty until `prepare` fills it.
    fn row(repo: &str, number: u64, title: &str, score: f64) -> Merge {
        Merge {
            repo: repo.to_string(),
            number,
            title: title.to_string(),
            score,
            merged_at: String::new(),
            reverted: false,
            search: String::new(),
        }
    }

    /// Three rows, prepared in the same way as the app. The scores are out of
    /// order on purpose, so the tests also check the prepared order.
    fn demo_data() -> Data {
        prepare(Data {
            author: "test".to_string(),
            generated_at: "2026-12-14T00:00:00Z".to_string(),
            totals: Totals {
                merges: 3,
                closed: 0,
                lines: 0,
                files: 0,
                score: 0.0,
            },
            merges: vec![
                row("owner/project3", 42, "fix a bug", 2.0),
                row("owner/other", 2312, "docs only", 1.0),
                row("rust-lang/rust", 7, "Fix docs", 3.0),
            ],
            search_index: None,
        })
    }

    /// Return `(repo, number)` identities, not indexes, so a test does not
    /// depend on the internal order of the prepared data.
    fn ids(data: &Data, indexes: Vec<usize>) -> Vec<(String, u64)> {
        indexes
            .into_iter()
            .map(|index| {
                let merge = &data.merges[index];
                (merge.repo.clone(), merge.number)
            })
            .collect()
    }

    fn found(data: &Data, query: &str) -> Vec<(String, u64)> {
        ids(data, search_indices(data, query))
    }

    fn found_scan(data: &Data, query: &str) -> Vec<(String, u64)> {
        ids(data, search_indices_scan(data, query))
    }

    #[test]
    fn prepare_puts_a_unit_separator_between_fields() {
        let data = demo_data();
        let merge = data
            .merges
            .iter()
            .find(|merge| merge.number == 42)
            .expect("row 42 exists");
        assert_eq!(merge.search, "owner/project3\u{1f}fix a bug\u{1f}#42");
    }

    #[test]
    fn empty_text_shows_every_merge_in_score_order() {
        let data = demo_data();
        let all = vec![
            ("rust-lang/rust".to_string(), 7),
            ("owner/project3".to_string(), 42),
            ("owner/other".to_string(), 2312),
        ];
        assert_eq!(found(&data, ""), all);
        assert_eq!(found(&data, "   "), all);
    }

    #[test]
    fn number_query_finds_hash_and_bare_number() {
        let data = demo_data();
        let expected = vec![("owner/other".to_string(), 2312)];
        assert_eq!(found(&data, "#2312"), expected);
        assert_eq!(found(&data, "2312"), expected);
        assert_eq!(
            found(&data, "#42"),
            vec![("owner/project3".to_string(), 42)]
        );
    }

    #[test]
    fn cross_field_query_does_not_match_across_fields() {
        let data = demo_data();
        // This would match if the fields were joined with a space.
        assert_eq!(found(&data, "project3 fix"), Vec::new());
        // This would match the title and the number if they were joined.
        assert_eq!(found(&data, "only #2312"), Vec::new());
        // Each field still works on its own.
        assert_eq!(
            found(&data, "project3"),
            vec![("owner/project3".to_string(), 42)]
        );
        assert_eq!(
            found(&data, "fix"),
            vec![
                ("rust-lang/rust".to_string(), 7),
                ("owner/project3".to_string(), 42),
            ]
        );
    }

    #[test]
    fn separator_in_query_finds_nothing() {
        let data = demo_data();
        // U+001F is in the prepared text between fields. A query must not use
        // it to cross a field boundary.
        assert_eq!(found(&data, "\u{1f}"), Vec::new());
        assert_eq!(found(&data, "fix\u{1f}docs"), Vec::new());
    }

    #[test]
    fn prepare_adds_an_index_only_at_the_row_threshold() {
        let below = prepare_with_index_min(demo_data(), 4);
        assert!(below.search_index.is_none());
        let at = prepare_with_index_min(demo_data(), 3);
        assert!(at.search_index.is_some());
    }

    #[test]
    fn the_index_returns_the_same_rows_as_the_scan() {
        let mut data = demo_data();
        // Add enough rows that a small candidate range uses the index instead
        // of the common-trigram scan fallback.
        for i in 0..7 {
            data.merges
                .push(row("filler/repo", 100 + i, "filler entry", 0.0));
        }
        data = prepare(data);
        let index = SearchIndex::build(&data.merges);
        data.search_index = Some(index);
        for query in [
            "",
            "   ",
            "f",
            "fi",
            "fix",
            "docs",
            "docs only",
            "rust",
            "#2312",
            "2312",
            "#42",
            "project3 fix",
            "only #2312",
            "project3",
            "\u{1f}",
            "fix\u{1f}docs",
            "zzz",
        ] {
            assert_eq!(
                found(&data, query),
                found_scan(&data, query),
                "query {query:?}"
            );
        }
    }

    #[test]
    fn summary_text_lists_the_totals() {
        let text = summary_text(&demo_data());
        assert!(text.starts_with("test: 3 merged pull requests"));
        assert!(text.contains("0 closed without a merge"));
        assert!(text.contains("0 lines changed"));
        assert!(text.contains("0 files touched"));
        assert!(text.contains("score 0."));
    }

    #[test]
    fn date_sort_puts_newest_first_still_using_the_search() {
        let mut data = demo_data();
        data.merges[0].merged_at = "2026-12-01T00:00:00Z".to_string();
        data.merges[1].merged_at = "2026-12-03T00:00:00Z".to_string();
        data.merges[2].merged_at = "2026-12-02T00:00:00Z".to_string();
        let data = Some(Rc::new(data));
        let dates = |query: &str| -> Vec<String> {
            visible_sorted(&data, query, true)
                .iter()
                .map(|index| data.as_ref().unwrap().merges[*index].merged_at.clone())
                .collect()
        };
        assert_eq!(
            dates(""),
            vec![
                "2026-12-03T00:00:00Z",
                "2026-12-02T00:00:00Z",
                "2026-12-01T00:00:00Z"
            ]
        );
        assert_eq!(dates("docs").len(), 2);
        assert_eq!(
            visible_sorted(&data, "", false).len(),
            visible_sorted(&data, "", true).len()
        );
    }
}
