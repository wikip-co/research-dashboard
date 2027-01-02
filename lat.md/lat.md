# research-dashboard

Private editorial desk for statement review, multi-paper article composition, masked ranking trials, and 12-stage workflow telemetry.

## What it owns

Turns verified `research-pipeline` outputs into versioned private editorial state and validated composition drafts without modifying public wiki pages.

| Area | Modules | Outputs & safety stops |
| --- | --- | --- |
| **Web API & storage** | [[serve.py]], [[app.py#lifespan]], [[store.py]] | Loopback port 8765 (or trusted private LAN), append-only edit history, no public exposure |
| **Statement review** | [[extracts.py#save]], [[static/statements.js]], [[samples.py#register]] | Digest- and version-checked saves, opt-in one-click glossary apply, isolated sample IDs |
| **Placement & taxonomy** | [[placement.py#resolve]], [[placement.py#record_mapping]] | Mtime-cached catalog, confirmed `editorial_mappings`, stale-destination warnings |
| **Article composition** | [[composition.py#preview]], [[composition.py#merge_draft_items]], [[composition.py#propose_publication]], [[static/composition.js#articlePreview]] | Reorder, nested headings, guarded merge/unmerge/undo, publisher delta checks + `git apply --check`, diff-bound approval, mock transport |
| **Jobs & scheduling** | [[jobs.py#queue_once]], [[jobs.py#worker]], [[selection.py#choose]], [[daily.py#enqueue]] | Lock-free `sync`, cancellable `systemctl start`, partial-batch recovery in `finally:` |
| **Trials & telemetry** | [[trials.py#schedule]], [[study.py#prepare]], [[metrics.py#workflow_report]] | Isolated `pilot`/`replication`/`exp0033` WAL rounds and 12-stage telemetry separating genuine vs simulated receipts |

See the [system handbook](https://wikip-co.github.io/wikip-research-project/) for handoffs and [component diagrams](https://github.com/wikip-co/research-dashboard/tree/main/docs/diagrams) for visual maps.

## Operating rule

Verify source digest, offsets, and edit version before appending; keep private decisions and simulated receipts strictly separate from real publications.

- Export only current keeps, and count all positive timed intervals (including repeated edits and skips) in effort metrics.
- Never run two workers against the same `DASH_STATE` SQLite database.

## Verification

Run the offline pytest suite before changing storage, composition validation, placement, job locking, or metrics logic.

- Run `uv run pytest -v` covering [[tests/test_app.py]], [[tests/test_composition.py]], and [[tests/test_metrics.py]].
- Inspect the original quotation and surrounding passage alongside any opt-in glossary suggestion or merged bullet.

## Explore

Follow the desk startup, composition workflow, and trial procedures or inspect the diagrams.

- [[operation|Start a private review desk]]
- [[diagrams|Architecture and behavior]]
- [All components](https://wikip-co.github.io/wikip-research-project/repositories/)
