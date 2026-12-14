//! A small benchmark that runs without a window:
//!
//!   cargo run --release -- --bench
//!
//! It compares the old search path with the prepared path on 50,000 demo
//! merges. The numbers are for the search code, not for GPU frame time.

use std::hint::black_box;
use std::time::Instant;

use super::{Data, Merge, Totals, prepare, search_indices};

#[derive(Clone)]
struct OldMerge {
    repo: String,
    number: u64,
    title: String,
    score: f64,
}

fn generated(count: usize) -> (Vec<OldMerge>, Vec<Merge>) {
    let words = [
        "fix", "docs", "test", "rust", "parser", "console", "error", "readme", "api", "cli",
        "code", "bug",
    ];
    let old = (0..count)
        .map(|i| OldMerge {
            repo: format!("owner{}/project{}", i % 97, i % 31),
            number: i as u64 + 1,
            title: format!(
                "{}: change {} in module {}",
                words[i % words.len()],
                i,
                i % 53
            ),
            score: ((i * 37) % 1000) as f64 / 10.0,
        })
        .collect();
    let new = (0..count)
        .map(|i| Merge {
            repo: format!("owner{}/project{}", i % 97, i % 31),
            number: i as u64 + 1,
            title: format!(
                "{}: change {} in module {}",
                words[i % words.len()],
                i,
                i % 53
            ),
            score: ((i * 37) % 1000) as f64 / 10.0,
            search: String::new(),
        })
        .collect();
    (old, new)
}

/// The old path: lowercase every repo and title for every query, clone every
/// match, then sort all matches again on every render.
fn old_visible(data: &[OldMerge], query: &str) -> Vec<OldMerge> {
    let needle = query.trim().to_lowercase();
    let mut merges: Vec<OldMerge> = data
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

fn queries() -> Vec<String> {
    let mut out = Vec::new();
    for word in [
        "fix",
        "docs",
        "test",
        "rust",
        "parser",
        "console",
        "error",
        "readme",
        "api",
        "cli",
        "code",
        "bug",
        "module",
        "owner4/",
        "#1234",
        "project3 fix",
        "owner4/ project3",
    ] {
        out.push(word.to_string());
    }
    for i in 0..5 {
        out.push(format!("module {}", i * 7));
    }
    out
}

pub fn run() {
    let count = 50_000;
    let rounds = 5;
    let queries = queries();
    let (old_data, new_data) = generated(count);

    let start = Instant::now();
    let data = prepare(Data {
        author: "demo".to_string(),
        generated_at: "2026-12-14T00:00:00Z".to_string(),
        totals: Totals {
            merges: count as u64,
            closed: 0,
            lines: 0,
            files: 0,
            score: 0.0,
        },
        merges: new_data,
    });
    let prepare_ms = start.elapsed().as_secs_f64() * 1000.0;

    for query in &queries {
        black_box(old_visible(&old_data, query));
        black_box(search_indices(&data, query));
    }

    // The two paths must return the same rows, in the same order. A count
    // alone would hide a query that matches across two fields.
    for query in &queries {
        let old_rows = old_visible(&old_data, query);
        let old_ids: Vec<(String, u64)> = old_rows
            .iter()
            .map(|row| (row.repo.clone(), row.number))
            .collect();
        let new_ids: Vec<(String, u64)> = search_indices(&data, query)
            .iter()
            .map(|&index| (data.merges[index].repo.clone(), data.merges[index].number))
            .collect();
        assert_eq!(old_ids, new_ids, "different rows for {query:?}");
    }

    let start = Instant::now();
    let mut old_matched = 0usize;
    for _ in 0..rounds {
        for query in &queries {
            let rows = old_visible(black_box(&old_data), black_box(query));
            old_matched += rows.len();
            for row in rows.iter().take(10) {
                black_box((row.repo.clone(), row.title.clone(), row.score));
            }
        }
    }
    let old_elapsed = start.elapsed().as_secs_f64();
    let searches = rounds * queries.len();

    let start = Instant::now();
    let mut new_matched = 0usize;
    for _ in 0..rounds {
        for query in &queries {
            let indexes = search_indices(black_box(&data), black_box(query));
            new_matched += indexes.len();
            for &index in indexes.iter().take(10) {
                let merge = &data.merges[index];
                black_box((merge.repo.clone(), merge.title.clone(), merge.score));
            }
        }
    }
    let new_elapsed = start.elapsed().as_secs_f64();

    let old_ms = old_elapsed * 1000.0 / searches as f64;
    let new_ms = new_elapsed * 1000.0 / searches as f64;
    println!("GPUI search benchmark: {count} demo merges, {searches} searches");
    println!("prepare (once): {prepare_ms:.1} ms");
    println!(
        "old: {old_ms:.3} ms/search, {:.0} searches/s, {old_matched} matches",
        searches as f64 / old_elapsed
    );
    println!(
        "new: {new_ms:.3} ms/search, {:.0} searches/s, {new_matched} matches",
        searches as f64 / new_elapsed
    );
    println!("speedup: {:.1}x", old_ms / new_ms);
    assert_eq!(
        old_matched, new_matched,
        "the two paths found different counts"
    );
    assert!(new_ms < old_ms, "the prepared path is not faster");

    demo_numbers();
}

/// Also time the real `data.json` when the app runs from its own folder.
fn demo_numbers() {
    let Ok(text) = std::fs::read_to_string("data.json") else {
        return;
    };
    let start = Instant::now();
    let Ok(data) = serde_json::from_str::<Data>(&text) else {
        return;
    };
    let merges = data.merges.len();
    let data = prepare(data);
    let prepare_ms = start.elapsed().as_secs_f64() * 1000.0;

    let queries = ["fix", "docs", "test", "rust", "console", "#2312", ""];
    let loops = 100_000;
    let start = Instant::now();
    for i in 0..loops {
        black_box(search_indices(black_box(&data), queries[i % queries.len()]));
    }
    let elapsed = start.elapsed().as_secs_f64();
    println!(
        "demo data.json: {merges} merges, parse+prepare {prepare_ms:.2} ms, {:.2} µs/search",
        elapsed * 1_000_000.0 / loops as f64
    );
}
