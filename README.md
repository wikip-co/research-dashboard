# Research dashboard

[Published guide](https://wikip-co.github.io/research-dashboard/) · [Component guide](lat.md/lat.md) · [Research handbook](https://wikip-co.github.io/wikip-research-project/)

[Architecture, commands, modules and behavior diagrams](docs/diagrams/README.md)

Private local editorial desk for reviewing papers by statement, composing multi-paper wiki page drafts, running masked ranking trials, and monitoring 12-stage workflow telemetry alongside [`research-pipeline`](https://github.com/wikip-co/research-pipeline).

> **Security & publication boundary:** The app has no authentication — keep it on loopback port 8765 or a trusted private LAN (`DASH_LAN`). Saved statements, composition approvals, and mock receipts never modify public wiki pages or push to GitHub.

## Views at a Glance

| Route | What you do there | Backing modules |
| --- | --- | --- |
| `#overview` | Next pending drafts, local model status, Scholar inbox counts | `app.py`, `jobs.py`, `store.py` |
| `#review` & `#review/<id>` | Review article cards and trigger **Find more statements** | `store.py`, `jobs.py` |
| `#review/statements/<id>` | Review statements against verified quotes, apply opt-in glossary suggestions, choose destinations & nested headings | `extracts.py`, `placement.py`, `static/statements.js` |
| `#review/composition` | Reversible multi-paper **Article Composition** workspace: reorder, hierarchical headings, merge/unmerge/undo, publisher delta validation + `git apply --check`, diff-bound approval, mock publication | `composition.py`, `static/composition.js` |
| `#review/passages` | Blind related-passage comparison ratings | `study.py` |
| `#review/results` & `/comparisons` | Masked shortlist trials (`pilot`, `replication` / EXP-0029, and `exp0033` rounds) and completed summaries | `trials.py`, `static/comparisons.js` |
| `#runs` | Queue, cancel, and inspect background sync, extraction, and batch jobs (with partial-batch recovery) | `jobs.py`, `selection.py`, `samples.py`, `daily.py` |
| `#alerts` | Read-only search over stored Scholar alerts | `store.py` |
| `#system` & `#system/workflow` | Local model readiness, host resources, and **12-stage workflow telemetry** (strictly separating genuine vs simulated receipts) | `jobs.py`, `metrics.py` |

## Prepare & Run the Desk

Requires Python 3.13+ beside a sibling `research-pipeline` checkout.

```bash
uv sync --frozen
./launch
```

Review [private setup and startup behavior](lat.md/operation.md) before launching. Startup initializes SQLite under `DASH_STATE` and runs one background worker. Run `uv run pytest -v` to execute all offline unit tests (`test_app.py`, `test_composition.py`, `test_metrics.py`).

## Key Capabilities

### 1. Statement review & opt-in glossary context (`extracts.py`, `static/statements.js`)

- **Verified source binding:** Compares the archive receipt, article text, packet digest, and exact zero-based character offsets before displaying or saving edits.
- **Digest-checked optimistic saves:** Saves check both edit version and `expected_digest` so stale tabs fail safely instead of overwriting newer edits.
- **Opt-in one-click glossary apply:** Builds a deterministic paper glossary (abbreviations, compound group codes, models, populations, units, comparators) via `research-pipeline/evals/glossary.py` and offers an opt-in one-click apply button with source offsets (cleanly rebound after re-renders).
- **Wording & scope checks:** Flags missing qualifiers, strong claims, unfamiliar abbreviation expansions, and condition-like subjects without altering saved wording.

### 2. Catalog-first placement & confirmed mappings (`placement.py`)

- **Mtime-cached catalog:** Caches the target wiki domain catalog by file modification time for fast destination lookups.
- **Confirmed editorial mappings:** Persists confirmed subject-to-page overrides in `editorial_mappings`, surfaces them as top candidates, and warns when a previously confirmed destination no longer exists in the catalog.
- **Hierarchical headings:** Supports up to three parent headings (`topic_parents`, broad → narrow) and reuses saved subject paths across papers.

### 3. Reversible multi-paper Article Composition (`composition.py`, `static/composition.js`)

- **Workspace controls:** Groups verified kept statements across papers by destination, supports drag/button reordering, hierarchical `##`/`###` heading paths, and full revision history (`undo_draft`).
- **Material-difference-guarded merge/unmerge:** `check_merge_compatibility` detects conflicting populations, models, doses, or directions before merging; merged items preserve full source provenance and can be cleanly unmerged (`unmerge_draft_item`).
- **Publisher-bound validation & diff approval:** Reuses `wiki-research-publisher` footnote matching and Markdown validation rules (blocking only problems introduced by the draft), checks `git apply --check`, binds explicit human approval to the exact diff SHA-256, and records mock publication receipts (`transport: mock`) separately from real publications.

### 4. Masked trials & EXP-0033 (`trials.py`)

- Supports three isolated SQLite WAL-mode rounds: `pilot`, `replication` (EXP-0029), and `exp0033` (3-method unseen comparison).
- Install a prepared round under the same `DASH_STATE`:

```bash
.venv/bin/python trials.py --round exp0033 --install "$RATINGS" "$OUTLINES"
```

### 5. Resilient queue & 12-stage telemetry (`jobs.py`, `metrics.py`)

- **Lock-free sync & cancellable startup:** Runs `sync` jobs outside `inference.lock`, supports cancelling `systemctl start` waits, and recovers completed samples/candidates in `finally:` even when a batch stops early.
- **Private batch controls:** **Selected batch → Extract private statements only** lets you choose ranking (`clef` recommended at 3 slots, `current` deterministic fallback, `position`, `hybrid`, `coverage`; `balanced` retired from defaults) and optional Clef title triage (`--triage`) separately from shortlist scoring.
- **Optional daily sample timer (`daily.py`):** `research-desk-sample.timer` queues at most one private section job per day when capacity is idle and undecided highlights are below three; never starts models, syncs Gmail, or publishes.
- **12-stage workflow telemetry (`#system/workflow`):** Tracks intake through publication readiness while strictly separating genuine receipts from simulated (`mock`) receipts so simulated tests never inflate real publication metrics.

## Importing Standalone Samples

```bash
uv run --frozen python samples.py "$RUN/case001/sections"
```

Imports a verified `research-pipeline/evals/section_batch.py` folder under a separate negative sample ID that never enters article approval rates.

## License

MIT
