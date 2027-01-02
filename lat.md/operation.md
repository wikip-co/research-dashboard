# Start a private review desk

Run `uv sync --frozen` beside a sibling `research-pipeline` checkout (Python 3.13+) and start the desk with [[launch]].

- **Config:** [[launch]] sources `RESEARCH_PIPELINE_ENV` (default `$HOME/.config/research-pipeline.env`). Set `DASH_STATE` to a private directory and configure `SCHOLAR_ALERTS_DB` and `RESEARCH_WIKI_REPO`.
- **Network binding:** [[serve.py]] binds loopback port 8765 by default; `DASH_LAN` optionally adds a configured private IPv4 address (`/24` or narrower). The app has no authentication — keep it on a trusted network.
- **Worker lifecycle:** [[app.py#lifespan]] initializes [[store.py]] and starts one background worker in [[jobs.py#worker]]. Never start a second worker on the same `DASH_STATE`.

## Statement review, glossary apply, and placement

Review statements in `#review/statements/<id>` with exact source offsets, opt-in glossary context, and confirmed destination mappings.

- **Optimistic saves:** [[extracts.py#save]] validates both version and `expected_digest` before appending to [[store.py]]; stale clients must reload on conflict.
- **Opt-in glossary:** [[extracts.py]] invokes the sibling pipeline's `glossary.py` to build a source-backed glossary (abbreviations, compound groups, models, comparators, units) and offers one-click opt-in apply in [[static/statements.js]] with source offsets and automatic post-save rebinding.
- **Catalog & confirmed mappings:** [[placement.py#resolve]] uses an mtime-cached catalog and `taxonomy.resolve_destination`, persists confirmed overrides via [[placement.py#record_mapping]] in `editorial_mappings`, and raises warnings when a previously saved page disappears.
- **Nested headings:** [[extracts.py#markdown]] renders up to three parent headings (`topic_parents`) once per shared branch; neither Keep nor heading edits modify public wiki pages.

## Multi-paper article composition

Open `#review/composition` to assemble kept statements across papers into a reversible, publisher-checked page draft.

- **Workspace actions:** [[composition.py#preview]] and [[static/composition.js#articlePreview]] group current keeps by destination; editors can reorder items, edit hierarchical headings, save revisions (`save_draft`), and roll back (`undo_draft`).
- **Guarded merge & unmerge:** [[composition.py#check_merge_compatibility]] flags material differences (species, population, dose, direction) before [[composition.py#merge_draft_items]] combines entries; [[composition.py#unmerge_draft_item]] restores every original item with provenance intact.
- **Publisher-bound validation:** [[composition.py#validate_rendered_markdown]] reuses `wiki-research-publisher` footnote splitting, author deduplication, and Markdown rules (blocking only newly introduced issues, keeping new headings ahead of trailing `[Archive]`/`[Link]` footnotes) and runs `git apply --check` before allowing diff-bound approval (`approve_draft`).
- **Mock publication transport:** [[composition.py#propose_publication]] requires an approval matching the current diff SHA-256 and records a simulated (`mock`) receipt without touching GitHub or public articles.

## Job queue, batch recovery, and 12-stage telemetry

Monitor jobs in `#runs` and end-to-end funnel metrics in `#system/workflow`.

- **Lock-free sync & cancellation:** [[jobs.py#queue_once]] executes `sync` jobs outside `inference.lock`, supports cancelling `systemctl start` waits, and recovers completed samples or candidates inside `finally:` if a batch stops early.
- **Batch ranking:** **Selected batch → Extract private statements only** uses [[selection.py#choose]] and supports `clef` (recommended 3-slot shortlist), `current` (deterministic fallback), `position`, `hybrid`, and `coverage` (`balanced` is retired from defaults); Clef title triage (`--triage`) is configured separately from shortlist scoring.
- **12-stage telemetry:** [[metrics.py#workflow_report]] reports counts and timings across all 12 stages in `#system/workflow`, strictly separating genuine receipts from simulated (`mock`) receipts.

## Masked comparisons

Use [[trials.py#schedule]] to install a masked shortlist comparison under `DASH_STATE` without exposing raw private packets to public builds.

- **Supported rounds:** `pilot`, `replication` (EXP-0029 single-exposure), and `exp0033` (3-method unseen comparison), each stored in its own SQLite WAL-mode `results.db`.
- **Install command:** `.venv/bin/python trials.py --round <pilot|replication|exp0033> --install "$RATINGS" "$OUTLINES"` (refuses to overwrite an existing round directory).
- **Review & timing:** Open `/comparisons` (or `/comparisons?round=replication` / `?round=exp0033`). [[static/comparisons.js#clock|The screen timer]] pauses when hidden or idle and tracks active vs wall time.
- **Summaries:** After all screens are saved, open `#review/results` or run `trials.py --round <round> --effort` ([[trials.py#effort]], [[trials.py#summary]], [[trials.py#report]]). Trial ratings never approve contributions or enter `#review/composition`.

## Troubleshooting and verification

Start with a verified private sample via [[samples.py#register]] and verify state transitions with offline tests.

- A sample uses a negative ID separate from draft cards; a saved statement, a composed draft, a mock receipt, and a live published page are four distinct events.
- Inspect [[jobs.py]] for interrupted batches, [[placement.py]] for stale destinations, and [[metrics.py#workflow_report]] for genuine vs simulated receipt counts.
- Run `uv run pytest -v` covering [[tests/test_app.py]], [[tests/test_composition.py]], and [[tests/test_metrics.py]].

See [[diagrams|the system views]] and [[lat|the component overview]].
