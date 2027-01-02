"""End-to-end acceptance & regression tests for Priority 1 article composition and dashboard P1/P2 fixes."""

import hashlib
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app
import jobs
import samples
import store as s
import trials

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
    s._ALERTS_HAS_PKEY_CACHE.clear()
    with TestClient(
        app.app, base_url=BASE, client=("127.0.0.1", 9000), headers=HEADERS
    ) as c:
        yield c


def _init_wiki_repo(content_dir: Path) -> Path:
    domain = content_dir / "Natural Healing"
    domain.mkdir(parents=True, exist_ok=True)
    page = domain / "resveratrol.md"
    page.write_text(
        "---\n"
        "title: Resveratrol\n"
        "tags:\n"
        "  - Polyphenols\n"
        "---\n\n"
        "**Resveratrol** is a natural stilbenoid polyphenol.\n\n"
        "## Healing Properties\n\n"
        "### Existing Finding\n\n"
        "- Prior observation in rodents.[^1]\n\n"
        "[^1]: **Title:** [Existing Rodent Study](https://doi.org/10.1000/abc1)\n",
        encoding="utf-8",
    )
    subprocess.run(
        ["git", "-C", str(content_dir), "init", "-q", "-b", "main"], check=True
    )
    subprocess.run(["git", "-C", str(content_dir), "add", "."], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(content_dir),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "Initial article",
        ],
        check=True,
    )
    return page


def _make_verified_sample(
    root: Path,
    name: str,
    *,
    doi: str,
    title: str,
    body: str,
    items: list[dict],
    coverage: str = "full",
) -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "article.txt").write_text(body, encoding="utf-8")
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    packet = {
        "title": title,
        "doi": doi,
        "url": f"https://example.org/{name}",
        "journal": "Journal of Natural Tests",
        "pub_date": "2026",
        "authors": ["A. Researcher"],
        "body_markdown": body,
        "coverage": coverage,
        "archive_sha256": sha,
    }
    (folder / "packet.json").write_text(json.dumps(packet), encoding="utf-8")
    (folder / "verify.json").write_text(
        json.dumps({"ok": True, "result": {"sha256": sha, "coverage": coverage}}),
        encoding="utf-8",
    )
    digest = s.desk.digest(folder)
    suggestions = {
        "digest": digest,
        "sha256": sha,
        "doi": doi,
        "items": items,
        "inspected": len(items),
        "rejected": 0,
    }
    (folder / "suggestions.json").write_text(json.dumps(suggestions), encoding="utf-8")
    return folder


def test_two_paper_composition_workflow_end_to_end(client, tmp_path):
    page = _init_wiki_repo(s.CONTENT)
    target = "Natural Healing/resveratrol.md"

    # Paper 1 has DOI 10.1000/abc (substring prefix of existing 10.1000/abc1 -> MUST NOT collide!).
    q1 = "Resveratrol reduced inflammatory cytokines in hypoxic PC12 cells."
    b1 = "Introduction. " + q1 + " Conclusion."
    s1 = b1.index(q1)
    f1 = _make_verified_sample(
        tmp_path / "samples",
        "paper1",
        doi="10.1000/abc",
        title="Resveratrol in Hypoxic PC12 Cells",
        body=b1,
        items=[
            {
                "section": "Abstract",
                "subject": "Resveratrol",
                "topic": "Autophagy in hypoxic PC12 cells",
                "kind": "Finding",
                "text": q1,
                "quote": q1,
                "start": s1,
                "end": s1 + len(q1),
                "markers": [],
                "highlight": True,
            }
        ],
    )

    # Paper 2 has DOI 10.1000/abc1 (already cited as [^1] on page -> MUST reuse [^1]!)
    # and two statements: one equivalent to Paper 1, and one distinct rat null finding.
    q2a = "Resveratrol lowered inflammatory cytokines in hypoxic PC12 cells."
    q2b = "Resveratrol had no significant effect on memory scores in adult rats."
    b2 = f"Results. {q2a} {q2b}"
    s2a, s2b = b2.index(q2a), b2.index(q2b)
    f2 = _make_verified_sample(
        tmp_path / "samples",
        "paper2",
        doi="10.1000/abc1/full",
        title="Existing Rodent Study",
        body=b2,
        coverage="abstract",
        items=[
            {
                "section": "Abstract",
                "subject": "Resveratrol",
                "topic": "Autophagy in hypoxic PC12 cells",
                "kind": "Finding",
                "text": q2a,
                "quote": q2a,
                "start": s2a,
                "end": s2a + len(q2a),
                "markers": [],
                "highlight": True,
            },
            {
                "section": "Abstract",
                "subject": "Resveratrol",
                "topic": "Memory in rats",
                "kind": "Finding",
                "text": q2b,
                "quote": q2b,
                "start": s2b,
                "end": s2b + len(q2b),
                "markers": [],
                "highlight": True,
            },
        ],
    )

    cid1 = samples.register(f1)
    cid2 = samples.register(f2)

    # Insert a broken 0-keep sample (regression test for AUD-014: must NOT crash /api/composition!)
    with s.db() as c:
        c.execute(
            "INSERT INTO samples(id,path,title,coverage) VALUES(999,'/nonexistent/broken','Broken','abstract')"
        )
        c.execute(
            "INSERT INTO extracts(card,doc) VALUES(-999,?)",
            (
                json.dumps(
                    {
                        "digest": "bad",
                        "sha256": "0" * 64,
                        "doi": "10.9/bad",
                        "items": [],
                    }
                ),
            ),
        )

    # Keep statements from both papers via API (including charset=utf-8 header -> regression for AUD-021)
    doc1 = client.get(f"/api/statements/{cid1}").json()
    res = client.post(
        f"/api/statements/{cid1}/0",
        content=json.dumps(
            {
                "version": 0,
                "digest": doc1["digest"],
                "text": q1,
                "subject": "Resveratrol",
                "topic": "Autophagy in hypoxic PC12 cells",
                "topic_parents": ["Nerve damage", "Oxygen deprivation"],
                "destination": target,
                "choice": "keep",
                "kind": "Finding",
                "seconds": 12.5,
            }
        ),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert res.status_code == 200, res.text

    # Wrong digest must be rejected with 409 (AUD-022)
    bad_dig = client.post(
        f"/api/statements/{cid2}/0",
        json={
            "version": 0,
            "digest": "wrong-digest",
            "text": q2a,
            "subject": "Resveratrol",
            "topic": "Autophagy in hypoxic PC12 cells",
            "topic_parents": ["Nerve damage", "Oxygen deprivation"],
            "destination": target,
            "choice": "keep",
            "kind": "Finding",
            "seconds": 10.0,
        },
    )
    assert bad_dig.status_code == 409

    doc2 = client.get(f"/api/statements/{cid2}").json()
    for ord_idx, (txt, topic, parents) in enumerate(
        [
            (
                q2a,
                "Autophagy in hypoxic PC12 cells",
                ["Nerve damage", "Oxygen deprivation"],
            ),
            (q2b, "Memory in rats", ["Nerve damage"]),
        ]
    ):
        r = client.post(
            f"/api/statements/{cid2}/{ord_idx}",
            json={
                "version": 0,
                "digest": doc2["digest"],
                "text": txt,
                "subject": "Resveratrol",
                "topic": topic,
                "topic_parents": parents,
                "destination": target,
                "choice": "keep",
                "kind": "Finding",
                "seconds": 8.0,
            },
        )
        assert r.status_code == 200, r.text

    # 1. Preview succeeds despite broken 0-keep extract (AUD-014)
    prev = client.get("/api/composition").json()
    assert prev["kept"] == 3
    assert len(prev["groups"]) == 1

    # 2. Load composition draft for target page
    draft = client.get("/api/composition/draft", params={"destination": target}).json()
    assert draft["version"] == 1
    assert len(draft["items"]) == 3
    assert not draft["staleness"]["stale"]
    assert not draft["validation_errors"]

    # Check footnote consolidation: 10.1000/abc1 reused [^1], 10.1000/abc got [^2] (no collision!)
    by_doi = {c["canonical_doi"]: c for c in draft["citations"]}
    assert by_doi["10.1000/abc1"]["number"] == 1
    assert by_doi["10.1000/abc1"]["reused_existing"] is True
    assert by_doi["10.1000/abc"]["number"] == 2
    assert by_doi["10.1000/abc"]["reused_existing"] is False

    # Hierarchical headings rendered properly (## Nerve damage, ### Oxygen deprivation, #### Autophagy...)
    assert "## Nerve damage" in draft["rendered"]
    assert "### Oxygen deprivation" in draft["rendered"]
    assert "#### Autophagy in hypoxic PC12 cells" in draft["rendered"]

    # Near-duplicate between Paper 1 and Paper 2 PC12 statements detected
    assert any(d["kind"] == "near_duplicate" for d in draft["duplicates"])

    # 3. Ordinary keep CANNOT propose publication (no approval yet)
    blocked = client.post(
        "/api/composition/propose",
        json={
            "destination": target,
            "approval_id": 999,
            "expected_diff_sha256": draft["diff_sha256"],
            "transport": "mock",
        },
    )
    assert blocked.status_code == 409

    # 4. Reorder statements & test optimistic concurrency (stale version -> 409)
    reordered = list(reversed(draft["items"]))
    saved = client.post(
        "/api/composition/draft",
        json={
            "destination": target,
            "version": draft["version"],
            "items": reordered,
            "action": "reorder",
            "seconds": 5.0,
        },
    )
    assert saved.status_code == 200
    d2 = saved.json()
    assert d2["version"] == 2
    assert d2["can_undo"] is True

    stale_save = client.post(
        "/api/composition/draft",
        json={
            "destination": target,
            "version": 1,
            "items": reordered,
            "action": "edit",
            "seconds": 1.0,
        },
    )
    assert stale_save.status_code == 409

    # 5. Material-difference merge guard blocks merging PC12 cell finding with rat null finding
    pc12_ids = [it["id"] for it in d2["items"] if "PC12" in it["text"]]
    rat_id = next(it["id"] for it in d2["items"] if "rats" in it["text"])
    bad_merge = client.post(
        "/api/composition/draft/merge",
        json={
            "destination": target,
            "version": d2["version"],
            "item_ids": [pc12_ids[0], rat_id],
            "merged_text": "Combined incompatible statement.",
            "confirm_material_differences": False,
        },
    )
    assert bad_merge.status_code == 409
    assert "material differences" in bad_merge.json()["detail"].lower()

    # 6. Merge two genuinely equivalent PC12 statements from both papers -> preserves BOTH citations [^1][^2]
    merged_res = client.post(
        "/api/composition/draft/merge",
        json={
            "destination": target,
            "version": d2["version"],
            "item_ids": pc12_ids,
            "merged_text": "Resveratrol reduced inflammatory cytokines in hypoxic PC12 cells.",
            "confirm_material_differences": False,
            "seconds": 14.0,
        },
    )
    assert merged_res.status_code == 200, merged_res.text
    d3 = merged_res.json()
    assert len(d3["items"]) == 2
    merged_entry = next(it for it in d3["items"] if it["merged"])
    assert len(merged_entry["sources"]) == 2
    assert {src["canonical_doi"] for src in merged_entry["sources"]} == {
        "10.1000/abc",
        "10.1000/abc1",
    }
    assert "[^1][^2]" in d3["rendered"]

    # 7. Undo merge -> restores all 3 original statements without losing any source
    undone = client.post(
        "/api/composition/draft/undo",
        json={"destination": target, "version": d3["version"]},
    ).json()
    assert len(undone["items"]) == 3
    assert all(not it["merged"] for it in undone["items"])

    # Re-merge and verify Unmerge also works reversibly
    d4 = client.post(
        "/api/composition/draft/merge",
        json={
            "destination": target,
            "version": undone["version"],
            "item_ids": pc12_ids,
            "merged_text": "Resveratrol reduced inflammatory cytokines in hypoxic PC12 cells.",
            "confirm_material_differences": False,
            "seconds": 6.0,
        },
    ).json()
    merged_id = next(it["id"] for it in d4["items"] if it["merged"])
    unmerged = client.post(
        "/api/composition/draft/unmerge",
        json={"destination": target, "version": d4["version"], "item_id": merged_id},
    ).json()
    assert len(unmerged["items"]) == 3

    # Reopen saved draft -> identical reproducible diff
    reopened = client.get(
        "/api/composition/draft", params={"destination": target}
    ).json()
    assert reopened["diff"] == unmerged["diff"]
    assert reopened["diff_sha256"] == unmerged["diff_sha256"]

    # 8. Approve reviewed diff -> bind to exact diff_sha256, evidence, base revision
    bad_approve = client.post(
        "/api/composition/approve",
        json={
            "destination": target,
            "version": reopened["version"],
            "expected_diff_sha256": "0" * 64,
            "seconds": 5.0,
        },
    )
    assert bad_approve.status_code == 409

    approved = client.post(
        "/api/composition/approve",
        json={
            "destination": target,
            "version": reopened["version"],
            "expected_diff_sha256": reopened["diff_sha256"],
            "seconds": 18.0,
            "note": "Checked citations and wording",
        },
    ).json()
    assert approved["approval"]["valid"] is True
    approval_id = approved["approval"]["id"]

    # 9. Controlled mock publication proposal (reproducible + idempotent + simulated=True, published=False)
    prop1 = client.post(
        "/api/composition/propose",
        json={
            "destination": target,
            "approval_id": approval_id,
            "expected_diff_sha256": approved["diff_sha256"],
            "transport": "mock",
        },
    ).json()
    assert prop1["simulated"] is True
    assert prop1["published"] is False
    assert prop1["apply_check"] == "clean"
    assert prop1["duplicate_suppressed"] is False
    porcelain = subprocess.run(
        ["git", "-C", str(s.CONTENT), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert porcelain.stdout == ""
    assert prop1["diff_sha256"] == approved["diff_sha256"]
    assert len(prop1["proposal"]["contributing_sources"]) == 3

    # Repeated submission is idempotent (does not inflate receipts)
    prop2 = client.post(
        "/api/composition/propose",
        json={
            "destination": target,
            "approval_id": approval_id,
            "expected_diff_sha256": approved["diff_sha256"],
            "transport": "mock",
        },
    ).json()
    assert prop2["duplicate_suppressed"] is True
    assert prop2["receipt_id"] == prop1["receipt_id"]

    # 10. Stale article change blocks submission!
    page.write_text(
        page.read_text(encoding="utf-8") + "\n- Concurrent external edit.\n",
        encoding="utf-8",
    )
    stale_check = client.get(
        "/api/composition/draft", params={"destination": target}
    ).json()
    assert stale_check["staleness"]["stale"] is True
    assert stale_check["approval"]["valid"] is False

    stale_prop = client.post(
        "/api/composition/propose",
        json={
            "destination": target,
            "approval_id": approval_id,
            "expected_diff_sha256": approved["diff_sha256"],
            "transport": "mock",
        },
    )
    assert stale_prop.status_code == 409


def test_sibling_paper_key_exclusion_and_zero_byte_trials_db(client):
    # Regression test for AUD-019 (sibling paper_key exclusion)
    with sqlite3.connect(s.ALERTS) as db:
        db.executescript(
            """
            CREATE TABLE messages(id TEXT PRIMARY KEY, ingested_at TEXT);
            CREATE TABLE papers(paper_key TEXT PRIMARY KEY);
            CREATE TABLE articles(
                article_key TEXT, paper_key TEXT, title TEXT, doi TEXT, url TEXT,
                source_host TEXT, score REAL, status TEXT, received_at TEXT,
                processed_at TEXT, snippet TEXT, alert_name TEXT, pub_year INT,
                is_open_access INT, publication_info TEXT
            );
            INSERT INTO messages VALUES('m1', '2026-12-31T00:00:00Z');
            INSERT INTO papers VALUES('pk-same');
            INSERT INTO articles VALUES
              ('a1','pk-same','Paper One','10.1000/one','https://example.org/1','example.org',5,'selected','2026-12-30','2026-12-31','s','al',2026,1,'J'),
              ('a2','pk-same','Paper One Duplicate','10.1000/one','https://example.org/2','example.org',4,'selected','2026-12-31',NULL,'s','al',2026,1,'J'),
              ('a3','pk-other','Paper Two','10.1000/two','https://example.org/3','example.org',3,'selected','2026-12-31',NULL,'s','al',2026,1,'J');
            """
        )
    pending = client.get("/api/alerts?pending=true").json()
    assert pending["count"] == 1
    assert pending["items"][0]["article_key"] == "a3"
    cnts = client.get("/api/counts").json()
    assert cnts["waiting"] == 1

    # Regression test for AUD-022 (0-byte results.db must not 503)
    d = trials.directory("pilot")
    d.mkdir(parents=True, exist_ok=True)
    (d / "tasks.json").write_text("[]", encoding="utf-8")
    (d / "results.db").write_bytes(b"")
    assert trials.next_item("pilot")["done"] == 0


def test_publisher_doi_rules_ignore_substring_and_preexisting_stubs():
    import composition

    mapping = composition.existing_doi_footnotes(
        "[^1]: **Title:** [Longer](https://doi.org/10.1000/abc1)\n"
    )
    assert mapping == {"10.1000/abc1": 1}
    assert "10.1000/abc" not in mapping
    assert composition._PUBLISHER is not None

    baseline = (
        "---\n"
        "title: Resveratrol\n"
        "tags:\n"
        "  - Polyphenols\n"
        "---\n\n"
        "## Healing Properties\n\n"
        "### Empty legacy heading\n\n"
        "## Next\n\n"
        "Kept prose.\n"
    )
    broken = baseline.replace("Kept prose.", "### ### Inflammation\n\nKept prose.")
    introduced = composition.validate_rendered_markdown(broken, baseline=baseline)
    assert any("malformed_heading" in err for err in introduced)
    assert not any("empty_heading_stub" in err for err in introduced)
    assert composition.validate_rendered_markdown(baseline, baseline=baseline) == []


def test_composition_places_new_headings_before_archive_link_footnotes():
    import composition

    existing = (
        "---\n"
        "title: Resveratrol\n"
        "tags:\n"
        "  - Polyphenols\n"
        "---\n\n"
        "## Healing Properties\n\n"
        "Existing note.[^1]\n\n"
        "[^1]: **Title:** [Earlier study](https://doi.org/10.1000/old)<br>\n"
        "[Archive](resveratrol-1.pdf)\n\n"
        "[^2]: **Title:** [Second study](https://doi.org/10.1000/old2)<br>\n"
        "[Link](https://ipfs.io/ipfs/QmTestHash)\n"
    )
    items = [
        {
            "id": "stmt:1:0",
            "heading_path": ["Cardiovascular health", "Blood pressure"],
            "text": "Resveratrol lowered systolic blood pressure in adults.",
            "kind": "Finding",
            "subject": "Resveratrol",
            "sources": [
                {
                    "card": 1,
                    "ordinal": 0,
                    "version": 1,
                    "doi": "10.1000/new",
                    "title": "New Trial",
                    "sha256": "a" * 64,
                    "coverage": "full",
                    "authors": ["Eleni Andreou", "Andreou, Eleni"],
                }
            ],
        }
    ]
    out = composition.render_composition_markdown(
        existing, "Natural Healing/Chemicals/Polyphenols/resveratrol.md", items
    )
    rendered = out["rendered"]
    assert rendered.index("## Cardiovascular health") < rendered.index("[^1]:")
    assert rendered.index("[^1]:") < rendered.index("[^2]:") < rendered.index("[^3]:")
    assert "Andreou, Eleni" not in rendered
    assert "**Author(s):** Eleni Andreou" in rendered
