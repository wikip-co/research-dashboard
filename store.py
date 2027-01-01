"""Private workspace bridge. Only local configuration chooses filesystem paths."""

import json
import os
import sqlite3
import sys
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIPE = ROOT / "research-pipeline"
STATE = Path(os.getenv("DASH_STATE", ROOT / "logs/control"))
ALERTS = Path(os.getenv("SCHOLAR_ALERTS_DB", ROOT / "scholar-alerts/data/alerts.db"))
CONTENT = Path(os.getenv("RESEARCH_WIKI_REPO", ROOT / "content"))
sys.path.insert(0, str(PIPE / "evals"))
import desk


def read(p, default=None):
    try:
        return json.loads(p.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


@contextmanager
def db(alerts=False):
    uri = ALERTS.resolve().as_uri() + "?mode=ro" if alerts else STATE / "desk.db"
    cx = sqlite3.connect(uri, uri=alerts, timeout=6)
    cx.row_factory = sqlite3.Row
    try:
        with cx:
            yield cx
    finally:
        cx.close()


def init():
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with db() as c:
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,label TEXT, options TEXT, state TEXT,created REAL,started REAL,finished REAL,outcome TEXT);
        CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, path TEXT UNIQUE,digest TEXT UNIQUE,title TEXT,target TEXT,coverage TEXT,batch TEXT);
        CREATE TABLE IF NOT EXISTS decisions(id INTEGER PRIMARY KEY, card INTEGER,created REAL,data TEXT,changed INTEGER);
        CREATE INDEX IF NOT EXISTS latest ON decisions(card,id);
        CREATE TABLE IF NOT EXISTS samples(id INTEGER PRIMARY KEY,path TEXT UNIQUE NOT NULL,title TEXT NOT NULL,coverage TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS extracts(card INTEGER PRIMARY KEY,doc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS statement_edits(id INTEGER PRIMARY KEY,card INTEGER,ordinal INTEGER,data TEXT,created REAL);
        CREATE INDEX IF NOT EXISTS statement_history ON statement_edits(card,ordinal,id);
        CREATE TABLE IF NOT EXISTS flags(name TEXT PRIMARY KEY,value INTEGER);
        CREATE TABLE IF NOT EXISTS composition_drafts(
            id INTEGER PRIMARY KEY,
            destination TEXT UNIQUE NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            state TEXT NOT NULL,
            base_revision TEXT NOT NULL DEFAULT '',
            base_page_sha256 TEXT NOT NULL DEFAULT '',
            evidence_sha256 TEXT NOT NULL DEFAULT '',
            updated REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS composition_history(
            id INTEGER PRIMARY KEY,
            draft_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            action TEXT NOT NULL,
            state TEXT NOT NULL,
            active_seconds REAL NOT NULL DEFAULT 0,
            created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS comp_hist_idx ON composition_history(draft_id, version);
        CREATE TABLE IF NOT EXISTS article_approvals(
            id INTEGER PRIMARY KEY,
            draft_id INTEGER NOT NULL,
            draft_version INTEGER NOT NULL,
            destination TEXT NOT NULL,
            base_revision TEXT NOT NULL,
            base_page_sha256 TEXT NOT NULL,
            evidence_sha256 TEXT NOT NULL,
            diff_sha256 TEXT NOT NULL,
            rendered_sha256 TEXT NOT NULL,
            seconds REAL NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'approved',
            created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS approvals_dest_idx ON article_approvals(destination, id);
        CREATE TABLE IF NOT EXISTS publication_receipts(
            id INTEGER PRIMARY KEY,
            approval_id INTEGER NOT NULL,
            destination TEXT NOT NULL,
            transport TEXT NOT NULL,
            simulated INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL,
            diff_sha256 TEXT NOT NULL,
            base_revision TEXT NOT NULL,
            payload TEXT NOT NULL,
            created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS pub_receipts_dest_idx ON publication_receipts(destination, id);
        CREATE TABLE IF NOT EXISTS workflow_events(
            id INTEGER PRIMARY KEY,
            event_key TEXT UNIQUE NOT NULL,
            stage TEXT NOT NULL,
            article_key TEXT NOT NULL DEFAULT '',
            doi TEXT NOT NULL DEFAULT '',
            destination TEXT NOT NULL DEFAULT '',
            simulated INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'ok',
            seconds REAL,
            payload TEXT NOT NULL DEFAULT '{}',
            created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS workflow_stage_idx ON workflow_events(stage, created);
        CREATE TABLE IF NOT EXISTS editorial_mappings(
            subject_key TEXT PRIMARY KEY,
            subject_label TEXT NOT NULL,
            destination TEXT NOT NULL,
            confirmed_count INTEGER NOT NULL DEFAULT 1,
            updated REAL NOT NULL
        );
        UPDATE jobs SET state='interrupted',finished=unixepoch() WHERE state IN ('running','stopping');
        """)
    for path in sorted((ROOT / "logs/evidence3/hybrid-cases").glob("*/review.json")):
        register(path.parent, "Editorial baseline")
    import_trial()


def register(path, batch):
    with db() as c:
        if c.execute("SELECT 1 FROM cards WHERE path=?", (str(path),)).fetchone():
            return
        item = desk.card(path, CONTENT)
        if item["kind"] != "candidate":
            return
        c.execute(
            "INSERT OR IGNORE INTO cards VALUES(NULL,?,?,?,?,?,?)",
            (
                str(path),
                item["digest"],
                item["title"],
                item["target"],
                item["coverage"],
                batch,
            ),
        )


def trial():
    t = STATE / "trial"
    manifest = read(t / "manifest.json", {})
    path = t / "results.jsonl"
    rows = []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return manifest, rows


def import_trial():
    for r in trial()[1]:
        if r["outcome"] == "candidate":
            register(STATE / "trial" / f"case{r['case']:03d}" / "trial", "Validation")


def card(cid):
    with db() as c:
        row = c.execute("SELECT * FROM cards WHERE id=?", (cid,)).fetchone()
    if not row:
        raise LookupError
    f = Path(row["path"])
    data = desk.card(f, CONTENT)
    if data["digest"] != row["digest"]:
        raise ValueError("Source changed. Reload and verify.")
    return f, data


_GUIDANCE_CACHE = {"key": None, "data": {}}
_ALERTS_HAS_PKEY_CACHE = {}


def _alerts_has_paper_key(conn):
    key = str(ALERTS.resolve())
    cached = _ALERTS_HAS_PKEY_CACHE.get(key)
    if cached is not None:
        return cached
    cols = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
    has_pk = "paper_key" in cols
    _ALERTS_HAS_PKEY_CACHE[key] = has_pk
    return has_pk


def guidance(digest):
    path = STATE / "guidance.json"
    try:
        st = path.stat()
        cache_key = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        _GUIDANCE_CACHE["key"] = None
        _GUIDANCE_CACHE["data"] = {}
        return None
    if _GUIDANCE_CACHE["key"] != cache_key:
        _GUIDANCE_CACHE["key"] = cache_key
        _GUIDANCE_CACHE["data"] = read(path, {})
    return _GUIDANCE_CACHE["data"].get(digest)


def reviews():
    with db() as c:
        rows = c.execute("""SELECT c.id,c.digest,title,target,coverage,batch,d.id as version,data,changed,
        (SELECT json_array_length(doc,'$.items') FROM extracts WHERE card=c.id) as statements,
        (SELECT count(*) FROM statement_edits e
         WHERE e.id IN (SELECT max(id) FROM statement_edits WHERE card=c.id GROUP BY ordinal)
         AND json_extract(e.data,'$.choice') IN ('keep','skip')) AS statement_decided,
        (SELECT sum(json_extract(data,'$.seconds')) FROM decisions WHERE card=c.id) as effort
        FROM cards c LEFT JOIN decisions d ON d.id=(SELECT max(id) FROM decisions WHERE card=c.id)
        ORDER BY c.id""").fetchall()
    result = []
    for row in rows:
        r = dict(row)
        data = json.loads(r.pop("data") or "{}")
        result.append(
            dict(
                r,
                guided=bool(guidance(r["digest"])),
                decision=data.get("decision"),
                factual=data.get("factual"),
                ratings=data.get("ratings", {}),
            )
        )
    return result


def save_review(cid, version, row):
    f, info = card(cid)
    for k, v in row["ratings"].items():
        valid = {
            f"{i}-{j}"
            for i, g in enumerate(info["related"].get("groups", []))
            for j, _ in enumerate(g["hits"])
        }
        if k not in valid or v not in ("useful", "irrelevant", "misleading"):
            raise ValueError("Invalid relevance rating")
    _, changed = desk.revision(f, row)
    row["guided"] = bool(guidance(info["digest"]))
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        last = c.execute(
            "SELECT max(id) FROM decisions WHERE card=?", (cid,)
        ).fetchone()[0]
        if last != version:
            raise ValueError("A newer review exists. Reload before editing.")
        return c.execute(
            "INSERT INTO decisions VALUES(NULL,?,?,?,?)",
            (cid, time.time(), json.dumps(row), changed),
        ).lastrowid


def alerts(q="", status="", pending=False, offset=0, limit=25):
    with db(True) as c:
        cond = []
        values = []
        if status:
            cond.append("status=?")
            values.append(status)
        if pending:
            cond.append("processed_at IS NULL")
            if _alerts_has_paper_key(c):
                cond.append(
                    "(paper_key IS NULL OR paper_key='' OR NOT EXISTS ("
                    "SELECT 1 FROM articles s WHERE s.paper_key=articles.paper_key AND s.processed_at IS NOT NULL))"
                )
        if q:
            cond.append(
                "(instr(lower(title),lower(?)) OR instr(lower(doi),lower(?)) OR instr(lower(source_host),lower(?)) OR instr(lower(alert_name),lower(?)))"
            )
            values.extend([q] * 4)
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        n = c.execute("SELECT count(*) FROM articles" + where, values).fetchone()[0]
        rows = c.execute(
            "SELECT article_key,title,doi,url,source_host,score,status,received_at,processed_at,snippet,alert_name,pub_year,is_open_access,publication_info FROM articles"
            + where
            + " ORDER BY received_at DESC,score DESC,article_key LIMIT ? OFFSET ?",
            values + [limit, offset],
        )
        return {"count": n, "items": [dict(x) for x in rows]}


def counts():
    with db(True) as c:
        stats = {
            r[0]: r[1]
            for r in c.execute("SELECT status,count(*) FROM articles GROUP BY status")
        }
        waiting_expr = (
            "sum(status='selected' AND processed_at IS NULL AND (paper_key IS NULL OR paper_key='' OR NOT EXISTS "
            "(SELECT 1 FROM articles s WHERE s.paper_key=articles.paper_key AND s.processed_at IS NOT NULL)))"
            if _alerts_has_paper_key(c)
            else "sum(status='selected' AND processed_at IS NULL)"
        )
        stats.update(
            dict(
                c.execute(f"""SELECT count(*) as total,count(processed_at) as processed,
        {waiting_expr} as waiting,
        (SELECT count(*) FROM papers) as papers,(SELECT max(ingested_at) FROM messages) as synced,
        (SELECT count(*) FROM messages) as messages FROM articles""").fetchone()
            )
        )
        return stats
