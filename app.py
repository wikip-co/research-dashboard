import ipaddress
import json
import os
import re
import shutil
import sqlite3
import threading
import time
from collections import Counter
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

import extracts
import jobs
import samples
import store as s
import study
import trials

STATIC = Path(__file__).parent / "static"
LAN = ipaddress.ip_interface(os.getenv("DASH_LAN") or "127.0.0.1/32")
PORT = int(os.getenv("DASH_PORT", "8765"))
HOSTS = {
    f"{host}:{PORT}"
    for host in (
        "127.0.0.1",
        "localhost",
        str(LAN.ip),
        *os.environ.get("DASH_NAMES", "").split(),
    )
}


# @lat: [[lat.md/operation#Start a private review desk]]
@asynccontextmanager
async def lifespan(app):
    s.init()
    study.setup()
    end = threading.Event()
    worker = threading.Thread(target=jobs.worker, args=(end,), daemon=True)
    worker.start()
    yield
    end.set()
    worker.join(3)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def local(request: Request, call_next):
    peer = ipaddress.ip_address(request.client.host)
    h = request.headers
    host = h.get("host", "")
    if not (peer.is_loopback or peer in LAN.network) or host not in HOSTS:
        return JSONResponse({"detail": "Outside dashboard network"}, 403)
    if request.method not in ("GET", "HEAD"):
        ctype = h.get("content-type", "").split(";", 1)[0].strip().lower()
        if (
            h.get("origin") != "http://" + host
            or h.get("x-research") != "desk"
            or ctype != "application/json"
        ):
            return JSONResponse({"detail": "Open this dashboard directly"}, 403)
        if (
            not h.get("content-length", "").isdigit()
            or int(h["content-length"]) > 65536
        ):
            return JSONResponse({}, 413)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'; style-src 'self' 'unsafe-inline'",
        }
    )
    return response


@app.exception_handler(ValueError)
def value_error(_, exc):
    return JSONResponse({"detail": str(exc)[:170]}, 409)


@app.exception_handler(LookupError)
def missing(_, exc):
    return JSONResponse({"detail": "Item unavailable"}, 404)


@app.exception_handler(sqlite3.Error)
def database_error(_, exc):
    return JSONResponse({"detail": "Database unavailable"}, 503)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


def host_stats():
    mem = {
        row.split(":")[0]: int(row.split()[1]) * 1024
        for row in Path("/proc/meminfo").read_text().splitlines()
    }
    used = total = 0
    for f in Path("/sys/class/drm").glob("card*/device/mem_info_vram_total"):
        if int(f.read_text()) > total:
            total = int(f.read_text())
            used = int(f.with_name("mem_info_vram_used").read_text())
    disk = shutil.disk_usage(s.STATE)
    return {
        "ram": mem["MemTotal"],
        "used": mem["MemTotal"] - mem["MemAvailable"],
        "gpu": total,
        "vram": used,
        "storage": disk.total,
        "free": disk.free,
        "load": os.getloadavg(),
        "threads": os.cpu_count(),
    }


@app.get("/api/status")
def status():
    manifest, rows = s.trial()
    alerts = s.read(s.STATE / "blind.json", [])
    for row in rows:
        i = row["case"]
        if i < len(alerts):
            row["title"] = alerts[i]["title"]
        row["retry"] = jobs.can_retry(row)
    current = []
    for i in range(len(rows), min(len(alerts), len(rows) + 2)):
        folder = s.STATE / "trial" / f"case{i:03d}"
        if folder.exists():
            steps = [
                ("trial/plan.json", "Checking draft"),
                ("trial/selection.json", "Writing"),
                ("trial/packet.json", "Selecting evidence"),
                ("trial/verify.json", "Classifying"),
                ("input.json", "Awaiting draft"),
                ("scrape.json", "Verifying source"),
            ]
            current.append(
                {
                    "number": i + 1,
                    "title": alerts[i]["title"],
                    "stage": next(
                        (name for f, name in steps if (folder / f).exists()),
                        "Retrieving",
                    ),
                }
            )
    with s.db() as c:
        tasks = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM jobs ORDER BY state IN ('queued','running','stopping') DESC,id DESC LIMIT 100"
            )
        ]
        for j in tasks:
            j["options"] = json.loads(j["options"])
            j["options"].pop("url", None)
            j["options"].pop("article_key", None)
            if j["state"] == "running":
                root = s.STATE / "jobs" / str(j["id"])
                progress = root / "batch/results.jsonl"
                if progress.is_file():
                    j["progress"] = (
                        f"{len(progress.read_text().splitlines())} articles finished"
                    )
                else:
                    runs = [
                        ("draft/plan.json", "Checking draft"),
                        ("draft/packet.json", "Drafting"),
                        ("draft/scrape.json", "Verifying source"),
                        ("draft", "Retrieving"),
                        ("attempts", "Selecting alternate evidence"),
                        ("sync.json", "Syncing alerts"),
                    ]
                    j["progress"] = next(
                        (name for file, name in runs if (root / file).exists()),
                        "Preparing",
                    )
        paused = bool(
            c.execute("SELECT 1 FROM flags WHERE name='paused' AND value=1").fetchone()
        )
    return {
        "services": jobs.services(),
        "host": host_stats(),
        "now": time.time(),
        "queue": tasks,
        "paused": paused,
        "cards": s.reviews(),
        "samples": display(samples.listing()),
        "statement_effort": extracts.effort(),
        "trial": {
            "current": current,
            "total": manifest.get("count", 0),
            "digest": manifest.get("sha256"),
            "results": rows,
            "counts": Counter(r["outcome"] for r in rows),
            "coverage": Counter(r.get("coverage") for r in rows if r.get("coverage")),
        },
    }


@app.get("/api/counts")
def counts():
    return s.counts()


@app.get("/api/alerts")
def search(
    q: str = Query("", max_length=160),
    status: Literal["", "review", "selected", "rejected"] = "",
    pending: bool = False,
    offset: int = Query(0, ge=0, le=10000000),
):
    return display(s.alerts(q, status, pending, offset))


SIGNED = re.compile(
    r"(?<![^\s()<>])[^\s()<>]*(?:[?&](?:expires|signature|key-pair-id|token|access_token|api_key|"
    r"x-amz-[a-z-]+|x-goog-[a-z-]+|sig|policy)=|drive\.proton\.me/urls/)[^\s()<>]*",
    re.IGNORECASE,
)


def display(value):
    """Hide signed download links, including URLs clipped by passage extraction."""
    if isinstance(value, str):
        return SIGNED.sub("[private link omitted]", value)
    if isinstance(value, list):
        return [display(x) for x in value]
    if isinstance(value, dict):
        return {k: display(v) for k, v in value.items()}
    return value


@app.get("/api/cards/{cid}")
def card(cid: int):
    f, data = s.card(cid)
    packet = s.read(f / "packet.json")
    with s.db() as c:
        last = c.execute(
            "SELECT * FROM decisions WHERE card=? ORDER BY id DESC LIMIT 1", (cid,)
        ).fetchone()
    # Send only the editorial fields. Never include archive paths, receipts or credentials.
    return display(
        dict(
            data,
            version=last["id"] if last else None,
            prior=json.loads(last["data"]) if last else None,
            guidance=s.guidance(data["digest"]),
            study_type=s.read(f / "plan.json", {}).get("study_type"),
            article=packet.get("body_markdown", "")[:250000],
            journal=packet.get("journal"),
            date=packet.get("pub_date"),
        )
    )


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Change(Inputs):
    text: str = Field(min_length=1, max_length=5000)
    subsection: str = Field(min_length=1, max_length=500)


class Review(Inputs):
    digest: str
    version: int | None
    decision: Literal["accept", "defer", "reject"]
    seconds: float = Field(gt=0, le=86400)
    note: str = Field(max_length=5000)
    factual: bool
    ratings: dict[str, str] = {}
    claims: list[Change] = Field(max_length=20)


@app.post("/api/cards/{cid}")
def save(cid: int, body: Review):
    version = s.save_review(cid, body.version, body.model_dump(exclude={"version"}))
    return {"version": version}


@app.get("/api/export")
def export():
    with s.db() as c:
        rows = c.execute(
            "SELECT data FROM decisions WHERE id IN (SELECT max(id) FROM decisions GROUP BY card) ORDER BY card"
        )
        return JSONResponse(
            {"version": 1, "decisions": [json.loads(r["data"]) for r in rows]},
            headers={
                "Content-Disposition": 'attachment; filename="editorial-decisions.json"'
            },
        )


class Run(Inputs):
    op: Literal["url", "batch", "sync", "check", "retry"]
    url: str = Field("", max_length=2048)
    article_key: str = Field("", max_length=240)
    clef: Literal["required", "auto", "off"] = "required"
    budget: int = Field(18000, ge=4000, le=75000)
    background: bool = False
    warm: bool = True
    days: int = Field(7, ge=1, le=30)
    count: int = Field(3, ge=1, le=25)
    triage: bool = False
    sections: bool = False
    ranking: Literal[
        "current", "position", "clef", "hybrid", "coverage", "balanced"
    ] = "current"
    limit: int | None = Field(None, ge=1, le=25)
    cleanup: bool = False
    recover_abstracts: bool = False
    second_look: bool = False
    extra: int = Field(1, ge=0, le=3)
    version: int = Field(0, ge=0)
    case: int = Field(0, ge=0, le=199)


@app.post("/api/jobs")
def submit(body: Run):
    opts = body.model_dump()
    if body.sections:
        if body.op != "batch":
            raise ValueError("Choose a batch for section extraction")
        opts["clef"] = (
            "required"
            if body.triage or body.ranking in {"clef", "hybrid", "balanced"}
            else "off"
        )
    elif (
        body.ranking != "current"
        or body.cleanup
        or body.second_look
        or body.recover_abstracts
        or body.limit is not None
    ):
        raise ValueError("Reading options require a private statement batch")
    if body.op == "url":
        if body.article_key:
            with s.db(True) as c:
                item = c.execute(
                    "SELECT title,url,doi FROM articles WHERE article_key=?",
                    (body.article_key,),
                ).fetchone()
            if not item:
                raise LookupError
            opts.update(dict(item))
        label = opts.get("title") or opts["url"].split("?")[0]
        jobs.url_ok(opts["url"])
    elif body.op == "batch":
        if body.triage and opts["clef"] != "required":
            raise ValueError("Title priority requires Clef")
        label = (
            f"Statement samples · up to {body.count}"
            if body.sections
            else f"{body.count} selected alerts"
        )
    elif body.op == "check":
        with s.db() as c:
            item = c.execute(
                "SELECT target,data FROM decisions d JOIN cards c ON c.id=d.card WHERE d.id=? AND d.id=(SELECT max(id) FROM decisions WHERE card=d.card)",
                (body.version,),
            ).fetchone()
        if not item or json.loads(item["data"])["decision"] != "accept":
            raise ValueError("Accept the revision first")
        opts["clef"] = "required"
        label = "Recheck · " + item["target"]
    elif body.op == "retry":
        if not any(r["case"] == body.case and jobs.can_retry(r) for r in s.trial()[1]):
            raise ValueError("Choose a held article with a verified capture")
        label = "Recovery · case " + str(body.case + 1)
        opts["clef"] = "required"
    else:
        label = f"Sync Scholar · {body.days} days"
    return {"id": jobs.submit(opts, label)}


@app.post("/api/queue/{action}")
def pause(action: Literal["pause", "resume"]):
    with s.db() as c:
        c.execute(
            "INSERT OR REPLACE INTO flags VALUES('paused',?)", (int(action == "pause"),)
        )
    return {"ok": True}


@app.post("/api/jobs/{jid}/cancel")
def cancel(jid: int):
    with s.db() as c:
        cur = c.execute(
            """UPDATE jobs SET state=CASE state WHEN 'queued' THEN 'cancelled' ELSE 'stopping' END WHERE id=? AND state IN ('queued','running')""",
            (jid,),
        )
        if not cur.rowcount:
            raise ValueError("Job already closed")
    return {"ok": True}


@app.post("/api/service/{key}/{action}")
def service(key: str, action: str):
    with ExitStack() as stack:
        try:
            jobs.lock(stack)
        except BlockingIOError:
            raise HTTPException(409, "Model controls locked while a batch is active")
        jobs.model(action, key)
    return {"ok": True}


@app.get("/api/trace/{kind}/{num}")
def trace(kind: Literal["trial", "job"], num: int):
    if num < 0:
        raise LookupError
    if kind == "trial":
        folder = s.STATE / "trial" / f"case{num:03d}"
        items = [folder / "capture-trace.json", folder / "trial/trace.json"]
        title = s.read(s.STATE / "blind.json", [])[num]["title"]
    else:
        folder = s.STATE / "jobs" / str(num)
        items = sorted(folder.glob("**/*trace.json"))[:60]
        title = "Job " + str(num)
    fields = {
        "step",
        "mode",
        "reason",
        "exception",
        "seconds",
        "ms",
        "p",
        "exit",
        "unavailable",
        "clef",
        "draft_mode",
    }
    diagnostics = []
    for f in items:
        if not f.is_file():
            continue
        for name in ("draft", "corrected"):
            result = s.read(f.with_name(name + ".json"), {})
            validation = (
                result.get("result", {}).get("publish", {}).get("validation", {})
            )
            for message in validation.get("errors", [])[:8]:
                diagnostics.append(name + " · " + str(message)[:230])
        for name in ("audit", "retry-audit"):
            audit = s.read(f.with_name(name + ".json"), {})
            if audit.get("balanced") is False:
                diagnostics.append(name + " · missing balance")
            if audit.get("relevant") is False:
                diagnostics.append(name + " · relevance questioned")
            for check in audit.get("checks", [])[:5]:
                if check.get("issue"):
                    diagnostics.append(name + " · " + str(check["issue"])[:230])
    return {
        "title": title,
        "diagnostics": display(diagnostics[:45]),
        "steps": [
            dict(
                file=str(f.relative_to(folder)),
                **{k: v for k, v in step.items() if k in fields},
            )
            for f in items
            for step in s.read(f, [])
        ],
    }


class Ratings(Inputs):
    digest: str = Field(min_length=64, max_length=64)
    answers: list[Literal["useful", "irrelevant", "misleading", "uncertain"]] = Field(
        min_length=1, max_length=3
    )


@app.get("/api/ratings")
def comparisons():
    return display(study.next_task())


@app.post("/api/ratings")
def rating(body: Ratings):
    study.rate(body.digest, body.answers)
    return display(study.next_task())


@app.get("/api/ratings/summary")
def rating_summary():
    return study.summary()


class Statement(Inputs):
    seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)
    version: int = Field(ge=0)
    digest: str | None = Field(default=None, max_length=128)
    text: str = Field(min_length=1, max_length=1200)
    subject: str = Field(min_length=1, max_length=120)
    topic: str = Field(min_length=1, max_length=120)
    topic_parents: list[str] | None = Field(None, max_length=3)
    destination: str | None = Field(None, max_length=512)
    choice: Literal["keep", "skip", "pending"]
    kind: Literal[
        "Finding",
        "Authors' interpretation",
        "Cited background",
        "Background",
        "Limitation",
    ]


@app.get("/api/statements/{cid}")
def statements(cid: int):
    return display(extracts.load(cid))


@app.post("/api/statements/{cid}/generate")
def generate(cid: int):
    folder, info = s.card(cid)
    with s.db() as c:
        if c.execute("SELECT 1 FROM extracts WHERE card=?", (cid,)).fetchone():
            raise ValueError("Already extracted")
    if not all(
        (folder / name).is_file()
        for name in ("article.txt", "verify.json", "packet.json")
    ):
        raise ValueError("This draft lacks a saved verified article")
    return {
        "id": jobs.submit(
            {
                "op": "statements",
                "card": cid,
                "warm": True,
                "clef": "off",
                "budget": 18000,
            },
            "Statements · " + info["target"],
        )
    }


@app.get("/api/statements/{cid}/export")
def export_statements(cid: int):
    return JSONResponse(
        display(extracts.export(cid)),
        headers={
            "Content-Disposition": f'attachment; filename="statements-{cid}.json"'
        },
    )


@app.post("/api/statements/{cid}/{ordinal}")
def revise_statement(cid: int, ordinal: int, body: Statement):
    return extracts.save(
        cid,
        ordinal,
        body.version,
        body.model_dump(exclude={"version", "digest"}),
        expected_digest=body.digest,
    )


@app.get("/api/statements/{cid}/outline")
def statement_outline(cid: int):
    from fastapi.responses import PlainTextResponse

    return PlainTextResponse(
        extracts.markdown(display(extracts.export(cid))),
        headers={"Content-Disposition": f'attachment; filename="outline-{cid}.md"'},
    )


class TrialAnswer(Inputs):
    choice: Literal["keep", "edit", "skip", "uncertain"]
    text: str = Field(default="", max_length=2400)
    flags: list[Literal["scope", "factual", "duplicate", "conflict", "omission"]] = (
        Field(max_length=5)
    )


class Timing(Inputs):
    reading: float = Field(ge=0, le=86400, allow_inf_nan=False)
    source: float = Field(ge=0, le=86400, allow_inf_nan=False)
    editing: float = Field(ge=0, le=86400, allow_inf_nan=False)
    wall: float = Field(ge=0, allow_inf_nan=False)
    pauses: int = Field(ge=0)
    idle_pauses: int = Field(ge=0)
    interrupted: bool


class TrialReview(Inputs):
    timing: Timing | None = None
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    answers: list[TrialAnswer] = Field(min_length=1, max_length=25)
    seconds: float = Field(gt=0, le=86400, allow_inf_nan=False)


@app.get("/comparisons")
def trial_page():
    return FileResponse(STATIC / "comparisons.html")


@app.get("/api/comparisons")
def next_comparison(round: Literal["pilot", "replication", "exp0033"] = "pilot"):
    return display(trials.next_item(round))


@app.post("/api/comparisons")
def save_comparison(
    body: TrialReview, round: Literal["pilot", "replication", "exp0033"] = "pilot"
):
    trials.save(
        body.digest,
        [item.model_dump() for item in body.answers],
        body.seconds,
        body.timing.model_dump() if body.timing else None,
        round,
    )
    return next_comparison(round)


@app.get("/api/composition")
def article_preview():
    from controller import Hold

    import composition

    try:
        return display(composition.preview())
    except (Hold, KeyError, OSError, ValueError, IndexError, TypeError) as error:
        raise ValueError(
            "Preview unavailable. Verify the saved source packets and latest edits."
        ) from error


class CompositionSave(Inputs):
    destination: str = Field(min_length=1, max_length=512)
    version: int = Field(ge=1)
    items: list[dict] = Field(min_length=1, max_length=100)
    action: Literal["edit", "reorder", "move", "merge", "unmerge"] = "edit"
    seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)


class CompositionMerge(Inputs):
    destination: str = Field(min_length=1, max_length=512)
    version: int = Field(ge=1)
    item_ids: list[str] = Field(min_length=2, max_length=12)
    merged_text: str = Field(min_length=5, max_length=2000)
    heading_path: list[str] | None = Field(default=None, min_length=1, max_length=4)
    confirm_material_differences: bool = False
    seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)


class CompositionUnmerge(Inputs):
    destination: str = Field(min_length=1, max_length=512)
    version: int = Field(ge=1)
    item_id: str = Field(min_length=1, max_length=200)
    seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)


class CompositionUndo(Inputs):
    destination: str = Field(min_length=1, max_length=512)
    version: int = Field(ge=1)


class CompositionApprove(Inputs):
    destination: str = Field(min_length=1, max_length=512)
    version: int = Field(ge=1)
    expected_diff_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)
    note: str = Field(default="", max_length=2000)


class CompositionPropose(Inputs):
    destination: str = Field(min_length=1, max_length=512)
    approval_id: int = Field(ge=1)
    expected_diff_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    transport: Literal["mock"] = "mock"


@app.get("/api/composition/draft")
def get_composition_draft(
    destination: str = Query(..., min_length=1, max_length=512),
    refresh: bool = False,
):
    import composition

    return display(composition.load_draft(destination, refresh=refresh))


@app.post("/api/composition/draft")
def save_composition_draft(body: CompositionSave):
    import composition

    return display(
        composition.save_draft(
            body.destination,
            body.version,
            body.items,
            action=body.action,
            seconds=body.seconds,
        )
    )


@app.post("/api/composition/draft/merge")
def merge_composition_draft(body: CompositionMerge):
    import composition

    return display(
        composition.merge_draft_items(
            body.destination,
            body.version,
            body.item_ids,
            body.merged_text,
            body.heading_path,
            confirm_material_differences=body.confirm_material_differences,
            seconds=body.seconds,
        )
    )


@app.post("/api/composition/draft/unmerge")
def unmerge_composition_draft(body: CompositionUnmerge):
    import composition

    return display(
        composition.unmerge_draft_item(
            body.destination, body.version, body.item_id, seconds=body.seconds
        )
    )


@app.post("/api/composition/draft/undo")
def undo_composition_draft(body: CompositionUndo):
    import composition

    return display(composition.undo_draft(body.destination, body.version))


@app.post("/api/composition/approve")
def approve_composition(body: CompositionApprove):
    import composition

    return display(
        composition.approve_draft(
            body.destination,
            body.version,
            body.expected_diff_sha256,
            seconds=body.seconds,
            note=body.note,
        )
    )


@app.post("/api/composition/propose")
def propose_composition(body: CompositionPropose):
    import composition

    return display(
        composition.propose_publication(
            body.destination,
            body.approval_id,
            body.expected_diff_sha256,
            transport=body.transport,
        )
    )


@app.get("/api/comparisons/results")
def comparison_results(
    round: Literal["pilot", "replication", "exp0033"] = "replication",
):
    return trials.summary(round)


class WorkflowEventIn(Inputs):
    event_key: str = Field(min_length=1, max_length=256)
    stage: Literal[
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
    ]
    article_key: str = Field(default="", max_length=240)
    doi: str = Field(default="", max_length=240)
    destination: str = Field(default="", max_length=512)
    simulated: bool = True
    status: Literal[
        "ok", "approved", "proposed_simulated", "rejected", "failed", "retried"
    ] = "ok"
    seconds: float | None = Field(default=None, ge=0, le=2592000, allow_inf_nan=False)
    payload: dict = {}


@app.get("/api/metrics/workflow")
def get_workflow_metrics():
    import metrics

    return metrics.workflow_report()


@app.post("/api/metrics/event")
def post_workflow_event(body: WorkflowEventIn):
    import metrics

    return metrics.record_event(**body.model_dump())
