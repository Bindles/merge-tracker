//! A small benchmark that runs without a window:
//!
//!   cargo run --release -- --bench
//!
//! It compares the old search path, the prepared scan, and the trigram index
//! on 50,000 demo merges. The numbers are for the search code, not for GPU
//! frame time.

use std::hint::black_box;
use std::time::Instant;

use super::{
    Data, Merge, SearchIndex, Totals, prepare, prepare_unindexed, search_indices,
    search_indices_scan,
};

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
            merged_at: String::new(),
            reverted: false,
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

    // Phase 1: old and prepared scan, without the index in memory. The old
    // path is measured first so the index cannot push its data out of cache.
    let (old_data, scan_rows) = generated(count);
    let start = Instant::now();
    let scan_data = prepare_unindexed(Data {
        author: "demo".to_string(),
        generated_at: "2026-12-14T00:00:00Z".to_string(),
        totals: Totals {
            merges: count as u64,
            closed: 0,
            lines: 0,
            files: 0,
            score: 0.0,
        },
        merges: scan_rows,
        closed: Vec::new(),
        waiting: Vec::new(),
        search_index: None,
    });
    let prepare_ms = start.elapsed().as_secs_f64() * 1000.0;

    for query in &queries {
        black_box(old_visible(&old_data, query));
        black_box(search_indices_scan(&scan_data, query));
    }

    // The old and scan paths must return the same rows, in the same order. A
    // count alone would hide a query that matches across two fields.
    for query in &queries {
        let old_rows = old_visible(&old_data, query);
        let old_ids: Vec<(String, u64)> = old_rows
            .iter()
            .map(|row| (row.repo.clone(), row.number))
            .collect();
        let scan_ids: Vec<(String, u64)> = search_indices_scan(&scan_data, query)
            .iter()
            .map(|&index| {
                (
                    scan_data.merges[index].repo.clone(),
                    scan_data.merges[index].number,
                )
            })
            .collect();
        assert_eq!(old_ids, scan_ids, "old and scan differ for {query:?}");
    }

    let searches = rounds * queries.len();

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

    let start = Instant::now();
    let mut scan_matched = 0usize;
    for _ in 0..rounds {
        for query in &queries {
            let indexes = search_indices_scan(black_box(&scan_data), black_box(query));
            scan_matched += indexes.len();
            for &index in indexes.iter().take(10) {
                let merge = &scan_data.merges[index];
                black_box((merge.repo.clone(), merge.title.clone(), merge.score));
            }
        }
    }
    let scan_elapsed = start.elapsed().as_secs_f64();

    // Phase 2: build the index while the scan data is still here for checks.
    let (_, index_rows) = generated(count);
    let mut data = prepare_unindexed(Data {
        author: "demo".to_string(),
        generated_at: "2026-12-14T00:00:00Z".to_string(),
        totals: Totals {
            merges: count as u64,
            closed: 0,
            lines: 0,
            files: 0,
            score: 0.0,
        },
        merges: index_rows,
        closed: Vec::new(),
        waiting: Vec::new(),
        search_index: None,
    });
    let start = Instant::now();
    data.search_index = Some(SearchIndex::build(&data.merges));
    let index_ms = start.elapsed().as_secs_f64() * 1000.0;
    let index_entries = data
        .search_index
        .as_ref()
        .map_or(0, |index| index.entries.len());
    let index_mb = data
        .search_index
        .as_ref()
        .map_or(0.0, |index| index.memory_bytes() as f64 / (1024.0 * 1024.0));

    for query in &queries {
        black_box(search_indices(&data, query));
    }

    // The index must return the same rows as the old path and the scan.
    for query in &queries {
        let old_rows = old_visible(&old_data, query);
        let old_ids: Vec<(String, u64)> = old_rows
            .iter()
            .map(|row| (row.repo.clone(), row.number))
            .collect();
        let indexed_ids: Vec<(String, u64)> = search_indices(&data, query)
            .iter()
            .map(|&index| (data.merges[index].repo.clone(), data.merges[index].number))
            .collect();
        assert_eq!(old_ids, indexed_ids, "different rows for {query:?}");
        assert_eq!(
            search_indices_scan(&scan_data, query),
            search_indices(&data, query),
            "scan and index differ for {query:?}"
        );
    }

    // Now drop the phase 1 data. The index timing has only its own data and
    // entries in memory, like the app.
    drop(old_data);
    drop(scan_data);

    let start = Instant::now();
    let mut indexed_matched = 0usize;
    for _ in 0..rounds {
        for query in &queries {
            let indexes = search_indices(black_box(&data), black_box(query));
            indexed_matched += indexes.len();
            for &index in indexes.iter().take(10) {
                let merge = &data.merges[index];
                black_box((merge.repo.clone(), merge.title.clone(), merge.score));
            }
        }
    }
    let indexed_elapsed = start.elapsed().as_secs_f64();

    let old_ms = old_elapsed * 1000.0 / searches as f64;
    let scan_ms = scan_elapsed * 1000.0 / searches as f64;
    let indexed_ms = indexed_elapsed * 1000.0 / searches as f64;
    println!("GPUI search benchmark: {count} demo merges, {searches} searches");
    println!("prepare text+sort (once): {prepare_ms:.1} ms");
    println!("trigram index (once): {index_ms:.1} ms, {index_entries} entries (~{index_mb:.1} MB)");
    println!(
        "old: {old_ms:.3} ms/search, {:.0} searches/s, {old_matched} matches",
        searches as f64 / old_elapsed
    );
    println!(
        "prepared scan: {scan_ms:.3} ms/search, {:.0} searches/s, {scan_matched} matches",
        searches as f64 / scan_elapsed
    );
    println!(
        "indexed: {indexed_ms:.3} ms/search, {:.0} searches/s, {indexed_matched} matches",
        searches as f64 / indexed_elapsed
    );
    println!("speedup vs prepared: {:.1}x", scan_ms / indexed_ms);
    println!("speedup vs old: {:.1}x", old_ms / indexed_ms);
    assert_eq!(
        old_matched, indexed_matched,
        "the old and indexed paths found different counts"
    );
    assert_eq!(
        scan_matched, indexed_matched,
        "the scan and index found different counts"
    );
    assert!(scan_ms < old_ms, "the prepared scan is not faster");
    assert!(
        indexed_ms < scan_ms,
        "the index is not faster than the prepared scan"
    );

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
