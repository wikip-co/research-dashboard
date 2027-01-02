# research-dashboard diagrams

Visual maps of the desk architecture, statement review, multi-paper composition, job queue, and telemetry alongside [[operation|the operating guide]].

The [editable gallery](https://github.com/wikip-co/research-dashboard/tree/main/docs/diagrams) holds editable specs, Mermaid sources, and the TLA+ edit-path verification report.

## Architecture

Trusted browser clients, FastAPI desk, statement/composition workspaces, WAL SQLite stores, lock-free sync worker, and 12-stage telemetry.

![research-dashboard Architecture](../docs/diagrams/architecture.png)

## Flow and failure paths

Digest and version checks for statement saves, opt-in glossary apply, composition validation (`git apply --check`), and diff-bound approval.

![research-dashboard Flow and failure paths](../docs/diagrams/flow.png)

## Module dependencies

Python and browser module map covering `composition.py`, `extracts.py`, `placement.py`, `samples.py`, `selection.py`, `trials.py`, `metrics.py`, and `study.py`.

![research-dashboard Module dependencies](../docs/diagrams/modules.png)

## Command entry points

Launcher, Uvicorn server, CLI importers (`samples.py`, `trials.py`), and desk workspace views (`#review/composition`, `#system/workflow`).

![research-dashboard Command entry points](../docs/diagrams/cli.png)

## State machine

Background job states including lock-free sync, cancellable model startup, and partial-batch recovery.

![research-dashboard State machine](../docs/diagrams/lifecycle.png)

## Checked statechart

Bounded TLA+ model checking when a versioned statement edit can append cleanly.

![research-dashboard Checked statechart](../docs/diagrams/statechart.png)

## Review and export

Trace a verified statement from private review to grouped Markdown outline and evidence JSON.

![research-dashboard Review and export](../docs/diagrams/decisions.png)
