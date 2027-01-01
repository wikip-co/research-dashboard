"""Tests for Priority 5: 12-stage publication workflow instrumentation & receipt reconciliation."""

import pytest
from fastapi.testclient import TestClient

import app
import jobs
import metrics
import store as s

BASE = "http://127.0.0.1:8765"
HEADERS = {"Origin": BASE, "X-Research": "desk"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "STATE", tmp_path / "state")
    monkeypatch.setattr(s, "ROOT", tmp_path)
    monkeypatch.setattr(s, "ALERTS", tmp_path / "alerts.db")
    monkeypatch.setattr(s, "CONTENT", tmp_path / "content")
    monkeypatch.setattr(jobs, "worker", lambda event: None)
    monkeypatch.setattr(jobs, "services", list)
    monkeypatch.setattr(app, "HOSTS", {"127.0.0.1:8765"})
    with TestClient(
        app.app, base_url=BASE, client=("127.0.0.1", 9000), headers=HEADERS
    ) as c:
        yield c


def test_full_12_stage_reconciliation_with_duplicates_retries_rejections_and_failed_deploy(
    client,
):
    dest_ok = "Natural Healing/resveratrol.md"
    dest_fail = "Natural Healing/curcumin.md"
    t0 = 1_700_000_000.0

    # Two source papers contributing to ONE destination page (resveratrol.md), all simulated=True
    for idx, doi in enumerate(["10.1000/p1", "10.1000/p2"]):
        metrics.record_event(
            event_key=f"in:{doi}",
            stage="incoming_article",
            doi=doi,
            destination=dest_ok,
            simulated=True,
            created=t0 + idx * 10,
        )
        metrics.record_event(
            event_key=f"ret:{doi}",
            stage="successful_retrieval",
            doi=doi,
            destination=dest_ok,
            simulated=True,
            created=t0 + 20,
        )
        metrics.record_event(
            event_key=f"arch:{doi}",
            stage="verified_source_archive",
            doi=doi,
            destination=dest_ok,
            simulated=True,
            created=t0 + 30,
        )
        metrics.record_event(
            event_key=f"ext:{doi}",
            stage="extracted_candidate_statements",
            doi=doi,
            destination=dest_ok,
            simulated=True,
            created=t0 + 40,
        )
        metrics.record_event(
            event_key=f"keep:{doi}",
            stage="editorially_accepted_statements",
            doi=doi,
            destination=dest_ok,
            simulated=True,
            created=t0 + 50,
        )

    # Duplicate event replay must NOT inflate stage counts!
    dup = metrics.record_event(
        event_key="in:10.1000/p1",
        stage="incoming_article",
        doi="10.1000/p1",
        destination=dest_ok,
        simulated=True,
        created=t0 + 1,
    )
    assert dup["duplicate_suppressed"] is True

    # Composition -> Approval -> Proposal (fail -> retry -> ok) -> PR -> Merge -> Deploy -> Reader visible
    metrics.record_event(
        event_key=f"comp:{dest_ok}",
        stage="composed_article_contribution",
        destination=dest_ok,
        simulated=True,
        created=t0 + 100,
    )
    metrics.record_event(
        event_key=f"app:{dest_ok}",
        stage="approved_markdown",
        destination=dest_ok,
        simulated=True,
        status="approved",
        created=t0 + 120,
    )
    # Initial failure, then retry, then success
    metrics.record_event(
        event_key=f"prop-fail:{dest_ok}",
        stage="publication_proposal",
        destination=dest_ok,
        simulated=True,
        status="failed",
        created=t0 + 130,
    )
    metrics.record_event(
        event_key=f"prop-retry:{dest_ok}",
        stage="publication_proposal",
        destination=dest_ok,
        simulated=True,
        status="retried",
        created=t0 + 135,
    )
    metrics.record_event(
        event_key=f"prop-ok:{dest_ok}",
        stage="publication_proposal",
        destination=dest_ok,
        simulated=True,
        status="proposed_simulated",
        created=t0 + 140,
    )
    metrics.record_event(
        event_key=f"pr:{dest_ok}",
        stage="pull_request",
        destination=dest_ok,
        simulated=True,
        created=t0 + 150,
    )
    metrics.record_event(
        event_key=f"merge:{dest_ok}",
        stage="merge",
        destination=dest_ok,
        simulated=True,
        created=t0 + 200,
    )
    metrics.record_event(
        event_key=f"deploy:{dest_ok}",
        stage="verified_deployment",
        destination=dest_ok,
        simulated=True,
        created=t0 + 300,
    )
    metrics.record_event(
        event_key=f"live:{dest_ok}",
        stage="reader_visible_article",
        destination=dest_ok,
        simulated=True,
        created=t0 + 360,
    )

    # Rejection & failed deployment scenario on dest_fail:
    # A failed deployment MUST NOT allow reader_visible_article to succeed!
    metrics.record_event(
        event_key=f"rej:{dest_fail}",
        stage="approved_markdown",
        destination=dest_fail,
        simulated=True,
        status="rejected",
        created=t0 + 100,
    )
    metrics.record_event(
        event_key=f"dep-fail:{dest_fail}",
        stage="verified_deployment",
        destination=dest_fail,
        simulated=True,
        status="failed",
        created=t0 + 200,
    )
    metrics.record_event(
        event_key=f"live-bad:{dest_fail}",
        stage="reader_visible_article",
        destination=dest_fail,
        simulated=True,
        status="ok",
        created=t0 + 250,
    )

    report = client.get("/api/metrics/workflow").json()

    # Genuine publication counts MUST remain 0 — simulated events NEVER inflate genuine metrics!
    assert report["throughput"]["published_articles_count"] == 0
    assert report["throughput"]["published_articles_per_hour"] is None
    assert report["genuine"]["verified_reader_visible_pages"] == 0

    # Missing timings stay null/unknown (never fabricated!)
    assert report["effort"]["source_verification_seconds"] is None
    assert report["operations"]["model_inference_cost"] == "unknown"

    # Simulated reconciliation tracks all 12 stages, many-to-one mapping, failure recovery & failed deploy rejection
    sim = report["simulated"]
    assert sim["stages"]["incoming_article"]["unique_completed"] == 2
    assert sim["stages"]["verified_source_archive"]["unique_completed"] == 2
    assert sim["stages"]["approved_markdown"]["unique_completed"] == 1
    assert sim["stages"]["approved_markdown"]["rejections"] == 1
    assert sim["stages"]["publication_proposal"]["failures"] == 1
    assert sim["stages"]["publication_proposal"]["retries"] == 1
    assert sim["stages"]["publication_proposal"]["unique_completed"] == 1
    assert sim["stages"]["verified_deployment"]["unique_completed"] == 1
    assert sim["stages"]["verified_deployment"]["failures"] == 1
    # Only dest_ok is reader-visible; dest_fail was blocked by failed deployment!
    assert sim["verified_reader_visible_pages"] == 1
    assert sim["many_papers_to_one_page"][dest_ok]["contributing_papers"] == 2
    # 1 of 2 failed entities (publication_proposal on dest_ok) recovered; verified_deployment on dest_fail did not
    assert sim["recovered_failures"] == 1
    assert sim["recovery_rate"] == 0.5
    # Discovery-to-publication lead time measured accurately (350s / 360s -> median 355.0s)
    assert sim["median_discovery_to_publication_seconds"] is not None
    assert 350.0 <= sim["median_discovery_to_publication_seconds"] <= 360.0

    # API POST event works & is idempotent
    r1 = client.post(
        "/api/metrics/event",
        json={
            "event_key": "api-test-1",
            "stage": "incoming_article",
            "doi": "10.1000/api",
            "simulated": True,
            "status": "ok",
        },
    )
    assert r1.status_code == 200
    assert r1.json()["duplicate_suppressed"] is False
    r2 = client.post(
        "/api/metrics/event",
        json={
            "event_key": "api-test-1",
            "stage": "incoming_article",
            "doi": "10.1000/api",
            "simulated": True,
            "status": "ok",
        },
    )
    assert r2.status_code == 200
    assert r2.json()["duplicate_suppressed"] is True
