# How the GPUI search works

This page explains the search in `gpui-merge-tracker/src/main.rs`: what it
stores, why it uses a unit separator, how the trigram index works, and what the
tests protect.

## The short version

1. Read `data.json`.
2. `prepare` builds lower-case search text for each merge and sorts the merges
   by score, highest first.
3. For a file with 10,000 or more rows, `prepare` also builds a byte-trigram
   index and a contiguous copy of the search text.
4. `search_indices` uses the index if it exists, or the prepared scan if not.
   Both return positions, not rows.
5. The window keeps those positions and builds only the rows on screen.

The app does not copy merge rows to search.

## Data flow

| Step | Value | Code |
| --- | --- | --- |
| read | JSON text | `Tracker::read` |
| build | `Data` with `search` text and score order | `prepare_unindexed` |
| build | optional `SearchIndex` with entries and a haystack | `SearchIndex::build` |
| share | `Rc<Data>` | `Tracker::data` |
| search | `Vec<usize>` | `search_indices` |
| share | `Rc<Vec<usize>>` | `Tracker::visible` |
| draw | rows at those indexes | `uniform_list` closure |

`Rc` is a reference-counted pointer. A clone is a small counter change, not a
copy of the data.

## What `prepare` writes

For this merge:

```json
{"repo": "owner/project3", "number": 42, "title": "Fix a bug", "score": 87.2}
```

`prepare` writes:

```text
owner/project3\u{1f}fix a bug\u{1f}#42
```

The rule is:

```text
lowercase(repo) + U+001F + lowercase(title) + U+001F + "#" + number
```

`U+001F` is the unit separator. It is a control character. It is not a space,
a letter, or a digit.

## Why the separator is there

The old search checked each field on its own:

```rust
merge.repo.to_lowercase().contains(&needle)
    || merge.title.to_lowercase().contains(&needle)
    || format!("#{}", merge.number).contains(&needle)
```

The new search checks one text. Without a separator, a query could match across
two fields. For example:

- repository: `owner/project3`
- title: `fix a bug`
- query: `project3 fix`

The old search returns no row. A joined text with a space would return the row.
The unit separator keeps the two results the same.

The same applies between the title and the number. The text
`fix a bug\u{1f}#42` does not contain `bug #42`.

## The search contract

`search_indices(data, query)` follows these rules:

| Input | Result |
| --- | --- |
| empty or only spaces | every index, in score order |
| a normal query | indexes of rows whose prepared text contains the query |
| a query with `U+001F` | no indexes |
| no data | no indexes (`visible_for` returns an empty list) |

The query is trimmed and lowercased. The number has a `#`, so `#2312` and
`2312` both work. A bare number can also match a title that contains the same
digits. The old search had the same behavior.

The scan is one `contains` per row. The prepared text is already lower-case and
the data is already sorted. The function does not allocate a new row for each
match.

## The trigram index

A scan touches every row. For 50,000 rows that is 50,000 `contains` calls for
each key press. A file can also be bigger. The app adds an index for large
files, but it keeps the scan as the exact baseline and the fallback.

### Why three bytes

The search is a substring search. The user can type three letters in the
middle of a repository or title. A word index would miss that. A byte trigram
is three bytes, and every query of three or more bytes contains at least one
trigram. If the trigram is absent, no row can match.

### What it stores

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

For each row, the build collects the unique trigrams, then appends `(key, row)`
for each one. It sorts all pairs by key and then row. A trigram's rows are one
contiguous slice in score order, so a result does not need a sort.

The row number is a `u32` index into `merges`. The key is a `u32` built from
three bytes:

```rust
fn trigram(window: &[u8]) -> u32 {
    ((window[0] as u32) << 16) | ((window[1] as u32) << 8) | window[2] as u32
}
```

### How a query uses it

1. Trim and lowercase the query.
2. If it is shorter than three bytes, scan.
3. For each three-byte window in the query, find the index range for that key.
4. If any range is empty, return no rows.
5. Keep the smallest range. It is the rarest trigram.
6. If that range covers more than a quarter of the file, scan instead of
   collecting a huge candidate list.
7. Otherwise collect the rows in the range and check each row with `contains`.

The last step is the exact check:

```rust
rows.retain(|&row| {
    let start = self.starts[row] as usize;
    let end = self.starts[row + 1] as usize;
    self.haystack[start..end].contains(needle)
});
```

The index never decides a match on its own. A row can contain all the trigrams
of a query but not the query itself, so the final check is required. It also
keeps the unit-separator behavior exact.

### Why the haystack

The first index checked candidates with `data.merges[row].search.contains`.
That worked, but each row is a separate heap allocation. Checking a few
thousand candidates chased thousands of pointers. It measured about 0.3 ms.

The haystack copies all prepared text into one `String`. `starts[row]` and
`starts[row + 1]` give the slice for one row. The same candidate checks now read
one 2.5 MB buffer. The index search fell to **0.116 ms** for 50,000 rows, about
2.5x faster than the first index.

The haystack is not saved in `data.json`. It is `#[serde(skip)]`, like the
index itself. A reload reads the file and builds both again.

### The threshold and the fallback

The index is built only when `merges.len() >= 10_000`. A smaller file stays on
the prepared scan. The real 32-row demo takes **0.35 µs** per search and
**0.07 ms** to parse and prepare. It pays no index cost.

For 50,000 rows, the index costs **99.1 ms** and **22.4 MB** once. The text and
score sort costs another 14.3 ms. The search then takes **0.116 ms** instead of
**2.850 ms** for the prepared scan. That is a 24.6x median gain. Against the old
copy/sort path, it is a 78.6x median gain.

A short query uses `SearchIndex::scan`. A common trigram uses the same scan.
It walks the contiguous haystack, so it is faster than the old per-row scan,
but it still reads every row. The fallback is correct, not a separate rule.

`search_indices` chooses the path in one place:

```rust
match &data.search_index {
    Some(index) => index.search(data, &needle),
    None => scan_prepared(data, &needle),
}
```

## Why a trigram, not a word index

A word index would not answer substring queries. A byte trigram index does, and
it needs no tokenizer or language rules. It is still only built for large
files. Below 10,000 rows, the prepared scan is fast and the index would add
load time for little gain.

If a record grows to millions of rows, measure again. The bottleneck may be the
JSON parse, the index build, the scan, or the window. Do not guess.

## The tests

The tests live in `src/main.rs` under `#[cfg(test)]`. A small `row` helper
builds each merge. The set uses the real `prepare` function:

```rust
fn row(repo: &str, number: u64, title: &str, score: f64) -> Merge {
    Merge {
        repo: repo.to_string(),
        number,
        title: title.to_string(),
        score,
        merged_at: None,
        search: String::new(),
    }
}

let data = prepare(Data {
    author: "test".to_string(),
    generated_at: "2026-12-14T00:00:00Z".to_string(),
    totals: Totals { merges: 3, closed: 0, lines: 0, files: 0, score: 0.0 },
    merges: vec![
        row("owner/project3", 42, "fix a bug", 2.0),
        row("owner/other", 2312, "docs only", 1.0),
        row("rust-lang/rust", 7, "Fix docs", 3.0),
    ],
    closed: Vec::new(),
    search_index: None,
});
```

| Test | What it proves |
| --- | --- |
| `prepare_puts_a_unit_separator_between_fields` | the prepared text has `U+001F` at both field boundaries |
| `empty_text_shows_every_merge_in_score_order` | empty text does not filter; score order is kept |
| `number_query_finds_hash_and_bare_number` | `#2312` and `2312` find the same row |
| `cross_field_query_does_not_match_across_fields` | a space cannot cross the separator |
| `separator_in_query_finds_nothing` | a separator query cannot use the join |
| `the_index_returns_the_same_rows_as_the_scan` | the index returns exactly the rows the scan returns |
| `prepare_adds_an_index_only_at_the_row_threshold` | the index is built at the threshold, not below it |
| `the_index_matches_the_scan_for_edge_case_queries` | the index matches the scan for 23 short, separator, case and non-ASCII queries |
| `format_number_adds_thousands_separators` | counts group digits with commas |
| `read_reports_missing_malformed_and_valid_data` | read reports missing and bad files and loads valid data |
| `date_order_puts_newest_merges_first_and_missing_dates_last` | date order puts newest merges first, ties by score, and undated merges last |
| `arrow_keys_move_and_clamp_selection` | Up and Down move one result and stop at both ends |
| `merge_url_points_at_the_github_pull_request` | a row click builds the pull request URL from repo and number |
| `closed_rows_keep_reason_and_count` | closed rows parse with or without a reason label |
| `visible_for_no_data_is_empty` | no data shows no rows |

The index test starts with the three demo rows, adds seven filler rows, and
forces `SearchIndex::build`. It then runs 17 queries through both
`search_indices` and `search_indices_scan`. The queries include empty text, one
and two characters, a number, a cross-field query, a separator query, and no
match. Both sides are mapped to `(repo, number)`, so the test does not depend on
internal order. A separate threshold test calls `prepare_with_index_min` with
the three demo rows and a minimum of 4 and 3, so it checks the automatic branch
without a 10,000-row fixture. The edge-case test forces the index on five rows
and compares both paths for 23 queries, including short, separator, case,
accent, Japanese and emoji text. The read, number and no-data tests call
`Tracker::read`, `format_number` and `visible_for` directly without a window.

Run them:

```sh
cd gpui-merge-tracker
cargo test
```

The tests do not create a GPUI window. They call the pure functions. They need
the GPUI crate to compile, but they do not need a display.

## Failure modes

- **A prepared row has no separator.** The exact string test catches it.
- **A query finds a row across two fields.** The separator is missing or was
  replaced by a space. Run the cross-field test.
- **A query with `U+001F` finds a row.** The early return was removed. The
  separator query test catches it.
- **The index returns a different row.** The final `contains` was removed, or a
  row start is wrong. The index-vs-scan test catches it.
- **A short query fails after the index is built.** The short-query fallback
  was removed. The index test covers `"f"` and `"fi"`.
- **A common query is slower than expected.** The common-range fallback is
  wrong. Check `range.len() * 4 > data.merges.len()`.
- **A file under 10,000 rows builds an index.** `INDEX_MIN_ROWS` changed, or
  the build is outside the length check.
- **Search results are out of score order.** `prepare` did not sort, or the
  index was built before the sort. Check the order in `prepare`.
- **A reload clears the search.** `reload` must call `visible_for` with the
  current `query`, not an empty string.
- **The list shows stale rows after a reload.** The list closure must use the
  new `Rc<Data>` and `Rc<Vec<usize>>`.

## Related pages

- [BLOG.md](BLOG.md): the story and the measured numbers.
- [PERFORMANCE.md](PERFORMANCE.md): the full benchmark method.
- [gpui-merge-tracker/README.md](gpui-merge-tracker/README.md): the tutorial.
