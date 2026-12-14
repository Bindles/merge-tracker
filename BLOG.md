# A 78.6x faster search in a Rust desktop app

The merge tracker has a search box. It filters a record of merged pull requests
by repository, title, or number. On a small record it felt instant. On a large
record it did too much work for every key press.

I measured the search, changed the path, and measured again. One search over
50,000 demo merges went from **9.117 ms to 0.116 ms** in a release build. That
is **78.6x faster at the median**. The prepared scan was 2.850 ms in the same
run, so the index is **24.6x faster at the median** than the scan.

These numbers are search time only. They do not include painting the window.
This machine has no display, so I did not open the window.

## The cost was in the wrong place

The first version searched the JSON rows directly. For every query it:

1. lowercased the repository and the title of every row;
2. built `#number` for every row;
3. copied every matching row, including both strings;
4. sorted all matches again by score.

The list is already sorted by score. The lowercased text is the same for every
query. The work was repeated on every key press.

## Prepare once, search numbers

The app now prepares each row once, when it reads the file:

```rust
fn prepare_unindexed(mut data: Data) -> Data {
    for merge in &mut data.merges {
        let repo = merge.repo.to_lowercase();
        let title = merge.title.to_lowercase();
        merge.search = format!("{repo}\u{1f}{title}\u{1f}#{}", merge.number);
    }
    data.merges.sort_by(|a, b| b.score.total_cmp(&a.score));
    data
}
```

The prepared scan returns indexes, not rows:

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

`prepare` costs 14.3 ms once for 50,000 rows. After that, each search scans the
prepared text and collects `usize` values. The app stores the data and the
visible indexes behind `Rc`, so a redraw copies two pointers, not the rows.

This first pass took one search from 5.841 ms to 0.623 ms, 9.4x. I wrote about
that, and then the same question came back: make it faster still.

## The separator is the subtle part

The old search looked at three fields separately. A query with a space could
not match the end of one field and the start of another.

The new text joins the fields. If the separator were a space, the query
`"project3 fix"` would match a repository named `owner/project3` and a title
starting with `fix`. That is a new result, not a faster old result.

The unit separator `U+001F` prevents this. It is not a space, so a query with a
space cannot cross a field. A query that contains `U+001F` returns no rows,
because the search rejects it.

This is a quiet rule. A later change could break it and nobody would see the
problem on a small file. So the app has tests.

## The tests open no window

Seven small tests call the real `prepare`, `search_indices`, and
`search_indices_scan` functions. Five protect the separator rules. The sixth
builds an index and checks it against the scan. The seventh checks the row
threshold:

| Test | Input | Expected |
| --- | --- | --- |
| prepared text | `prepare` | the unit separator is between fields |
| empty text | `""` and spaces | every merge, in score order |
| number | `"#2312"` and `"2312"` | the merge with number 2312 |
| cross-field | `"project3 fix"` and `"only #2312"` | no rows |
| separator | `"\u{1f}"` | no rows |
| index vs scan | 17 queries on 10 rows | the same `(repo, number)` rows |
| row threshold | 3 rows, minimum 4 and 3 | no index below; index at the threshold |

The index test uses short text, a number, a cross-field query, and a separator
query. It forces the index path, so it is not just testing the fallback.

Run them with:

```sh
cd gpui-merge-tracker
cargo test
```

There is no GPUI window in the test. The test compiles the binary and calls the
pure functions. A display is not needed.

## The scan was not enough

The prepared scan still touches all 50,000 rows. On a quiet VM it was 0.623 ms.
In a later five-run set it was 2.850 ms. Either way, the work grows with the
file, and a search box should feel instant.

A word index cannot help. The user can type three letters in the middle of a
repository or title. The search needs substrings, not words.

A **byte trigram** can help. A trigram is three bytes. Every query of three or
more bytes contains at least one trigram. If that trigram is absent from the
index, no row can match.

The index stores `(trigram, row)` pairs:

```rust
struct SearchIndex {
    /// `(trigram, row)` pairs, sorted by trigram and then row.
    entries: Vec<(u32, u32)>,
    /// All prepared row text in one buffer.
    haystack: String,
    /// Start of each row in `haystack`, plus one end sentinel.
    starts: Vec<u32>,
}
```

The build collects each row's unique trigrams and sorts all pairs by trigram
and then row. A query picks the rarest trigram from its windows. One binary
search gives the rows that contain it, already in row order.

- If the range is empty, the answer is no rows.
- If the range covers more than a quarter of the file, the code scans instead
  of collecting a huge candidate list.
- Otherwise it checks only those rows.

The final check is still `contains`:

```rust
rows.retain(|&row| {
    let start = self.starts[row] as usize;
    let end = self.starts[row + 1] as usize;
    self.haystack[start..end].contains(needle)
});
```

The index never decides a match on its own. That is why the separator rules
stay exact.

## The buffer was the second win

The first index version checked each candidate with
`data.merges[row].search.contains(needle)`. It took about 0.3 ms. The index had
removed most of the rows, but the check jumped from one row string to another.
Each row is a separate heap allocation.

So the index copies all prepared text into one `haystack` and stores each row's
start. A candidate row is a slice in one 2.5 MB buffer, not a pointer to a
separate string. The same search fell to **0.116 ms**, about 2.5x faster.

The index is built only for a file with 10,000 or more rows. A smaller file
stays on the prepared scan, so the 32-row demo keeps its quick load. The index
is not saved in `data.json`. It is built after the JSON read and rebuilt after
a reload.

The cost is real: **99.1 ms and 22.4 MB** once for 50,000 rows. The next search
and every search after it are much faster.

## Measure again

The benchmark runs three paths on the same 50,000 generated merges. It compares
the `(repo, number)` identity of every result, not only the count. It includes
a cross-field query. Each run does 22 queries and five rounds. The table below
uses the median of five separate release runs.

| | Time per search | Searches per second |
| --- | ---: | ---: |
| old: copy and sort every match | 9.117 ms | 110 |
| prepared scan | 2.850 ms | 351 |
| trigram index | **0.116 ms** | **8,621** |

That is **24.6x faster than the prepared scan** and **78.6x faster than the old
path** at the median. Across the five runs the gain ranged from 18.2x to 26.2x
vs the scan and 65.9x to 81.7x vs the old path. The benchmark times the old and scan paths first, then builds the index
and drops the other data before the index search. The build is timed while the
other data is still resident, so 99.1 ms is conservative; the search is timed
after the drop. The 22.4 MB index does not slow the other measurements.

The first pass measured 5.841 ms to 0.623 ms, 9.4x, on a quieter VM. The later
set is slower in absolute time: the 32-row demo went from 0.29 to 0.35 µs.
Compare paths from the same run, not one time from each run.

Run it yourself:

```sh
cd gpui-merge-tracker
cargo run --release -- --bench
```

On the real 32-merge demo file, one search takes **0.35 microseconds**. Parsing
and preparing the file takes 0.07 ms. The file is below the 10,000-row
threshold, so it does not build an index.

## What I did not change

- The results. The benchmark checks row identities.
- The score order. `prepare` sorts once.
- The field rules. The separator keeps them.
- The UI code. The list reads rows by index.
- The dependencies. No new crate.
- The fallback. A small file, a short query, or a common trigram still scans.

## What is not measured

This work does not measure GPU frame time, typing latency, scrolling, first
paint, or the wait for the index build. The VM has no display, so the window
did not open. The numbers are data loading, indexing, and search, not painting.

The full method, code, and limits are in [PERFORMANCE.md](PERFORMANCE.md). The
technical rules are in [HOW_IT_WORKS.md](HOW_IT_WORKS.md).

## The lesson

Measure the path first. The slow part was not the list or the GPU. It was work
that repeated on every query. A better scan helped, but a second data structure
helped more.

Then measure again. The index removed most of the rows, but the remaining
checks were scattered across the heap. One contiguous buffer made those checks
cheap. The algorithm and the memory layout both matter.
