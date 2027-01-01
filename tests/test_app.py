import json
import sqlite3
import subprocess

import pytest
from fastapi.testclient import TestClient

import app
import jobs
import store as s

BASE = "http://127.0.0.1:8765"
HEADERS = {"Origin": BASE, "X-Research": "desk"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "STATE", tmp_path / "state")
    monkeypatch.setattr(s, "ROOT", tmp_path)
    monkeypatch.setattr(s, "ALERTS", tmp_path / "db")
    monkeypatch.setattr(s, "CONTENT", tmp_path / "pages")
    monkeypatch.setattr(jobs, "worker", lambda event: None)
    monkeypatch.setattr(jobs, "services", list)
    monkeypatch.setattr(app, "HOSTS", {"127.0.0.1:8765"})
    with TestClient(
        app.app, base_url=BASE, client=("127.0.0.1", 9000), headers=HEADERS
    ) as c:
        yield c


def test_host_origin_and_no_arbitrary_command(client):
    assert (
        client.get("/api/status", headers={"host": "outside.invalid"}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/queue/pause", json={}, headers={"origin": "http://example.org"}
        ).status_code
        == 403
    )
    assert (
        client.post("/api/queue/pause", json={}, headers={"x-research": ""}).status_code
        == 403
    )
    assert client.post("/api/jobs", json={"op": "publish"}).status_code == 422
    assert (
        client.post(
            "/api/jobs", json={"op": "batch", "args": ["--publish"]}
        ).status_code
        == 422
    )
    assert (
        client.post("/api/jobs", json={"op": "batch", "count": 99}).status_code == 422
    )
    assert client.get("/api/status").headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "--publish",
        "http://127.0.0.1",
        "https://127.0.0.1",
        "https://a:b@example.com",
        "https://10.0.0.1:443/test",
        "https://example.com:8081/",
        "https://example.com/#token",
    ],
)
def test_reject_unsafe_url(client, url):
    assert client.post("/api/jobs", json={"op": "url", "url": url}).status_code == 409


def test_no_conflicting_models(client, monkeypatch):
    monkeypatch.setattr(
        jobs, "states", lambda: {"research-llm": {"ActiveState": "active"}}
    )
    with pytest.raises(ValueError):
        jobs.model("start", "nemotron-decision")
    with pytest.raises(ValueError):
        jobs.model("start", "unlisted")
    with pytest.raises(ValueError):
        jobs.model("restart", "research-llm")
    monkeypatch.setattr(
        jobs, "states", lambda: {"glimmer-llm": {"ActiveState": "active"}}
    )
    assert "glimmer-llm" in jobs.MODELS and "glimmer-llm" not in jobs.CONTROL
    for key in jobs.CONTROL:
        with pytest.raises(ValueError, match="conflicting"):
            jobs.model("start", key)
    monkeypatch.setattr(jobs, "states", lambda: {jobs.TRIAL: {"ActiveState": "active"}})
    with pytest.raises(ValueError):
        jobs.model("stop", "research-llm")


def test_durable_queue_and_pause(client, monkeypatch):
    body = {"op": "batch", "count": 2}
    assert client.post("/api/jobs", json=body).json() == {"id": 1}
    assert client.post("/api/jobs", json=body).status_code == 409
    client.post("/api/queue/pause", json={})
    jobs.queue_once()
    assert client.get("/api/status").json()["queue"][0]["state"] == "queued"
    client.post("/api/jobs/1/cancel", json={})
    assert client.get("/api/status").json()["queue"][0]["state"] == "cancelled"
    client.post("/api/queue/resume", json={})
    client.post("/api/jobs", json=body)
    monkeypatch.setattr(jobs, "execute", lambda j: "ok")
    jobs.queue_once()
    assert client.get("/api/status").json()["queue"][0]["outcome"] == "ok"
    with s.db() as c:
        c.execute("UPDATE jobs SET state='running' WHERE id=2")
    s.init()
    assert client.get("/api/status").json()["queue"][0]["state"] == "interrupted"


def test_search(client):
    with sqlite3.connect(s.ALERTS) as db:
        db.executescript("""
        CREATE TABLE articles(article_key,title,doi,url,source_host,score,status,received_at,processed_at,snippet,alert_name,pub_year,is_open_access,publication_info);
        INSERT INTO articles VALUES ('k','A title','10.11/test','https://example.org','Example',2,'selected','2026-12-01',NULL,'text','topics',2026,0,'Journal');
        """)
    assert client.get("/api/alerts?q=TITLE&pending=true").json()["count"] == 1
    assert client.get("/api/alerts?q=xxx").json()["count"] == 0
    assert client.get("/api/alerts?status=rejected").json()["count"] == 0
    assert client.get("/api/alerts", params={"q": "' OR 1=1 --"}).json()["count"] == 0


def sample():
    folder = s.STATE / "case"
    folder.mkdir()
    s.CONTENT.mkdir()

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", s.CONTENT, *args], text=True
        ).strip()

    git("init", "-q", "-b", "main")
    (s.CONTENT / "page.md").write_text("## Test\n")
    git("add", "page.md")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-qm",
        "Fixture",
    )
    packet = {
        "doi": "10.11/test",
        "archive_sha256": "abc",
        "title": "Sample",
        "coverage": "abstract",
    }
    plan = {
        "target_path": "page.md",
        "target_entity": "Page",
        "bullets": [{"text": "Original", "heading": "## Test", "subsection": "Test"}],
    }
    files = {
        "packet": packet,
        "plan": plan,
        "review": s.desk.manifest(packet, plan, git("rev-parse", "HEAD"), "diff"),
        "stdout": {"result": {"diff": "diff"}},
        "candidates": [{"path": "page.md"}],
    }
    for name, data in files.items():
        (folder / (name + ".json")).write_text(json.dumps(data))
    s.register(folder, "Test")
    return folder


def test_editorial_integrity_and_feedback(client):
    folder = sample()
    item = client.get("/api/cards/1").json()
    body = {
        "digest": item["digest"],
        "version": None,
        "factual": True,
        "note": "review",
        "seconds": 33,
        "decision": "accept",
        "claims": [{"text": "Original", "subsection": "Test"}],
    }
    assert client.post("/api/cards/1", json=body).status_code == 409
    body["claims"][0]["text"] = "Correction"
    assert client.post("/api/cards/1", json=body).json()["version"] == 1
    assert client.post("/api/cards/1", json=body).status_code == 409
    assert client.get("/api/cards/1").json()["prior"]["note"] == "review"
    assert client.get("/api/export").json()["decisions"][0]["seconds"] == 33
    assert s.reviews()[0]["changed"] == 1
    assert (
        client.post(
            "/api/jobs", json={"op": "check", "version": 1, "clef": "off"}
        ).status_code
        == 200
    )
    assert client.get("/api/status").json()["queue"][0]["options"]["clef"] == "required"
    (folder / "packet.json").write_text("{}")
    assert client.get("/api/cards/1").status_code in {404, 409}


def test_real_draft_arguments(client, monkeypatch):
    monkeypatch.setattr(
        jobs,
        "states",
        lambda: {k: {"ActiveState": "active"} for k in ["research-llm", "clef2-llm"]},
    )
    monkeypatch.setattr(jobs, "health", lambda port: True)
    monkeypatch.setattr(jobs, "url_ok", lambda url: url)
    bin = s.ROOT / "bin"
    bin.mkdir()
    tool = bin / "research-test"
    tool.write_text("""#!/usr/bin/env python3
import json,os,sys
assert sys.argv[1:]==['--background','https://example.org/article']
assert os.environ['RESEARCH_CLEF_MODE']=='required'
assert 'RESEARCH_REPLAY_PLAN' not in os.environ
print(json.dumps(dict(result=dict(action='skip',disposition='scope_review'))))
""")
    tool.chmod(0o700)
    monkeypatch.setattr(s, "PIPE", s.ROOT)
    client.post(
        "/api/jobs",
        json={"op": "url", "url": "https://example.org/article", "background": True},
    )
    jobs.queue_once()
    assert client.get("/api/status").json()["queue"][0]["outcome"] == "scope_review"


def test_masked_judgment_and_aggregation(client):
    sample()
    source = s.card(1)[1]["digest"]
    with s.db() as c:
        c.execute(
            "INSERT INTO tasks VALUES(?,?,?,?,?,?,?)",
            (
                1,
                0,
                source,
                "a" * 64,
                "Which passage?",
                json.dumps(["text one", "text two"]),
                json.dumps([["lexical"], ["semantic", "hybrid"]]),
            ),
        )
    task = client.get("/api/ratings").json()
    assert task["count"] == 1
    assert "methods" not in task["item"]
    payload = {"digest": task["item"]["digest"], "answers": ["misleading", "useful"]}
    assert client.post("/api/ratings", json=payload).json()["done"] == 1
    assert client.post("/api/ratings", json=payload).status_code == 409
    assert client.get("/api/ratings/summary").json() == {
        "Test": {
            "lexical": {"misleading": 1},
            "hybrid": {"useful": 1},
            "semantic": {"useful": 1},
        }
    }
    assert not s.reviews()[0]["decision"]


def test_signed_urls_hidden_but_scientific_text_unchanged():
    label = "Observed decrease (p < 0.05)."
    payload = {
        "body": [
            label
            + " [Figure](https://cdn.example.org/doc?Expires=123&Signature=testkey&Key-Pair-Id=3)",
            "truncated&Signature=testkey",
        ]
    }
    redacted = app.display(payload)
    assert "testkey" not in str(redacted)
    assert label in str(redacted)
    assert "testkey" in str(payload)


def test_final_passage_scan_handles_unrankable_last_card(client, monkeypatch):
    import related

    import study

    (s.STATE / "end").touch()
    final = s.STATE / "last"
    final.mkdir()
    (final / "records.json").write_text("[]")
    attempted = []

    def register_last():
        with s.db() as c:
            c.execute("INSERT INTO cards(path) VALUES(?)", (str(final),))

    monkeypatch.setattr(s, "import_trial", register_last)
    monkeypatch.setattr(related, "TextEncoder", object)
    monkeypatch.setattr(
        study, "packet", lambda cid, path, encoder: attempted.append(path) or []
    )
    monkeypatch.setattr(
        study.time, "sleep", lambda delay: pytest.fail("watcher failed to exit")
    )
    study.prepare(watch=True)
    assert attempted == [final]


def test_statement_selections_are_separate_and_versioned(client, monkeypatch):
    import extracts

    quote = "An earlier study described altered signaling [3]."
    folder = sample()
    path = folder / "packet.json"
    packet = json.loads(path.read_text())
    packet["body_markdown"] = quote
    path.write_text(json.dumps(packet))
    monkeypatch.setattr(
        s,
        "card",
        lambda cid: (folder, {"digest": "bound", "title": "Test", "coverage": "full"}),
    )
    wiki = s.CONTENT / "Natural Healing"
    wiki.mkdir()
    (wiki / "what-are-flavonoids.md").touch()
    row = {
        "kind": "Cited background",
        "subject": "Flavonoids",
        "section": "Introduction",
        "text": "The authors cited a study of signaling.",
        "quote": quote,
        "start": 0,
        "end": len(quote),
        "topic": "Signaling",
        "markers": ["[3]"],
    }
    doc = {"doi": packet["doi"], "sha256": "abc", "digest": "bound", "items": [row]}
    file = folder / "statements.json"
    file.write_text(json.dumps(doc))
    assert extracts.register(1, file) == 1
    uri = "/api/statements/1"
    assert client.get(uri).json()["items"][0]["page"].endswith("what-are-flavonoids.md")
    assert client.get(uri + "/export").json()["groups"] == {}
    changes = {k: row[k] for k in ("text", "topic", "subject", "kind")}
    changes.update(version=0, choice="keep", subject="New compound")
    assert (
        client.post(uri + "/0", json={**changes, "quote": "altered"}).status_code == 422
    )
    assert client.post(uri + "/0", json=changes).status_code == 200
    assert client.post(uri + "/0", json=changes).status_code == 409
    assert client.post(uri + "/-1", json=changes).status_code == 404
    first = client.get(uri).json()
    assert first["progress"]["kept"] == 1
    assert s.reviews()[0]["statement_decided"] == 1
    changes.update(version=first["items"][0]["version"], choice="pending", seconds=6)
    assert client.post(uri + "/0", json=changes).status_code == 200
    assert s.reviews()[0]["statement_decided"] == 0
    changes.update(
        version=client.get(uri).json()["items"][0]["version"],
        choice="keep",
        text="Direct wording.",
        seconds=5,
    )
    assert client.post(uri + "/0", json=changes).status_code == 200
    exported = client.get(uri + "/export").json()
    assert exported["progress"]["edited_keeps"] == 1
    assert exported["timed_seconds"] == 11
    assert extracts.effort()["kept_per_hour"] is None
    assert exported["progress"]["highlights_reviewed"] == 1
    assert "- Direct wording.[^source1]" in client.get(uri + "/outline").text
    group = exported["groups"]["New compound"]
    outline = client.get(uri + "/outline").text
    assert "## New compound" in outline and "### Signaling" in outline
    assert "https://doi.org/10.11/test" in outline and "Cited background" in outline
    assert quote not in outline
    assert group["suggested_alert"] == "New compound"
    assert group["statements"][0]["quote"] == quote
    assert group["statements"][0]["source_lead"] is False
    assert s.reviews()[0]["decision"] is None
    # Older clients omit the path. Explicit [] clears it while preserving the quote.
    changes["version"] = client.get(uri).json()["items"][0]["version"]
    for bad in (["  "], ["signaling"], ["Neurons", "neurons"]):
        assert (
            client.post(uri + "/0", json=changes | {"topic_parents": bad}).status_code
            == 409
        )
    assert (
        client.post(
            uri + "/0", json=changes | {"topic_parents": ["a", "b", "c", "d"]}
        ).status_code
        == 422
    )
    resp = client.post(
        uri + "/0",
        json=changes | {"topic_parents": [" Nerve   damage ", "Oxygen deprivation"]},
    )
    assert resp.status_code == 200
    changes["version"] = resp.json()["version"]
    changes["version"] = client.post(uri + "/0", json=changes).json()["version"]
    exported = client.get(uri + "/export").json()["groups"]["New compound"][
        "statements"
    ][0]
    assert exported["topic_parents"] == ["Nerve damage", "Oxygen deprivation"]
    assert exported["quote"] == quote
    assert (
        "### Nerve damage\n\n#### Oxygen deprivation\n\n##### Signaling"
        in client.get(uri + "/outline").text
    )
    assert (
        client.post(uri + "/0", json=changes | {"topic_parents": []}).status_code == 200
    )
    assert "### Signaling" in client.get(uri + "/outline").text
    target = "Natural Healing/what-are-flavonoids.md"
    changes.update(version=client.get(uri).json()["items"][0]["version"])
    for invalid in ("../private.md", "Natural Healing/missing.md"):
        assert (
            client.post(uri + "/0", json=changes | {"destination": invalid}).status_code
            == 409
        )
    for extra, expected in [
        ({"destination": target}, target),
        ({}, target),
        ({"destination": ""}, None),
    ]:
        resp = client.post(uri + "/0", json=changes | extra)
        assert resp.status_code == 200
        changes["version"] = resp.json()["version"]
        item = client.get(uri).json()["items"][0]
        assert item["page"] == expected and item["subject"] == "New compound"
        assert item["quote"] == quote
    packet["body_markdown"] = "Changed"
    path.write_text(json.dumps(packet))
    assert client.get(uri).status_code == 409


def test_statement_job_needs_saved_source(client):
    folder = sample()
    uri = "/api/statements/1/generate"
    assert client.post(uri, json={}).status_code == 409
    (folder / "article.txt").touch()
    (folder / "verify.json").touch()
    assert client.post(uri, json={}).status_code == 200
    assert client.post(uri, json={}).status_code == 409


def test_aliases_and_edit_cues(client):
    from placement import catalog, placement

    root = s.CONTENT / "Natural Healing"
    p = root / "Lipids"
    p.mkdir(parents=True)
    (p / "what-are-lipids.md").write_text("---\ntitle: What are Lipids?\n---\n")
    (p / "sample.md").write_text(
        "---\ntitle: Example (XYZ)\naliases: [A-B]\nsynonyms: [Other]\ntags: [Effect]\n---\n"
    )
    pages = catalog()
    for subject in ("XYZ", "example", "a b", "Other", "A‑B", "sample"):
        m = placement(pages, subject, "In rats, this may help.", "This may help.")
        assert m["page"].endswith("sample.md") and m["parents"][0].endswith("lipids.md")
        assert m["check_edit"] == ["rat model"]
    assert "effect" not in pages
    (p / "other.md").touch()
    match = placement(catalog(), "other", "No change in mice", "Change")
    assert match["page"] is None and len(match["ambiguous"]) == 2
    assert match["check_edit"] == ["mouse model", "negative result"]


def test_private_sample_has_no_article_actions(client, tmp_path):
    import samples

    quote = "A short sample of a verified article."
    folder = tmp_path / "sections"
    folder.mkdir()
    packet = {
        "title": "Sample",
        "coverage": "abstract",
        "doi": "10.1/abc",
        "archive_sha256": "abc",
        "body_markdown": quote,
    }
    (folder / "packet.json").write_text(json.dumps(packet))
    (folder / "article.txt").write_text(quote)
    (folder / "verify.json").write_text(
        json.dumps({"ok": True, "result": {"coverage": "abstract", "sha256": "abc"}})
    )
    fields = {
        "text": "Example",
        "topic": "Sample",
        "subject": "Fruit",
        "kind": "Cited background",
    }
    doc = {
        "doi": packet["doi"],
        "digest": s.desk.digest(folder),
        "sha256": "abc",
        "items": [
            dict(
                fields,
                quote=quote,
                start=0,
                end=len(quote),
                section="Abstract",
                markers=[],
            )
        ],
    }
    path = folder / "suggestions.json"
    path.write_text(json.dumps(doc))
    cid = samples.register(folder)
    assert cid < 0 and samples.register(folder) == cid
    assert not s.reviews()
    assert client.get(f"/api/cards/{cid}").status_code == 404
    uri = f"/api/statements/{cid}"
    assert client.post(uri + "/generate", json={}).status_code == 404
    assert client.get(uri).json()["sample"]
    assert (
        client.post(uri + "/0", json=dict(fields, choice="keep", version=0)).status_code
        == 200
    )
    assert samples.listing()[0]["reviewed"] == 1
    assert client.get("/api/status").json()["statement_effort"]["unchanged"] == 1
    assert client.get(uri + "/export").json()["private_review_only"]
    check = dict(
        fields,
        choice="keep",
        version=client.get(uri).json()["items"][0]["version"],
        text="Unsupported jargon (UJ)",
    )
    assert client.post(uri + "/0", json=check).json()["check_expansions"] == ["UJ"]
    assert client.get(uri).json()["items"][0]["check_expansions"] == ["UJ"]
    doc["items"][0]["text"] = "new text"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="Changed suggestions"):
        samples.register(folder)
    (folder / "article.txt").write_text("Different")
    assert client.get(uri).status_code == 409


def test_effort_includes_skips_and_repeated_saves(client):
    import extracts

    with s.db() as c:
        c.execute(
            "INSERT INTO extracts VALUES(1,?)",
            (json.dumps({"items": [{"text": "Same"}] * 3}),),
        )
        for i, choice, seconds in [
            (0, "skip", 20),
            (1, "keep", 10),
            (1, "keep", 30),
            (2, "keep", 0),
        ]:
            c.execute(
                "INSERT INTO statement_edits(card,ordinal,data) VALUES(1,?,?)",
                (i, json.dumps({"text": "Same", "choice": choice, "seconds": seconds})),
            )
    assert extracts.effort() == {
        "decisions": 3,
        "kept": 2,
        "unchanged": 2,
        "timed": 2,
        "seconds": 60,
        "kept_per_hour": 60,
    }


def test_section_selection_skips_known_and_unrelated_only_in_sample_mode(client):
    import selection

    pages = s.CONTENT / "Natural Healing"
    pages.mkdir(parents=True)
    (pages / "cocoa.md").touch()
    with sqlite3.connect(s.ALERTS) as c:
        c.execute(
            "CREATE TABLE articles(title,url,doi,status,processed_at,received_at,score,article_key)"
        )
        for i, (title, doi) in enumerate(
            [
                ("Unrelated", "10.1/a"),
                ("Cocoa", "10.1/b"),
                ("Cocoa powder", "10.1/C"),
                ("Cocoa duplicate", "10.1/c"),
            ]
        ):
            c.execute(
                "INSERT INTO articles VALUES(?,'https://example.org',?,'selected',NULL,0,?,?)",
                (title, doi, 5 - i, i),
            )
    with s.db() as c:
        c.execute("INSERT INTO extracts VALUES(9,?)", (json.dumps({"doi": "10.1/B"}),))
    assert len(selection.choose(7)) == 3
    assert [r["doi"] for r in selection.choose(7, sections=True)] == ["10.1/C"]
    assert (
        client.post("/api/jobs", json={"op": "sync", "sections": True}).status_code
        == 409
    )
    assert (
        client.post("/api/jobs", json={"op": "batch", "sections": True}).status_code
        == 200
    )
    job = client.get("/api/status").json()["queue"][0]
    assert job["options"]["clef"] == "off"
    folder = s.STATE / "jobs" / str(job["id"])
    case = folder / "batch" / "case000"
    case.mkdir(parents=True)
    (folder / "input.json").write_text(json.dumps([{"doi": "10.1/c"}]))
    assert len(selection.choose(2, sections=True)) == 1
    (case / "done.json").touch()
    assert selection.choose(2, sections=True) == []


def test_sample_timer_never_wakes_models_or_overfills_queue(client, monkeypatch):
    import daily

    units = {"research-dashboard": {"ActiveState": "active"}}
    monkeypatch.setattr(jobs, "states", lambda: units)
    monkeypatch.setattr(jobs, "health", lambda port: port == 8080)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(s.ROOT))
    assert daily.enqueue() == "Qwen offline"
    units["research-llm"] = {"ActiveState": "active"}
    units["glimmer-llm"] = {"ActiveState": "active"}
    assert daily.enqueue() == "conflicting model"
    del units["glimmer-llm"]
    client.post("/api/queue/pause", json={})
    assert daily.enqueue() == "paused"
    client.post("/api/queue/resume", json={})
    with s.db() as c:
        c.executemany(
            "INSERT INTO extracts VALUES(?,?)",
            [(i, '{"items":[{"highlight":true}]}') for i in (-1, -2, -3)],
        )
    assert daily.enqueue() == "review backlog"
    with s.db() as c:
        c.execute(
            "INSERT INTO statement_edits(card,ordinal,data) VALUES(-1,0,?)",
            ('{"choice":"skip"}',),
        )
    assert daily.enqueue() == "queued"
    with s.db() as c:
        opts = json.loads(c.execute("SELECT options FROM jobs").fetchone()[0])
        assert opts["count"] == 1 and opts["sections"] and not opts["warm"]
        c.execute("UPDATE jobs SET state='finished'")
    assert daily.enqueue() == "already queued or attempted"


def test_section_selection_excludes_citations_and_frozen_inputs(client):
    import selection

    pages = s.CONTENT / "Natural Healing"
    pages.mkdir(parents=True)
    (pages / "cocoa.md").write_text("[Source](https://doi.org/10.1234%2FExample(2))")
    root = s.ROOT / "logs" / "evaluation"
    root.mkdir(parents=True)
    (root / "blind.json").write_text('[{"doi":"10.1234/First"}]')
    (root / "input.json").write_text(
        '{"result":{"articles":[{"doi":"10.1234/second"}]}}'
    )
    assert selection.previous() == {
        "10.1234/first",
        "10.1234/second",
        "10.1234/example(2)",
    }


def test_review_checks_are_private_prompts():
    from placement import review_checks

    checks = review_checks(
        "Inflammation",
        "The intervention is safe and highly effective.",
        "It may help in mice.",
        [],
    )
    assert len(checks) == 4
    assert "mouse model" in checks[0] and "uncertainty" in checks[0]
    assert "surrounding passage" in checks[-1]
    assert (
        review_checks("Fruit", "Fruit may help in mice.", "Fruit may help in mice.", [])
        == []
    )
    assert (
        review_checks(
            "Fruit", "Fruit may help.", "Fruit may help in mice.", ["mouse model"]
        )
        == []
    )


def test_subject_reference_cue_uses_whole_words():
    from placement import review_checks

    assert review_checks(
        "Tea", "Tea was tested.", "These treatments included steam.", []
    )
    assert not review_checks(
        "Tea", "Tea was tested.", "These treatments included tea.", []
    )


def test_acronym_in_bold_opening_definition(client):
    from placement import catalog

    folder = s.CONTENT / "Natural Healing"
    folder.mkdir(parents=True)
    (folder / "tea.md").write_text(
        "---\ntitle: Green tea\n---\n\n**Green tea** (GT) contains other molecules (XYZ)."
    )
    (folder / "leaf.md").write_text(
        "---\ntitle: Tea leaf\n---\n**Green tea** (GT) is discussed."
    )
    pages = catalog()
    assert pages["gt"] == ["Natural Healing/tea.md"]
    assert "xyz" not in pages


def test_review_subject_and_ambiguous_exports_preserve_text_without_stubs(monkeypatch):
    import extracts
    from placement import placement

    pages = {"ambiguous": ["a.md", "b.md"]}
    items = []
    for subject in (
        "Null genotypes",
        "Inflammation",
        "Silica nanoparticles",
        "Ambiguous",
    ):
        loc = placement(pages, subject, "", "")
        assert loc["review_subject"] == (subject != "Ambiguous")
        items.append(
            dict(
                subject=subject,
                choice="keep",
                section="Abstract",
                topic="Effects",
                kind="Finding",
                text="Retained.",
                quote="Retained.",
                start=0,
                end=9,
                markers=[],
                checks=[],
                check_expansions=[],
                abbreviation_context=[],
                source_lead=False,
                **loc,
            )
        )
    monkeypatch.setattr(
        extracts,
        "load",
        lambda _: {
            "ready": True,
            "items": items,
            "title": "Test",
            "doi": "",
            "sha256": "hash",
            "coverage": "abstract",
            "progress": {},
            "timed_seconds": 0,
        },
    )
    doc = extracts.export(1)
    for group in doc["groups"].values():
        assert "proposed_stub" not in group and "suggested_alert" not in group
    outline = extracts.markdown(doc)
    assert "Proposed stub" not in outline
    assert outline.count("Retained.") == 4
    assert "Multiple pages match" in outline
    assert not placement({}, "Grape seed extract", "", "")["review_subject"]


def test_suspect_line_shows_other_codes_with_source_offsets():
    from extracts import abbreviation_context

    body = (
        "ABC is mentioned first. "
        + "Sentence. " * 30
        + "Alpha beta compound (ABC) and delta protein (DP) were assessed."
    )
    text = "Novel proteins (ABCs) and other terms (DP) plus missing terms (XYZ)."
    rows = abbreviation_context(body, text, ["ABCs"])
    assert [r["code"] for r in rows] == ["ABCs", "DP"]
    for row in rows:
        assert row["quote"] == body[row["start"] : row["end"]]
        assert "Alpha beta compound (ABC)" in row["quote"]
    assert abbreviation_context(body, text, []) == []
    assert abbreviation_context("ABC alone.", text, ["ABCs"])[0]["start"] == 0


def test_masked_private_trial(client):
    import trials

    path = s.STATE / "comparisons"
    assert client.get("/comparisons").status_code == 200
    assert client.get("/api/comparisons").json()["count"] == 0
    path.mkdir()
    task = {
        "kind": "wording",
        "arms": ["secret-method"],
        "card": {"items": [{"text": "original"}]},
    }
    (path / "tasks.json").write_text(json.dumps([task]))
    response = client.get("/api/comparisons")
    assert "secret-method" not in response.text
    digest = response.json()["item"]["digest"]
    review = {
        "digest": digest,
        "answers": [{"choice": "keep", "flags": []}],
        "seconds": 3,
    }
    with pytest.raises(ValueError):
        trials.report()
    for invalid in [
        {"digest": "b" * 64},
        {"answers": [{"choice": "edit", "flags": [], "text": "original"}]},
    ]:
        assert client.post("/api/comparisons", json=review | invalid).status_code == 409
    assert (
        client.post("/api/comparisons", json=review | {"seconds": 0}).status_code == 422
    )
    assert client.post("/api/comparisons", json=review).json()["done"] == 1
    assert client.post("/api/comparisons", json=review).status_code == 409
    assert trials.report()["secret-method"]["seconds"] == 3
    with s.db() as db:
        assert db.execute("select count(*) from statement_edits").fetchone()[0] == 0


def test_trial_grouping_and_corrupt_offsets(tmp_path):
    import trials

    outlines = tmp_path / "outlines.json"
    outlines.write_text('{"by_subject":{}}')
    row = {
        "id": "a",
        "case": 1,
        "items": [{"start": 0, "end": 5, "quote": "first"}],
        "body": "first",
        "doi": "paper",
        "coverage": "abstract",
        "sha256": "hash",
    }
    (tmp_path / "key.json").write_text('{"a":"x","b":"y"}')
    (tmp_path / "tasks.json").write_text(json.dumps([row, row | {"id": "b"}]))
    assert trials.schedule(tmp_path, outlines)[0]["arms"] == ["x", "y"]
    (tmp_path / "tasks.json").write_text(json.dumps([row | {"body": "other"}]))
    with pytest.raises(ValueError):
        trials.schedule(tmp_path, outlines)


def test_reading_options_require_section_batch(client):
    assert (
        client.post("/api/jobs", json={"op": "batch", "ranking": "clef"}).status_code
        == 409
    )
    assert (
        client.post(
            "/api/jobs", json={"op": "batch", "sections": True, "limit": 26}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/jobs",
            json={
                "op": "batch",
                "sections": True,
                "ranking": "hybrid",
                "limit": 2,
                "cleanup": True,
                "clef": "off",
            },
        ).status_code
        == 200
    )
    opts = client.get("/api/status").json()["queue"][0]["options"]
    assert (opts["clef"], opts["ranking"], opts["limit"], opts["cleanup"]) == (
        "required",
        "hybrid",
        2,
        True,
    )


def test_second_look_and_balanced_are_section_only(client):
    request = {"op": "batch", "second_look": True}
    assert client.post("/api/jobs", json=request).status_code == 409
    assert (
        client.post(
            "/api/jobs",
            json=request | {"sections": True, "ranking": "balanced", "clef": "off"},
        ).status_code
        == 200
    )
    opts = client.get("/api/status").json()["queue"][0]["options"]
    assert (
        opts["clef"] == "required"
        and opts["second_look"]
        and opts["ranking"] == "balanced"
    )


def test_replication_effort_separate_from_pilot(client):
    import trials

    path = trials.directory("replication")
    path.mkdir()
    task = {
        "kind": "wording",
        "arms": ["a", "b"],
        "card": {"items": [{"text": "Statement"}] * 6},
    }
    (path / "tasks.json").write_text(json.dumps([task]))
    url = "/api/comparisons?round=replication"
    assert client.get("/api/comparisons?round=../").status_code == 422
    item = client.get(url).json()["item"]
    assert "arms" not in item
    timing = {
        "reading": 200,
        "source": 100,
        "editing": 11,
        "wall": 372,
        "pauses": 2,
        "idle_pauses": 1,
        "interrupted": True,
    }
    data = {
        "digest": item["digest"],
        "seconds": 311,
        "answers": [{"choice": "keep", "flags": []}] * 6,
        "timing": timing,
    }
    for invalid in ({"wall": 10}, {"editing": 3}, {"idle_pauses": 3}):
        assert (
            client.post(url, json=data | {"timing": timing | invalid}).status_code
            == 409
        )
    assert client.post(url, json=data).json()["done"] == 1
    assert client.get("/api/comparisons").json()["count"] == 0
    report = trials.effort("replication")
    assert report["all"]["seconds"] == 311
    assert report["all"]["over_five_minutes"] == 1
    assert report["all"]["shared"] == 1
    assert report["all"]["phase_totals"] == timing
    assert report["method_b"]["ratings"] == {"keep": 6}


def test_page_paths_skip_code_and_references(client):
    s.CONTENT.mkdir()
    import extracts

    (s.CONTENT / "a.md").write_text(
        "## Health\n### Memory\n```\n### Fake\n```\n## References\n### Links\n"
    )
    assert extracts.heading_paths("a.md") == [["Health"], ["Health", "Memory"]]


def test_composition_and_placement_are_read_only(client, monkeypatch):
    import statement_index

    import placement

    wiki = s.CONTENT / "Natural Healing"
    wiki.mkdir(parents=True)
    path = wiki / "grape-seed-extract.md"
    path.write_text("## Health\n### Evidence\nExisting observation.\n")
    target = "Natural Healing/grape-seed-extract.md"
    proposed = "Grape seed proanthocyanidins (GSPs)"
    route = placement.resolve(placement.catalog(), proposed, "", "")
    assert route["page"] is None and target in route["related_pages"]
    with pytest.raises(ValueError):
        placement.resolve(placement.catalog(), proposed, "", "", "../file", saving=True)

    def bundle(cid, text):
        item = {
            "start": 0,
            "end": len(text),
            "subject": proposed,
            "topic": "Evidence",
            "topic_parents": ["Health"],
            "kind": "Finding",
            "text": text,
            "quote": text,
            "section": "Abstract",
        }
        history = [(1, 0, item | {"choice": "keep", "destination": target}, 0)]
        return (
            cid,
            {"items": [item], "doi": f"10.1/{cid}", "sha256": "a" * 64},
            f"Study {cid}",
            "abstract",
            history,
        )

    bundles = [
        bundle(1, "Existing observation."),
        bundle(2, "There was no significant difference."),
        bundle(3, "Drop this observation."),
    ]
    bundles[-1][-1].append((2, 0, {"choice": "skip"}, 1))
    monkeypatch.setattr(statement_index, "read_desk", lambda p: bundles)
    data = client.get("/api/composition").json()
    assert data["private_review_only"] and data["kept"] == 2
    group = data["groups"][0]
    assert group["page"] == target and len(group["sources"]) == 2
    section = group["sections"][1]
    assert section["existing"] == "Existing observation."
    assert [r["number"] for r in section["items"]] == [1, 2]
    assert "Null result" in section["items"][1]["cues"]
    assert any("Same wording" in c for c in section["items"][0]["checks"])
    assert all(any("Compare null" in c for c in r["checks"]) for r in section["items"])
    assert "no significant" not in path.read_text()
    assert client.post("/api/composition", json={}).status_code == 405

    def stale(p):
        raise ValueError("bad receipt")

    monkeypatch.setattr(statement_index, "read_desk", stale)
    assert client.get("/api/composition").status_code == 409


def test_completed_summary_hidden_until_last_ballot(client):
    import trials

    path = trials.directory("replication")
    path.mkdir()
    task = {
        "kind": "wording",
        "arms": ["alpha"],
        "card": {"items": [{"text": "Statement"}]},
    }
    (path / "tasks.json").write_text(json.dumps([task]))
    url = "/api/comparisons/results"
    assert client.get(url).status_code == 409
    trials.save(
        trials.digest(task),
        [{"choice": "keep", "flags": [], "text": ""}],
        10,
        round="replication",
    )
    report = client.get(url).json()
    assert report["methods"][0]["unchanged_percent"] == 100
    assert report["longest"] == 10
    assert "Statement" not in json.dumps(report)


def test_scope_and_limitation_warnings():
    from placement import review_checks

    checks = review_checks(
        "Tea",
        "Tea improved symptoms.",
        "No difference was seen. Evidence was limited by sample size.",
        [],
    )
    assert any("null result" in msg for msg in checks)
    assert any("limitation" in msg for msg in checks)
