# Performance

These numbers were measured on 2026-12-14 in the Freebuff Linux VM. The GPUI
numbers use a release build with no window. The Python numbers use a fake API
with a fixed delay, so they are repeatable and need no network.

## Results

| Area | Before | After | Result |
| --- | ---: | ---: | ---: |
| GPUI search, 50,000 demo merges | 5.841 ms | 0.623 ms | **9.4x faster** |
| GPUI searches per second | 171 | 1,605 | **9.4x more** |
| GPUI search, 32 real demo merges | — | 0.29 µs | 0.00029 ms |
| GPUI prepare, 50,000 merges | — | 11.7 ms | one time |
| GPUI parse and prepare, 32 real merges | — | 0.08 ms | one time |
| Release binary size (packaging) | 17 MB | 11 MB | 35% smaller |
| Search pages, 10 pages at 80 ms | 804.9 ms | 165.5 ms | **4.9x faster** |

The GPUI search times are medians of five release runs. The old path is a
copy of the old function inside `src/bench.rs`; the new path calls the real
`prepare` and `search_indices` functions from the app.

## What changed

### 1. Prepare the search text and sort order once

The old path did this work on every query:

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

The new path builds lower-case search text and sorts the data once, when the
file is read:

```rust
#[serde(skip)]
search: String,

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

The 11.7 ms prepare cost is paid once. Before, every key press repeated the
lowercase work and the sort. The separator keeps the old field-by-field
behaviour: `"project3 fix"` does not match a repository ending in `project3`
and a title starting with `fix`.

### 2. Search numbers, not copied rows

The old path cloned every match, including both strings. The new path returns
indexes into the prepared data:

```rust
fn search_indices(data: &Data, query: &str) -> Vec<usize> {
    let needle = query.trim().to_lowercase();
    if needle.is_empty() {
        return (0..data.merges.len()).collect();
    }
    if needle.contains('\u{1f}') {
        return Vec::new();
    }
    data.merges
        .iter()
        .enumerate()
        .filter(|(_, merge)| merge.search.contains(&needle))
        .map(|(index, _)| index)
        .collect()
}
```

For 50,000 merges, one search dropped from 5.841 ms to 0.623 ms. The result
contains the same rows: the benchmark compares `(repo, number)` identities and
includes a cross-field query. It asserts equal match counts too.

### A test protects the separator

`src/main.rs` has five unit tests that need no window. They check the prepared
separator, empty text, `#2312` and `2312`, a cross-field query, and a query that
contains the unit separator. The tests call the real `prepare` and
`search_indices` functions and compare `(repo, number)` values. Run them with
`cd gpui-merge-tracker && cargo test`. The rules they protect are in
[HOW_IT_WORKS.md](HOW_IT_WORKS.md).

### 3. Share the data with `Rc`

`Tracker` stores the data and the visible indexes behind reference-counted
pointers:

```rust
struct Tracker {
    data: Option<Rc<Data>>,
    visible: Rc<Vec<usize>>,
    // ...
}
```

A redraw clones two `Rc` values, not the merge rows. The uniform list uses the
indexes to build only the rows on screen:

```rust
let rows = uniform_list("all-merges", count, move |range, _, _| {
    range
        .map(|index| merge_row(&rows_data.merges[visible[index]]))
        .collect::<Vec<_>>()
})
.track_scroll(&self.list_scroll)
.h_full();
```

### 4. Fetch search pages in parallel

The old Python search fetched page one, then page two, and so on. A 10-page
search paid 10 network delays.

The new code fetches page one to learn the total, then sends the remaining
pages together:

```python
wanted = min(max(1, math.ceil(total / PAGE_SIZE)),
             MAX_SEARCH_RESULTS // PAGE_SIZE)
if wanted > 1:
    later = range(2, wanted + 1)
    # At most nine extra pages. One wave is faster than two, and the
    # total number of requests does not change.
    with ThreadPoolExecutor(max_workers=len(later)) as pool:
        results = list(pool.map(read_page, later))
```

With 100 results per page and 950 rows, the request count stays at 10. The
elapsed time for the demo went from 804.9 ms to 165.5 ms.

If a page fails, the code keeps the pages that worked and warns. The old code
stopped at the first failed page.

### 5. Build a smaller release binary

```toml
[profile.release]
lto = "thin"
codegen-units = 1
strip = true
```

The release binary on this machine went from 17 MB to 11 MB. This is a size
result, not a measured startup time. This report does not measure window
startup or GPU frame time.

## How to reproduce

GPUI search, 50,000 generated merges and 110 searches:

```sh
cd gpui-merge-tracker
cargo test
cargo run --release -- --bench
```

The test command needs no display. The benchmark command needs no window. Do
not open the app for either one.

Python page fetch, 10 pages, 950 rows, 80 ms per request:

```sh
cd contributions
python3 bench.py
```

The Python test also checks the existing parallel detail fetch. It fails if
the detail path is not at least 2x faster, if the page path is not at least
3x faster, or if the rows differ.

## Limits

- The GPUI window was not opened. This VM has no display. The numbers measure
  data loading, preparation, and search, not painting.
- The 50,000-row data set is generated for the benchmark. The 32-row demo file
  is the real `data.json` in this repository.
- The Python delay is synthetic. Real network time depends on GitHub and your
  connection.
- Timings depend on the machine. Use the commands above to get your own
  numbers.
