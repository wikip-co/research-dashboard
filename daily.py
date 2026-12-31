"""Queue one private section sample when a running desk has capacity."""

import json
import os
import time
from contextlib import ExitStack

import jobs
import store as s


def enqueue():
    with ExitStack() as stack:
        try:
            jobs.lock(stack)
        except BlockingIOError:
            return "busy"
        services = jobs.states()
        if not jobs.busy(services, "research-dashboard"):
            return "desk offline"
        if not jobs.busy(services, "research-llm") or not jobs.health(8080):
            return "Qwen offline"
        if any(
            jobs.busy(services, k)
            for k in jobs.MODELS.keys()
            - {"research-llm", "clef2-llm", "clef2-backbone"}
        ):
            return "conflicting model"
        with s.db() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute(
                "SELECT 1 FROM flags WHERE name='paused' AND value=1"
            ).fetchone():
                return "paused"
            now = time.time()
            if c.execute(
                """SELECT 1 FROM jobs WHERE state IN ('queued','running','stopping')
                    OR (date(created,'unixepoch','localtime')=date(?,'unixepoch','localtime') AND json_extract(options,'$.daily')=1)""",
                (now,),
            ).fetchone():
                return "already queued or attempted"
            # Count cards with at least one undecided highlight. Expanded lists
            # remain available without forcing an editor to clear every line.
            backlog = c.execute("""
                SELECT count(DISTINCT e.card) FROM extracts e,json_each(e.doc,'$.items') item
                WHERE e.card<0 AND json_extract(item.value,'$.highlight')=1
                AND coalesce((SELECT json_extract(data,'$.choice') FROM statement_edits
                    WHERE card=e.card AND ordinal=item.key ORDER BY id DESC LIMIT 1),'pending')='pending'
            """).fetchone()[0]
            if backlog >= 3:
                return "review backlog"
            options = {
                "op": "batch",
                "count": 1,
                "sections": True,
                "daily": True,
                "triage": False,
                "clef": "off",
                "warm": False,
                "budget": 18000,
            }
            c.execute(
                "INSERT INTO jobs(label,options,state,created) VALUES(?,?,'queued',?)",
                ("Daily statement sample", json.dumps(options, sort_keys=True), now),
            )
            return "queued"


if __name__ == "__main__":
    os.umask(0o077)
    print(enqueue())
