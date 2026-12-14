# A 9.4x faster search in a Rust desktop app

The merge tracker has a search box. It filters a record of merged pull requests
by repository, title, or number. On a small record it felt instant. On a large
record it did too much work for every key press.

I measured the search, changed two things, and measured again. One search over
50,000 demo merges went from **5.841 ms to 0.623 ms** in a release build. That
is **9.4x faster**.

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
fn prepare(mut data: Data) -> Data {
    for merge in &mut data.merges {
        let repo = merge.repo.to_lowercase();
        let title = merge.title.to_lowercase();
        merge.search = format!("{repo}\u{1f}{title}\u{1f}#{}", merge.number);
    }
    data.merges.sort_by(|a, b| b.score.total_cmp(&a.score));
    data
}
```

The search now returns indexes, not rows:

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

`prepare` costs 11.7 ms once for 50,000 rows. After that, each search scans the
prepared text and collects `usize` values. The app stores the data and the
visible indexes behind `Rc`, so a redraw copies two pointers, not the rows.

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
problem on a small file. So the app has a unit test.

## The test opens no window

Five small tests build three merges and call the real `prepare` and
`search_indices` functions:

| Test | Input | Expected |
| --- | --- | --- |
| prepared text | `prepare` | the unit separator is between fields |
| empty text | `""` and spaces | every merge, in score order |
| number | `"#2312"` and `"2312"` | the merge with number 2312 |
| cross-field | `"project3 fix"` and `"only #2312"` | no rows |
| separator | `"\u{1f}"` | no rows |

Run them with:

```sh
cd gpui-merge-tracker
cargo test
```

There is no GPUI window in the test. The test compiles the binary and calls the
pure functions. A display is not needed.

## Measure again

The benchmark runs both paths on the same 50,000 generated merges. It compares
the `(repo, number)` identity of every result, not only the count. It includes
a cross-field query. Each run does 22 queries and five rounds. The table below
uses the median of five separate release runs.

| | Time per search | Searches per second |
| --- | ---: | ---: |
| old: copy and sort every match | 5.841 ms | 171 |
| new: prepared indexes | 0.623 ms | 1,605 |

Run it yourself:

```sh
cd gpui-merge-tracker
cargo run --release -- --bench
```

On the real 32-merge demo file, one search takes **0.29 microseconds**. Parsing
and preparing the file takes 0.08 ms.

## What I did not change

- The results. The benchmark checks row identities.
- The score order. `prepare` sorts once.
- The field rules. The separator keeps them.
- The UI code. The list reads rows by index.
- The dependencies. No new crate.

## What is not measured

This work does not measure GPU frame time, typing latency, scrolling, or first
paint. The VM has no display, so the window did not open. The numbers are data
loading and search, not painting.

The full method, code, and limits are in [PERFORMANCE.md](PERFORMANCE.md). The
technical rules are in [HOW_IT_WORKS.md](HOW_IT_WORKS.md).

## The lesson

Measure the path first. The slow part was not the list or the GPU. It was work
that repeated on every query. Move that work to one place, keep the result
small, and protect the old behavior with a test.
