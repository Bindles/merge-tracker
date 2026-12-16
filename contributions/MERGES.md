# Merge map — Bindles

Generated 2026-12-16T02:39:28Z from the GitHub API. 40 merged pull requests in 12 repos, 6801 lines in total. 58 pull requests closed without a merge.

Score is out of 100. It mixes size, repo reach, files touched, discussion and code against docs. The weights are in config.json.

| Repo | Merges | Lines | Best | Mean | Closed |
|---|---:|---:|---:|---:|---:|
| `erkamyaman/rust-anything` | 22 | 6170 | 94.4 | 79.3 | 12 |
| `BaaRai/ARTEX` | 3 | 352 | 89.1 | 78.8 | 4 |
| `jpechaves/steam_api` | 4 | 183 | 59.8 | 54.5 | 0 |
| `laravel/rust` | 3 | 14 | 52.2 | 45.6 | 19 |
| `console-rs/console` | 1 | 30 | 59.8 | 59.8 | 0 |
| `rust-itertools/itertools` | 1 | 6 | 50.1 | 50.1 | 0 |
| `tj/terminal-table` | 1 | 6 | 50.0 | 50.0 | 1 |
| `crossterm-rs/crossterm` | 1 | 12 | 48.9 | 48.9 | 0 |
| `indexmap-rs/indexmap` | 1 | 19 | 48.7 | 48.7 | 1 |
| `console-rs/dialoguer` | 1 | 4 | 38.9 | 38.9 | 0 |
| `console-rs/indicatif` | 1 | 2 | 38.7 | 38.7 | 0 |
| `withoutboats/heck` | 1 | 3 | 35.0 | 35.0 | 1 |

## erkamyaman/rust-anything

22 merged. 16932 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#2315](https://github.com/erkamyaman/rust-anything/pull/2315) | Refuse Python, Go and effect cases the bridge cannot honor | 2026-12-13 | +920 / -50 | 9 | 94.4 |
| [#2308](https://github.com/erkamyaman/rust-anything/pull/2308) | fix(go): treat a package as one unit, bridge defined types, honour build tags | 2026-12-13 | +1166 / -163 | 9 | 92.5 |
| [#2310](https://github.com/erkamyaman/rust-anything/pull/2310) | fix(python): keep the unit's exception class and its arguments | 2026-12-13 | +750 / -47 | 5 | 90.5 |
| [#2312](https://github.com/erkamyaman/rust-anything/pull/2312) | fix(c): refuse packed structs and a char** that does not come from the first string | 2026-12-13 | +453 / -28 | 3 | 87.6 |
| [#2311](https://github.com/erkamyaman/rust-anything/pull/2311) | fix(effects): resolve imports before judging a call | 2026-12-13 | +282 / -6 | 5 | 86.0 |
| [#2307](https://github.com/erkamyaman/rust-anything/pull/2307) | fix(java): export statics from records, interfaces, enums and nested types | 2026-12-13 | +285 / -155 | 2 | 85.9 |
| [#2314](https://github.com/erkamyaman/rust-anything/pull/2314) | fix(php): carry keyed arrays as maps and refuse func_get_args | 2026-12-13 | +298 / -7 | 3 | 84.7 |
| [#2349](https://github.com/erkamyaman/rust-anything/pull/2349) | Read Python name bindings in source order | 2026-12-14 | +248 / -28 | 2 | 83.0 |
| [#1541](https://github.com/erkamyaman/rust-anything/pull/1541) | fix(effects): see a call with a space before its parenthesis (#1499) | 2026-12-05 | +116 / -10 | 5 | 80.8 |
| [#1784](https://github.com/erkamyaman/rust-anything/pull/1784) | fix(enable): name the switch a Java, Kotlin or Ruby shadow reads (#1714) | 2026-12-06 | +91 / -9 | 3 | 79.6 |
| [#2304](https://github.com/erkamyaman/rust-anything/pull/2304) | fix(powershell): ignore comments when reading RequiredModules | 2026-12-13 | +194 / -7 | 1 | 79.4 |
| [#2350](https://github.com/erkamyaman/rust-anything/pull/2350) | Count an exactly representable Python int in coverage | 2026-12-14 | +59 / -5 | 3 | 76.9 |
| [#2300](https://github.com/erkamyaman/rust-anything/pull/2300) | fix(effects): find fully qualified JVM calls | 2026-12-13 | +118 / -13 | 1 | 76.8 |
| [#2313](https://github.com/erkamyaman/rust-anything/pull/2313) | fix(shadow): make a journal line a valid record input line | 2026-12-13 | +77 / -3 | 3 | 76.4 |
| [#2306](https://github.com/erkamyaman/rust-anything/pull/2306) | fix(kotlin): give unsigned types their own bridge reason | 2026-12-13 | +70 / -16 | 2 | 75.7 |
| [#2309](https://github.com/erkamyaman/rust-anything/pull/2309) | docs: record the audited batch and the wire marker exception | 2026-12-13 | +207 / -1 | 3 | 74.8 |
| [#2305](https://github.com/erkamyaman/rust-anything/pull/2305) | fix(csharp): copy int.MaxValue and long.MinValue defaults | 2026-12-13 | +42 / -2 | 2 | 71.6 |
| [#2302](https://github.com/erkamyaman/rust-anything/pull/2302) | fix(cli): name shadow in cases help and the MCP cases tool | 2026-12-13 | +23 / -5 | 5 | 71.6 |
| [#2299](https://github.com/erkamyaman/rust-anything/pull/2299) | fix(explain): count classes in brief's exports heading | 2026-12-13 | +42 / -2 | 1 | 70.0 |
| [#2301](https://github.com/erkamyaman/rust-anything/pull/2301) | docs: name all four statuses and every manual switch | 2026-12-13 | +77 / -6 | 3 | 69.1 |
| [#2303](https://github.com/erkamyaman/rust-anything/pull/2303) | fix(swift): accept single-line raw string defaults | 2026-12-13 | +33 / -4 | 1 | 69.0 |
| [#1542](https://github.com/erkamyaman/rust-anything/pull/1542) | docs(shadow): name the switch each language reads (#1465) | 2026-12-05 | +45 / -7 | 6 | 68.4 |

## BaaRai/ARTEX

3 merged. 42978 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#1497](https://github.com/BaaRai/ARTEX/pull/1497) | fix(agent): bound the seed budget and keep transport timeouts as runner outages | 2026-12-15 | +203 / -32 | 5 | 89.1 |
| [#1496](https://github.com/BaaRai/ARTEX/pull/1496) | fix(scope): promote legacy host cidr row on operator approval | 2026-12-14 | +85 / -0 | 2 | 76.1 |
| [#1493](https://github.com/BaaRai/ARTEX/pull/1493) | sandbox: do not report a call's own context ending as a runner outage | 2026-12-14 | +27 / -5 | 3 | 71.2 |

## jpechaves/steam_api

4 merged. 4 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#196](https://github.com/jpechaves/steam_api/pull/196) | Add frozen_string_literal to every lib file | 2026-12-14 | +72 / -0 | 35 | 59.8 |
| [#199](https://github.com/jpechaves/steam_api/pull/199) | Skip git updates during a release dry run | 2026-12-14 | +37 / -7 | 3 | 54.1 |
| [#197](https://github.com/jpechaves/steam_api/pull/197) | Fix gemspec description, duplicate metadata and push host | 2026-12-15 | +13 / -4 | 4 | 52.1 |
| [#198](https://github.com/jpechaves/steam_api/pull/198) | Reject untracked files before releasing the gem | 2026-12-10 | +44 / -6 | 2 | 51.9 |

## laravel/rust

3 merged. 3526 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#205](https://github.com/laravel/rust/pull/205) | Keep job tests in a file Cargo runs | 2026-12-12 | +10 / -1 | 1 | 52.2 |
| [#208](https://github.com/laravel/rust/pull/208) | Call the sibling handler in the writing skill's action example | 2026-12-12 | +1 / -1 | 1 | 43.5 |
| [#206](https://github.com/laravel/rust/pull/206) | Drop the unused prelude import from the writing skill's action example | 2026-12-12 | +0 / -1 | 1 | 41.0 |

## console-rs/console

1 merged. 1205 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#321](https://github.com/console-rs/console/pull/321) | Treat an empty NO_COLOR as inactive | 2026-12-09 | +28 / -2 | 3 | 59.8 |

## rust-itertools/itertools

1 merged. 3191 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#1154](https://github.com/rust-itertools/itertools/pull/1154) | Fix documentation typos | 2026-12-13 | +3 / -3 | 2 | 50.1 |

## tj/terminal-table

1 merged. 1578 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#155](https://github.com/tj/terminal-table/pull/155) | Return false from Table#== for non-table objects | 2026-12-09 | +6 / -0 | 2 | 50.0 |

## crossterm-rs/crossterm

1 merged. 4291 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#1213](https://github.com/crossterm-rs/crossterm/pull/1213) | Fix typos in changelog and test names | 2026-12-08 | +6 / -6 | 2 | 48.9 |

## indexmap-rs/indexmap

1 merged. 2529 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#457](https://github.com/indexmap-rs/indexmap/pull/457) | Add insertion-order example to README | 2026-12-11 | +19 / -0 | 1 | 48.7 |

## console-rs/dialoguer

1 merged. 1626 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#376](https://github.com/console-rs/dialoguer/pull/376) | Fix typo in sort prompt docs | 2026-12-09 | +2 / -2 | 1 | 38.9 |

## console-rs/indicatif

1 merged. 5244 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#877](https://github.com/console-rs/indicatif/pull/877) | Fix typo in style docs | 2026-12-09 | +1 / -1 | 1 | 38.7 |

## withoutboats/heck

1 merged. 606 stars.

| PR | Title | Merged | +/- | Files | Score |
|---:|---|---|---:|---:|---:|
| [#72](https://github.com/withoutboats/heck/pull/72) | Document number handling in word boundaries | 2026-12-10 | +3 / -0 | 1 | 35.0 |

## Closed without a merge

58 pull requests were closed and never merged.

| PR | Title | Repo | Closed | Comments |
|---:|---|---|---|---:|
| [#1568](https://github.com/BaaRai/ARTEX/pull/1568) | feat(orchestration): add set_finding_status agent tool | `BaaRai/ARTEX` | 2026-12-16 | 2 |
| [#1575](https://github.com/BaaRai/ARTEX/pull/1575) | fix(intercept): make delete-rule matching boundary-aware (#1571) | `BaaRai/ARTEX` | 2026-12-16 | 2 |
| [#1562](https://github.com/BaaRai/ARTEX/pull/1562) | fix(agent): stop a worker when claim heartbeats cannot be renewed | `BaaRai/ARTEX` | 2026-12-16 | 2 |
| [#216](https://github.com/laravel/rust/pull/216) | Require a signed-in user for the example private channel | `laravel/rust` | 2026-12-15 | 4 |
| [#1492](https://github.com/BaaRai/ARTEX/pull/1492) | Hash the planning fingerprint with sha256 so FIPS PostgreSQL does not reject it | `BaaRai/ARTEX` | 2026-12-14 | 2 |
| [#215](https://github.com/laravel/rust/pull/215) | Point the auth skill at the auth docs | `laravel/rust` | 2026-12-13 | 1 |
| [#209](https://github.com/laravel/rust/pull/209) | Point the auth skill at the auth docs | `laravel/rust` | 2026-12-13 | 2 |
| [#211](https://github.com/laravel/rust/pull/211) | Expand the validation skill with custom rules, nested input, uploads, and PATCH | `laravel/rust` | 2026-12-12 | 3 |
| [#210](https://github.com/laravel/rust/pull/210) | Expand the queues skill into jobs, events, workflows, and scheduling | `laravel/rust` | 2026-12-12 | 3 |
| [#207](https://github.com/laravel/rust/pull/207) | Describe the migrations as Rust files in AGENTS.md | `laravel/rust` | 2026-12-11 | 1 |
| [#204](https://github.com/laravel/rust/pull/204) | Describe the CI build directory accurately | `laravel/rust` | 2026-12-11 | 1 |
| [#2259](https://github.com/sharkdp/fd/pull/2259) | Prefix ./ to a dash basename in {/} | `sharkdp/fd` | 2026-12-11 | 2 |
| [#458](https://github.com/indexmap-rs/indexmap/pull/458) | Document consistency guarantees | `indexmap-rs/indexmap` | 2026-12-11 | 1 |
| [#1420](https://github.com/redis/redis-rb/pull/1420) | Make unsubscribe commands no-ops when not subscribed | `redis/redis-rb` | 2026-12-11 | 3 |
| [#73](https://github.com/withoutboats/heck/pull/73) | Add space case conversion | `withoutboats/heck` | 2026-12-10 | 1 |
| [#185](https://github.com/laravel/rust/pull/185) | Assert the welcome page component and version value | `laravel/rust` | 2026-12-10 | 0 |
| [#184](https://github.com/laravel/rust/pull/184) | Handle missing Rust tools in the docs-path helper | `laravel/rust` | 2026-12-10 | 0 |
| [#186](https://github.com/laravel/rust/pull/186) | Return Inertia forms to their page when the session expires | `laravel/rust` | 2026-12-10 | 0 |
| [#187](https://github.com/laravel/rust/pull/187) | Test the Inertia error page for missing routes | `laravel/rust` | 2026-12-10 | 0 |
| [#188](https://github.com/laravel/rust/pull/188) | Document how to test a CSRF failure | `laravel/rust` | 2026-12-10 | 0 |
| [#193](https://github.com/laravel/rust/pull/193) | Make the default seeder safe to run twice | `laravel/rust` | 2026-12-10 | 1 |
| [#197](https://github.com/laravel/rust/pull/197) | Require authentication for the sample private channel | `laravel/rust` | 2026-12-10 | 0 |
| [#198](https://github.com/laravel/rust/pull/198) | Test the health endpoint | `laravel/rust` | 2026-12-10 | 0 |
| [#191](https://github.com/laravel/rust/pull/191) | Polish the error page and welcome accessibility | `laravel/rust` | 2026-12-09 | 0 |
| [#192](https://github.com/laravel/rust/pull/192) | Remove the restart listener on hot replacement | `laravel/rust` | 2026-12-09 | 1 |
| [#1](https://github.com/Bindles/rustup/pull/1) | probe: block test | `Bindles/rustup` | 2026-12-09 | 0 |
| [#300](https://github.com/matklad/once_cell/pull/300) | Document no_std support in the README | `matklad/once_cell` | 2026-12-09 | 0 |
| [#1834](https://github.com/chronotope/chrono/pull/1834) | Document that subtracting DateTimes cannot overflow | `chronotope/chrono` | 2026-12-09 | 1 |
| [#2015](https://github.com/erkamyaman/rust-anything/pull/2015) | [alternative] fix(effects): see Java and Kotlin print method references | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2014](https://github.com/erkamyaman/rust-anything/pull/2014) | [alternative] fix(effects): read Swift raw strings and nested block comments | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#778](https://github.com/rust-lang/hashbrown/pull/778) | Document that iter_mut order is not stable | `rust-lang/hashbrown` | 2026-12-09 | 1 |
| [#2008](https://github.com/erkamyaman/rust-anything/pull/2008) | [alternative] fix(effects): treat PHP $GLOBALS as shared state | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2006](https://github.com/erkamyaman/rust-anything/pull/2006) | [alternative] fix(effects): treat PowerShell culture and time zone reads as environment | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2005](https://github.com/erkamyaman/rust-anything/pull/2005) | [alternative] fix(effects): keep C# exports that read Dns, Process or Path | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2004](https://github.com/erkamyaman/rust-anything/pull/2004) | [alternative] fix(effects): match PowerShell cmdlet names only at a name boundary | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2013](https://github.com/erkamyaman/rust-anything/pull/2013) | [alternative] fix(explore): write Python call sequences in Python | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2012](https://github.com/erkamyaman/rust-anything/pull/2012) | [alternative] fix(http): report a missing http/ folder as failed, without an OS error | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2011](https://github.com/erkamyaman/rust-anything/pull/2011) | [alternative] fix(lift): name --build in every replay-in-CI hint | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2010](https://github.com/erkamyaman/rust-anything/pull/2010) | [alternative] fix(app): name the repository and command in the shadow hint | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2007](https://github.com/erkamyaman/rust-anything/pull/2007) | [alternative] fix(ruby,php): read numeric defaults with underscores and radix prefixes | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#2009](https://github.com/erkamyaman/rust-anything/pull/2009) | [alternative] fix(effects): keep C exports that read the process ids | `erkamyaman/rust-anything` | 2026-12-09 | 2 |
| [#167308](https://github.com/rust-lang/rust/pull/167308) | Saturate io::Chain and BufReader lower size hints | `rust-lang/rust` | 2026-12-09 | 2 |
| [#455](https://github.com/Byron/dua-cli/pull/455) | Fix walk roots that end in a parent component | `Byron/dua-cli` | 2026-12-09 | 1 |
| [#436](https://github.com/rust-cli/env_logger/pull/436) | Escape control bytes when the color feature is off | `rust-cli/env_logger` | 2026-12-09 | 1 |
| [#189](https://github.com/laravel/rust/pull/189) | List the local requirements in the README | `laravel/rust` | 2026-12-09 | 1 |
| [#150](https://github.com/tj/terminal-table/pull/150) | Invalidate rendered rows when a table changes | `tj/terminal-table` | 2026-12-09 | 1 |
| [#183](https://github.com/laravel/rust/pull/183) | Use Transaction and Connection in the database skill | `laravel/rust` | 2026-12-09 | 1 |
| [#234](https://github.com/colored-rs/colored/pull/234) | Reject non-ASCII input in hex color parsing | `colored-rs/colored` | 2026-12-09 | 1 |
| [#566](https://github.com/rails/sprockets-rails/pull/566) | [CI control] Verify base branch failures | `rails/sprockets-rails` | 2026-12-08 | 0 |
| [#1](https://github.com/Bindles/sprockets-rails/pull/1) | [DN] base CI control | `Bindles/sprockets-rails` | 2026-12-08 | 0 |
| [#381](https://github.com/rust-cli/anstyle/pull/381) | Remove unnecessary unsafe from OSC dispatch | `rust-cli/anstyle` | 2026-12-08 | 1 |
| [#1271](https://github.com/toml-rs/toml/pull/1271) | Document repeated key spelling limitation | `toml-rs/toml` | 2026-12-08 | 1 |
| [#880](https://github.com/tokio-rs/bytes/pull/880) | Add optional stable_deref_trait implementations | `tokio-rs/bytes` | 2026-12-08 | 0 |
| [#1248](https://github.com/pest-parser/pest/pull/1248) | Document PUSH_LITERAL in pest_derive | `pest-parser/pest` | 2026-12-08 | 1 |
| [#3139](https://github.com/serde-rs/serde/pull/3139) | Bound quoted strings in Unexpected errors | `serde-rs/serde` | 2026-12-08 | 0 |
| [#230](https://github.com/BurntSushi/walkdir/pull/230) | Fix st_mode casts for 32-bit Android | `BurntSushi/walkdir` | 2026-12-08 | 0 |
| [#969](https://github.com/mitsuhiko/insta/pull/969) | Document collapsing snapshots on GitHub | `mitsuhiko/insta` | 2026-12-08 | 0 |
| [#158](https://github.com/fharookshaik/fibonacci-series/pull/158) | commit => elixir_fibonacci.exs , ruby_fibonacci_recursive.rb | `fharookshaik/fibonacci-series` | 2026-09-30 | 2 |
