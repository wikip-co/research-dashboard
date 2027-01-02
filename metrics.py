"""End-to-end 12-stage publication workflow instrumentation and receipt reconciliation.

Separates genuine receipts from simulated test receipts at every stage.
A passing test, statement keep, local commit, or site build can never independently
establish a reader-visible published article.
"""

from __future__ import annotations

import json
import statistics
import time
from collections import defaultdict

import store as s

STAGES = (
    "incoming_article",
    "successful_retrieval",
    "verified_source_archive",
    "extracted_candidate_statements",
    "editorially_accepted_statements",
    "composed_article_contribution",
    "approved_markdown",
    "publication_proposal",
    "pull_request",
    "merge",
    "verified_deployment",
    "reader_visible_article",
)

VALID_STATUSES = (
    "ok",
    "approved",
    "proposed_simulated",
    "rejected",
    "failed",
    "retried",
)


def record_event(
    *,
    event_key: str,
    stage: str,
    article_key: str = "",
    doi: str = "",
    destination: str = "",
    simulated: bool = True,
    status: str = "ok",
    seconds: float | None = None,
    payload: dict | None = None,
    created: float | None = None,
) -> dict:
    """Idempotently record a workflow stage event. Duplicate event_keys never inflate counts."""
    if stage not in STAGES:
        raise ValueError(f"Unknown workflow stage: {stage}")
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid event status: {status}")
    if not event_key or not isinstance(event_key, str):
        raise ValueError("event_key is required for idempotency.")
    if seconds is not None and (seconds < 0 or seconds > 86400 * 30):
        raise ValueError("Invalid duration.")

    ts = float(created) if created is not None else time.time()
    payload_json = json.dumps(payload or {}, sort_keys=True, ensure_ascii=False)

    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        existing = c.execute(
            "SELECT id FROM workflow_events WHERE event_key=?", (event_key,)
        ).fetchone()
        if existing:
            return {"id": existing["id"], "duplicate_suppressed": True, "stage": stage}
        cur = c.execute(
            "INSERT INTO workflow_events("
            "event_key,stage,article_key,doi,destination,simulated,status,seconds,payload,created"
            ") VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                event_key,
                stage,
                article_key.strip(),
                doi.strip().casefold(),
                destination.strip(),
                1 if simulated else 0,
                status,
                seconds,
                payload_json,
                ts,
            ),
        )
        return {"id": cur.lastrowid, "duplicate_suppressed": False, "stage": stage}


def _reconcile_events(events: list[dict]) -> dict:
    """Reconcile raw events into unique stage counts, multi-paper links, failure/recovery & lead time."""
    # Track unique entities (article/doi/destination) per stage with terminal ok/approved status
    stage_entities: dict[str, set[str]] = {st: set() for st in STAGES}
    stage_failures: dict[str, int] = {st: 0 for st in STAGES}
    stage_rejections: dict[str, int] = {st: 0 for st in STAGES}
    stage_retries: dict[str, int] = {st: 0 for st in STAGES}

    failed_entities: dict[tuple[str, str], float] = {}
    recovered_entities: set[tuple[str, str]] = set()
    page_sources: dict[str, set[str]] = defaultdict(set)
    discovery_ts: dict[str, float] = {}
    reader_visible_ts: dict[str, float] = {}
    # Also track per-destination prerequisites so a failed deployment or unmerged PR
    # cannot falsely satisfy reader_visible_article!
    dest_stages_ok: dict[str, set[str]] = defaultdict(set)
    dest_failed_deploy: set[str] = set()

    for ev in sorted(events, key=lambda r: (r["created"], r["id"])):
        st = ev["stage"]
        status = ev["status"]
        dest = ev["destination"]
        doi = ev["doi"]
        akey = ev["article_key"]
        entity = (
            dest if st in STAGES[5:] and dest else (doi or akey or f"ev:{ev['id']}")
        )

        if dest and doi:
            page_sources[dest].add(doi)
        if st == "incoming_article" and status == "ok":
            if doi:
                discovery_ts.setdefault(doi, ev["created"])
            if dest:
                discovery_ts.setdefault(dest, ev["created"])

        if status == "failed":
            stage_failures[st] += 1
            failed_entities[(st, entity)] = ev["created"]
            if st == "verified_deployment" and dest:
                dest_failed_deploy.add(dest)
            continue
        if status == "rejected":
            stage_rejections[st] += 1
            continue
        if status == "retried":
            stage_retries[st] += 1
            continue

        # Successful / approved / proposed_simulated event
        if (st, entity) in failed_entities:
            recovered_entities.add((st, entity))
        if st == "verified_deployment" and dest:
            dest_failed_deploy.discard(dest)

        # Enforce strict prerequisite integrity for reader_visible_article:
        # Must have verified_deployment ok and not be in failed_deployment state!
        if st == "reader_visible_article":
            if dest and (
                "verified_deployment" not in dest_stages_ok[dest]
                or dest in dest_failed_deploy
            ):
                stage_failures[st] += 1
                continue
            if dest:
                reader_visible_ts.setdefault(dest, ev["created"])
                for src_doi in page_sources.get(dest, ()):
                    reader_visible_ts.setdefault(src_doi, ev["created"])
            elif doi:
                reader_visible_ts.setdefault(doi, ev["created"])

        stage_entities[st].add(entity)
        if dest:
            dest_stages_ok[dest].add(st)

    # Discovery-to-publication lead times (only where both timestamps exist!)
    lead_times = []
    for k, pub_t in reader_visible_ts.items():
        if k in discovery_ts and pub_t >= discovery_ts[k]:
            lead_times.append(pub_t - discovery_ts[k])

    total_failures = sum(stage_failures.values())
    total_failed_entities = len(failed_entities)
    return {
        "stages": {
            st: {
                "unique_completed": len(stage_entities[st]),
                "failures": stage_failures[st],
                "rejections": stage_rejections[st],
                "retries": stage_retries[st],
            }
            for st in STAGES
        },
        "many_papers_to_one_page": {
            dest: {"contributing_papers": len(dois), "dois": sorted(dois)}
            for dest, dois in sorted(page_sources.items())
            if dois
        },
        "pipeline_failures": total_failures,
        "recovered_failures": len(recovered_entities),
        "recovery_rate": (
            round(len(recovered_entities) / total_failed_entities, 4)
            if total_failed_entities
            else None
        ),
        "median_discovery_to_publication_seconds": (
            round(statistics.median(lead_times), 2) if lead_times else None
        ),
        "verified_reader_visible_pages": len(stage_entities["reader_visible_article"]),
    }


def workflow_report() -> dict:
    """Aggregate complete 12-stage workflow metrics from desk.db without inflating or fabricating numbers."""
    with s.db() as c:
        # 1. Statement-level latest decisions & deduplicated timing
        stmt_rows = c.execute(
            """
            WITH history AS (
              SELECT card, ordinal, data,
                row_number() OVER w AS seq,
                min(coalesce(json_extract(data,'$.seconds'),0)) OVER full_h AS shortest,
                sum(coalesce(json_extract(data,'$.seconds'),0)) OVER full_h AS seconds
              FROM statement_edits
              WINDOW w AS (PARTITION BY card, ordinal ORDER BY id DESC),
                     full_h AS (PARTITION BY card, ordinal)
            )
            SELECT h.card, h.ordinal, h.seconds, h.shortest,
              json_extract(h.data,'$.choice') AS choice,
              json_extract(h.data,'$.text') != json_extract(e.doc,'$.items[' || h.ordinal || '].text') AS changed
            FROM history h JOIN extracts e ON e.card = h.card
            WHERE h.seq = 1 AND json_extract(h.data,'$.choice') IN ('keep', 'skip')
            """
        ).fetchall()

        decided = len(stmt_rows)
        keeps = [r for r in stmt_rows if r["choice"] == "keep"]
        unchanged_keeps = sum(1 for r in keeps if not r["changed"])
        edited_keeps = sum(1 for r in keeps if r["changed"])
        timed_stmts = [r for r in stmt_rows if r["shortest"] > 0]
        statement_review_seconds = sum(r["seconds"] for r in timed_stmts)
        # Correction time from edited statements with complete timing
        correction_seconds = sum(
            r["seconds"] for r in timed_stmts if r["choice"] == "keep" and r["changed"]
        )

        # 2. Card-level review factual error count (if any decisions exist)
        card_decisions = c.execute(
            "SELECT data FROM decisions WHERE id IN (SELECT max(id) FROM decisions GROUP BY card)"
        ).fetchall()
        factual_reviewed = len(card_decisions)
        factual_errors = sum(
            1 for r in card_decisions if json.loads(r["data"]).get("factual") is True
        )

        # 3. Composition assembly time & approval time (distinct from statement keeps!)
        assembly_seconds = float(
            c.execute(
                "SELECT coalesce(sum(active_seconds), 0) FROM composition_history"
            ).fetchone()[0]
        )
        approval_rows = c.execute(
            "SELECT id, destination, status, seconds, diff_sha256, created FROM article_approvals"
        ).fetchall()
        approval_seconds = sum(float(r["seconds"] or 0.0) for r in approval_rows)
        unique_approved_destinations = {
            r["destination"] for r in approval_rows if r["status"] == "approved"
        }

        # 4. Separate genuine vs simulated workflow_events
        all_events = [
            dict(r)
            for r in c.execute("SELECT * FROM workflow_events ORDER BY created, id")
        ]
        genuine_events = [e for e in all_events if not e["simulated"]]
        simulated_events = [e for e in all_events if e["simulated"]]

        # 5. Jobs & infrastructure telemetry
        job_rows = c.execute(
            "SELECT state, started, finished, options FROM jobs"
        ).fetchall()
        job_failures = sum(1 for j in job_rows if j["state"] == "failed")
        job_durations = [
            float(j["finished"] - j["started"])
            for j in job_rows
            if j["started"] is not None
            and j["finished"] is not None
            and j["finished"] >= j["started"]
        ]

        # 6. Extract & composition counts
        extract_count = c.execute("SELECT count(*) FROM extracts").fetchone()[0]
        candidate_count = int(
            c.execute(
                "SELECT coalesce(sum(json_array_length(doc, '$.items')), 0) FROM extracts"
            ).fetchone()[0]
        )
        draft_count = c.execute("SELECT count(*) FROM composition_drafts").fetchone()[0]
        receipt_rows = c.execute(
            "SELECT simulated, status, destination FROM publication_receipts"
        ).fetchall()

    genuine_rec = _reconcile_events(genuine_events)
    simulated_rec = _reconcile_events(simulated_events)

    total_active_seconds = (
        statement_review_seconds + assembly_seconds + approval_seconds
    )
    total_active_hours = (
        total_active_seconds / 3600.0 if total_active_seconds > 0 else 0.0
    )

    # Genuine reader-visible articles come ONLY from genuine reconciled reader_visible_article events
    genuine_published_pages = genuine_rec["verified_reader_visible_pages"]

    return {
        "effort": {
            "source_verification_seconds": None,  # Unknown on statement desk unless phase-timed
            "statement_review_seconds": round(statement_review_seconds, 2)
            if timed_stmts
            else None,
            "correction_seconds": round(correction_seconds, 2) if timed_stmts else None,
            "article_assembly_seconds": round(assembly_seconds, 2),
            "approval_seconds": round(approval_seconds, 2),
            "total_active_editorial_seconds": round(total_active_seconds, 2)
            if total_active_seconds > 0
            else None,
        },
        "quality": {
            "decided_statements": decided,
            "kept_statements": len(keeps),
            "unchanged_keeps": unchanged_keeps,
            "edited_keeps": edited_keeps,
            "unchanged_acceptance_rate": round(unchanged_keeps / decided, 4)
            if decided
            else None,
            "material_correction_rate": round(edited_keeps / decided, 4)
            if decided
            else None,
            "factual_error_rate": round(factual_errors / factual_reviewed, 4)
            if factual_reviewed
            else None,
            "factual_reviewed_cards": factual_reviewed,
        },
        "throughput": {
            "useful_statements_per_hour": (
                round(
                    3600.0
                    * sum(r["choice"] == "keep" for r in timed_stmts)
                    / statement_review_seconds,
                    2,
                )
                if statement_review_seconds > 0
                else None
            ),
            "approved_articles_count": len(unique_approved_destinations),
            "approved_articles_per_hour": (
                round(len(unique_approved_destinations) / total_active_hours, 2)
                if total_active_hours > 0 and unique_approved_destinations
                else None
            ),
            "published_articles_count": genuine_published_pages,
            "published_articles_per_hour": (
                round(genuine_published_pages / total_active_hours, 2)
                if total_active_hours > 0 and genuine_published_pages > 0
                else None
            ),
        },
        "desk_inventory": {
            "extracted_sources": extract_count,
            "candidate_statements": candidate_count,
            "composition_drafts": draft_count,
            "genuine_receipts": sum(1 for r in receipt_rows if not r["simulated"]),
            "simulated_receipts": sum(1 for r in receipt_rows if r["simulated"]),
        },
        "operations": {
            "jobs_total": len(job_rows),
            "jobs_failed": job_failures,
            "total_job_runtime_seconds": round(sum(job_durations), 2)
            if job_durations
            else None,
            "model_inference_cost": "unknown",
        },
        "genuine": genuine_rec,
        "simulated": simulated_rec,
    }
