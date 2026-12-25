# Performance

These numbers were measured on 2026-12-14 in the Freebuff Linux VM. The GPUI
numbers use a release build with no window. The Python numbers use a fake API
with a fixed delay, so they are repeatable and need no network.

## Results

| Step | Time per search | Searches/s | Result |
| --- | ---: | ---: | ---: |
| old: copy and sort every match | 9.117 ms | 110 | — |
| prepared scan | 2.850 ms | 351 | 3.2x faster than old |
| trigram index | **0.116 ms** | **8,621** | **24.6x faster than the scan; 78.6x faster than old** |

| Cost | Value |
| --- | --- |
| prepare text and score sort, 50,000 rows | 14.3 ms once |
| trigram index build, 50,000 rows | 99.1 ms once |
| index size | 22.4 MB (2,568,812 entries and a 2.5 MB haystack) |
| GPUI search, 32 real demo merges | 0.35 µs |
| GPUI parse and prepare, 32 real merges | 0.07 ms |
| release binary size | 17 MB to 11 MB (35% smaller) |
| search pages, 10 pages at 80 ms | 804.9 ms to 165.5 ms (4.9x faster) |

The GPUI search times are medians of five release runs. The ratios come from
the median times. The old path is a copy of the old function inside
`src/bench.rs`; the prepared scan and the index call the real app functions.
The scan is measured with no index in memory. The index search is measured
alone, after the old and scan data are dropped. The index build is timed while
the old and scan data are still resident, and the scan is timed with the old
data resident, so both are conservative. This keeps the 22.4 MB index from
slowing the search paths.

**A note on the first pass.** The earlier prepared-only run measured 5.841 ms
to 0.623 ms, 9.4x, on a quieter VM. The later five-run set above was slower in
absolute time: the 32-row demo went from 0.29 to 0.35 µs. Compare paths from
the same run. In this set the median index gain is 24.6x over the prepared scan
and 78.6x over the old path. The five runs ranged from 65.9x to 81.7x
faster than old and 18.2x to 26.2x faster than the scan. Do not divide a time
from one run by a time from the other.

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
```

The 14.3 ms text and sort cost is paid once. `prepare` calls this function,
then builds the index for a large file. Before, every key press repeated the
lowercase work and the sort. The separator keeps the old field-by-field
behaviour: `"project3 fix"` does not match a repository ending in `project3`
and a title starting with `fix`.

### 2. Search numbers, not copied rows

The old path cloned every match, including both strings. The prepared scan
returns indexes into the prepared data:

```rust
fn scan_prepared(data: &Data, needle: &str) -> Vec<usize> {
    data.merges
        .iter()
        .enumerate()
        .filter(|(_, merge)| merge.search.contains(needle))
        .map(|(index, _)| index)
        .collect()
}
```

The first pass dropped the search from 5.841 ms to 0.623 ms. The result
contains the same rows: the benchmark compares `(repo, number)` identities and
includes a cross-field query. It asserts equal match counts too.

### 3. Index large files by byte trigram

A scan still touches every row. For 50,000 rows that is 50,000 `contains` calls
on every key press. The query can be shorter than a word, so a word index
cannot answer it. A byte trigram can.

A trigram is three bytes. Every query of three or more bytes contains at least
one trigram. If the trigram is absent from the index, no row can match. The
index stores `(trigram, row)` pairs:

```rust
struct SearchIndex {
    /// `(trigram, row)` pairs, sorted by trigram and then row.
    entries: Vec<(u32, u32)>,
    /// All prepared row text in one buffer.
    haystack: String,
    /// Start of each row in `haystack`, plus one end sentinel.
    starts: Vec<u32>,
}

const INDEX_MIN_ROWS: usize = 10_000;
const TRIGRAM_BYTES: usize = 3;
```

The build has four steps:

1. For each row, collect its unique trigrams.
2. Append `(key, row)` for each one.
3. Sort by key and then row.
4. Copy the prepared text into one `haystack` and store each row's start.

The sort puts all rows for one trigram in one contiguous slice, in row order.
A query picks the rarest trigram from its windows and does one binary search
for that range:

```rust
let start = self.entries.partition_point(|&(k, _)| k < key);
let end = self.entries.partition_point(|&(k, _)| k <= key);
&self.entries[start..end]
```

If the range is empty, the answer is no rows. If the range covers more than a
quarter of the file, the code scans instead of collecting a huge candidate
list. Otherwise it checks only those rows:

```rust
rows.retain(|&row| {
    let start = self.starts[row] as usize;
    let end = self.starts[row + 1] as usize;
    self.haystack[start..end].contains(needle)
});
```

The final `contains` is the exact check. The index never decides a match on its
own, so the unit separator and the field-by-field behaviour stay the same.

The `haystack` is the second important part. The first index version checked
each candidate with `data.merges[row].search.contains(needle)`. That chased
thousands of separate heap allocations. It measured about 0.3 ms. The
contiguous buffer made the final five-run median 0.116 ms, about 2.5x faster.

The threshold is 10,000 rows. A smaller file stays on the prepared scan, so
the 32-row demo keeps its 0.07 ms load and 0.35 µs search. A 50,000-row file
pays 99.1 ms and 22.4 MB once. The index is not stored in `data.json`; it is
`#[serde(skip)]` and is rebuilt after a reload.

Short queries and common trigrams use `SearchIndex::scan`, which walks the
contiguous haystack. It returns the same rows as the prepared scan. The index
is optional:

```rust
fn search_indices(data: &Data, query: &str) -> Vec<usize> {
    let needle = query.trim().to_lowercase();
    if needle.is_empty() {
        return (0..data.merges.len()).collect();
    }
    if needle.contains('\u{1f}') {
        return Vec::new();
    }
    match &data.search_index {
        Some(index) => index.search(data, &needle),
        None => scan_prepared(data, &needle),
    }
}
```

The result is 2.850 ms to 0.116 ms in the same five-run set. That is 24.6x
faster than the prepared scan and 78.6x faster than the old copy/sort path.

### 4. Share the data with `Rc`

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

### 5. Fetch search pages in parallel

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

### 6. Build a smaller release binary

```toml
[profile.release]
lto = "thin"
codegen-units = 1
strip = true
```

The release binary on this machine went from 17 MB to 11 MB. This is a size
result, not a measured startup time. This report does not measure window
startup or GPU frame time.

### Tests protect the separator and the index

`src/main.rs` has ten unit tests that need no window. Seven check the search
rules: the prepared separator, empty text, `#2312` and `2312`, a cross-field
query, a query that contains the unit separator, and the index against the
scan. Three more check the clipboard summary text, the newest-first date sort,
and the search on the closed and waiting tabs:

| Test | What it proves |
| --- | --- |
| `prepare_puts_a_unit_separator_between_fields` | the prepared text has `U+001F` at both field boundaries |
| `empty_text_shows_every_merge_in_score_order` | empty text does not filter; score order is kept |
| `number_query_finds_hash_and_bare_number` | `#2312` and `2312` find the same row |
| `cross_field_query_does_not_match_across_fields` | a space cannot cross the separator |
| `separator_in_query_finds_nothing` | a separator query cannot use the join |
| `the_index_returns_the_same_rows_as_the_scan` | the index returns exactly the rows the scan returns |
| `prepare_adds_an_index_only_at_the_row_threshold` | the index is built at the threshold, not below it |
| `summary_text_lists_the_totals` | the summary has the author, counts, lines, files, and score |
| `date_sort_puts_newest_first_still_using_the_search` | date order puts newest first and keeps the search |
| `closed_and_waiting_tabs_have_their_own_search` | the closed and waiting tabs each filter their own rows |

The index test builds ten rows and forces `SearchIndex::build`, so it uses the
real candidate path, not only the fallback. It compares 17 queries, including
short text, a cross-field query, a number query, and a separator query. Both
sides return `(repo, number)` identities. The threshold test calls
`prepare_with_index_min` with a 3-row set and a minimum of 4 and 3, so it
checks the branch without a 10,000-row fixture.

Run them with `cd gpui-merge-tracker && cargo test`. The rules they protect are
in [HOW_IT_WORKS.md](HOW_IT_WORKS.md).

## Refresh and dashboard speed (2026-12-24)

Measured with the real `Bindles` account on a Linux workstation: 183 merged
pull requests, 92 closed without a merge, 21 repos, 20 waiting items. The
refresh ran in a temporary copy of `contributions/` with a real GitHub token.
A wrapper timed each phase and counted calls to `api()`.

| Refresh run | API calls | JSON read | Wall time |
| --- | ---: | ---: | ---: |
| before, warm run (repos already cloned) | 392 | 7.2 MB | 47.2 s |
| after, first run (all rows read, new code) | 392 | 7.2 MB | 29.5 s |
| after, steady run (unchanged rows reused) | 25 | 1.4 MB | 12.7 s |

What changed:

- One HTTPS connection is kept open per worker thread (8 workers) instead of
  one TLS handshake per request. This alone cut the full read from 47.2 s to
  29.5 s with the same 392 requests.
- The closed list, the revert check, and the open pull request read run at the
  same time. Before, they ran one after another.
- A merged pull request whose `updated_at` and `merged_at` match the saved row
  keeps its saved detail values and skips its `/pulls/{n}` request. A closed
  pull request whose `updated_at` and `closed_at` match the saved row keeps
  its saved reason and skips its timeline and reviews requests. The search
  result itself is still read fresh on every run.

Steady state is 12.7 s, 25 requests, and 1.4 MB instead of 47.2 s, 392
requests, and 7.2 MB. The first run after the upgrade reads every row once to
save the new fields. A run with new merges or new comments reads only those
rows again.

The dashboard: `data.json` now holds only the fields the page reads, in
compact JSON. The page is 63 KB of HTML with inline CSS and JavaScript.
Measured in headless Chrome (Google Chrome 159, local HTTP server, five runs
each, median):

| Value | Before | After |
| --- | ---: | ---: |
| `data.json` size | 299,551 bytes | 156,251 bytes |
| time from load to full page drawn | 182.8 ms | 182.6 ms |
| DOM content loaded | 51.5 ms | 51.3 ms |
| queue search, 50 runs | 0.3 ms | 0.1 ms |
| merge table search, 50 runs | 0.9 ms | 0.9 ms |
| closed list search, 50 runs | 0.2 ms | 0.2 ms |

The draw time did not change on this fast machine and local server; the data
file is 48% smaller, which cuts transfer and parse work most on a phone. These
numbers come from one run of the script on this machine; measure your own
with a copy of the page and Chrome.

## How to reproduce

GPUI search, 50,000 generated merges and 110 searches:

```sh
cd gpui-merge-tracker
cargo test
cargo run --release -- --bench
```

The benchmark prints three paths: old, prepared scan, and indexed. It times the
old and scan paths first, verifies their rows, then builds the index. It drops
the old and scan data before it times the index alone. The test command needs
no display. The benchmark command needs no window. Do not open the app for
either one.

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
  data loading, preparation, indexing, and search, not painting.
- The 50,000-row data set is generated for the benchmark. The 32-row demo file
  is the real `data.json` in this repository.
- Timings depend on the machine. The first pass and the later five-run set were
  taken at different VM speeds. Compare paths from the same run.
- The index is built synchronously when a 10,000+ row file is read. The first
  search waits for the 99.1 ms build. This report does not measure window
  startup or first paint.
- The index costs 22.4 MB at 50,000 rows. A smaller file uses the scan and
  pays no index cost.
- The Python delay is synthetic. Real network time depends on GitHub and your
  connection.
- Use the commands above to get your own numbers. Run the benchmark five times
  and compare medians from the same run.
