# How the GPUI search works

This page explains the search in `gpui-merge-tracker/src/main.rs`: what it
stores, why it uses a unit separator, and what the tests protect.

## The short version

1. Read `data.json`.
2. `prepare` builds lower-case search text for each merge and sorts the merges
   by score, highest first.
3. `search_indices` returns the positions of the rows that match.
4. The window keeps those positions and builds only the rows on screen.

The result is a list of indexes. The app does not copy merge rows to search.

## Data flow

| Step | Value | Code |
| --- | --- | --- |
| read | JSON text | `Tracker::read` |
| build | `Data` with `search` text and score order | `prepare` |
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

## Why a scan, not a full-text index

The app needs substring search, not word search. A query can be part of a
repository name, a title, or a number. The prepared text is small and the scan
is fast: 0.623 ms for 50,000 rows on the test machine. A full-text index would
add code, memory, and a second copy of the data to keep in sync. It is not
needed for this size.

If a record grows to millions of rows, measure again. At that point, the
bottleneck may be the scan, the JSON parse, or the window. Do not guess.

## The tests

The tests live in `src/main.rs` under `#[cfg(test)]`. A small `row` helper
builds each merge. The set uses the real `prepare` function:

```rust
fn row(repo: &str, number: u64, title: &str, score: f64) -> Merge {
    Merge { repo: repo.to_string(), number, title: title.to_string(), score, search: String::new() }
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
});
```

| Test | What it proves |
| --- | --- |
| `prepare_puts_a_unit_separator_between_fields` | the prepared text has `U+001F` at both field boundaries |
| `empty_text_shows_every_merge_in_score_order` | empty text does not filter; score order is kept |
| `number_query_finds_hash_and_bare_number` | `#2312` and `2312` find the same row |
| `cross_field_query_does_not_match_across_fields` | a space cannot cross the separator |
| `separator_in_query_finds_nothing` | a separator query cannot use the join |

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
- **Search results are out of score order.** `prepare` did not sort, or a
  reload path skipped `prepare`. Check `new` and `reload`.
- **A reload clears the search.** `reload` must call `visible_for` with the
  current `query`, not an empty string.
- **The list shows stale rows after a reload.** The list closure must use the
  new `Rc<Data>` and `Rc<Vec<usize>>`.

## Related pages

- [BLOG.md](BLOG.md): the story and the measured numbers.
- [PERFORMANCE.md](PERFORMANCE.md): the full benchmark method.
- [gpui-merge-tracker/README.md](gpui-merge-tracker/README.md): the tutorial.
