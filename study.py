"""Optional local CPU preparation of masked comparisons. Does not change review cards."""

import argparse
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

import store as s


def packet(ident, folder, encoder):
    import related

    original = s.desk.digest(folder)
    cache = s.STATE / "review-index"
    ranks = {
        "lexical": related.related(folder, None),
        "semantic": related.related(folder, encoder, cache=cache),
        "hybrid": related.related(folder, encoder, cache=cache, hybrid=True),
    }
    body = s.read(folder / "packet.json")["body_markdown"]
    for i, g in enumerate(ranks["lexical"]["groups"]):
        options = {}
        for mode, rank in ranks.items():
            group = rank["groups"][i]
            assert g["query"] == group["query"]
            for h in group["hits"][:1]:
                if body[h["start"] : h["end"]] != h["quote"]:
                    raise ValueError("Passage changed")
                options.setdefault(h["quote"], []).append(mode)
        if not options:
            continue
        order = list(options)
        random.SystemRandom().shuffle(order)
        raw = json.dumps([g["query"], order, original, related.REVISION])
        digest = hashlib.sha256(raw.encode()).hexdigest()
        yield (
            ident,
            i,
            original,
            digest,
            g["query"],
            json.dumps(order),
            json.dumps([options[t] for t in order]),
        )


def setup():
    with s.db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(card INTEGER,ordinal INTEGER,source TEXT,digest TEXT PRIMARY KEY,
        question TEXT,choices TEXT,methods TEXT,UNIQUE(card,ordinal));
        CREATE TABLE IF NOT EXISTS ratings(digest TEXT PRIMARY KEY,decision TEXT,created REAL);
        """)


def prepare(watch=False):
    import related

    model = None
    seen = set()
    while True:
        finished = watch and (s.STATE / "end").exists()
        if finished:
            # The last result can arrive between dashboard polls.
            s.import_trial()
        with s.db() as c:
            rows = c.execute(
                "SELECT id,path FROM cards WHERE id NOT IN (SELECT card FROM tasks)"
            ).fetchall()
        for cid, src in rows:
            if cid in seen:
                continue
            seen.add(cid)
            folder = Path(src)
            if not (folder / "records.json").exists():
                continue
            try:
                if model is None:
                    model = related.TextEncoder()
                items = list(packet(cid, folder, model))
                with s.db() as c:
                    c.executemany(
                        "INSERT OR IGNORE INTO tasks VALUES(?,?,?,?,?,?,?)", items
                    )
                print("Prepared", cid, len(items), flush=True)
            except (OSError, ValueError, KeyError) as e:
                print("Skipped", cid, type(e).__name__, file=sys.stderr)
        if not watch or finished:
            break
        time.sleep(24)


def next_task():
    with s.db() as c:
        n, done = c.execute(
            "SELECT count(*),count(r.created) FROM tasks t LEFT JOIN ratings r ON r.digest=t.digest"
        ).fetchone()
        item = c.execute("""SELECT c.id,c.title,c.batch,t.digest,t.question,t.choices
            FROM tasks t JOIN cards c ON t.card=c.id AND c.digest=t.source
            LEFT JOIN ratings r ON t.digest=r.digest WHERE r.digest IS NULL
            ORDER BY c.batch='Validation' DESC,c.id,ordinal LIMIT 1""").fetchone()
        return {
            "count": n,
            "done": done,
            "item": dict(item, choices=json.loads(item["choices"])) if item else None,
        }


def rate(digest, answers):
    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute(
            "SELECT t.choices FROM tasks t JOIN cards c ON t.card=c.id AND c.digest=t.source WHERE t.digest=?",
            (digest,),
        ).fetchone()
        if (
            not r
            or c.execute("SELECT 1 FROM ratings WHERE digest=?", (digest,)).fetchone()
        ):
            raise ValueError("This comparison has changed or was already rated.")
        if len(answers) != len(json.loads(r["choices"])) or any(
            x not in ("useful", "irrelevant", "misleading", "uncertain")
            for x in answers
        ):
            raise ValueError("Rate every passage")
        c.execute(
            "INSERT INTO ratings VALUES(?,?,?)",
            (digest, json.dumps(answers), time.time()),
        )


def summary():
    from collections import Counter, defaultdict

    scores = defaultdict(lambda: defaultdict(Counter))
    with s.db() as c:
        for row in c.execute(
            "SELECT batch,methods,decision FROM tasks t JOIN cards c ON t.card=c.id JOIN ratings r ON r.digest=t.digest"
        ):
            for methods, answer in zip(
                json.loads(row["methods"]), json.loads(row["decision"]), strict=True
            ):
                for m in methods:
                    scores[row["batch"]][m][answer] += 1
    return scores


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true")
    opts = parser.parse_args()
    setup()
    prepare(opts.watch)
