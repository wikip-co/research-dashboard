"""Private paired review. Only a local operator can install the frozen task file."""

import argparse
import hashlib
import json
import os
import random
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

import store as s


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def schedule(ratings, outlines):
    """Keep one shared list per identical reading task and retain every matching arm."""
    rows = json.loads((ratings / "tasks.json").read_text())
    key = json.loads((ratings / "key.json").read_text())
    groups = defaultdict(dict)
    for row in rows:
        lines = row["items"]
        if not lines:
            continue
        for item in lines:
            if not (
                0 <= item["start"] < item["end"] <= len(row["body"])
                and row["body"][item["start"] : item["end"]] == item["quote"]
            ):
                raise ValueError("Source changed")
        card = {k: row[k] for k in ("doi", "sha256", "coverage", "body", "items")}
        entry = groups[row["case"]].setdefault(
            digest(card), {"kind": "wording", "card": card, "arms": []}
        )
        entry["arms"].append(key[row["id"]])
    tasks = []
    rng = random.SystemRandom()
    while any(groups.values()):
        batch = []
        for case in groups.values():
            if case:
                batch.append(case.pop(rng.choice(list(case))))
        rng.shuffle(batch)
        if (
            tasks
            and len(batch) > 1
            and tasks[-1]["card"]["doi"] == batch[0]["card"]["doi"]
        ):
            batch.reverse()
        tasks.extend(batch)
    subjects = json.loads(outlines.read_text())["by_subject"]
    variants = []
    for subject, topics in subjects.items():
        items = [i for rows in topics.values() for i in rows]
        if len({i["doi"] for i in items}) < 2:
            continue
        for axis in ("doi", "topic"):
            blocks = defaultdict(list)
            for item in items:
                blocks[item[axis]].append(
                    {
                        k: item[k]
                        for k in (
                            "doi",
                            "title",
                            "quote",
                            "text",
                            "coverage",
                            "topic",
                            "choice",
                            "kind",
                            "start",
                            "end",
                            "sha256",
                        )
                    }
                )
            variants.append(
                {
                    "kind": "composition",
                    "arms": [axis],
                    "card": {"subject": subject, "blocks": list(blocks.items())},
                }
            )
    rng.shuffle(variants)
    for position, variant in enumerate(variants):
        tasks.insert((position + 1) * len(tasks) // (len(variants) + 1), variant)
    return tasks


def load():
    path = s.STATE / "comparisons" / "tasks.json"
    if not path.exists():
        return []
    return json.loads(path.read_text())


def read(db, tasks):
    saved = {
        r[0]: json.loads(r[1]) for r in db.execute("SELECT task,result FROM results")
    }
    return {digest(t): saved[digest(t)] for t in tasks if digest(t) in saved}


def next_item():
    tasks = load()
    path = s.STATE / "comparisons" / "results.db"
    saved = {}
    if path.is_file():
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            saved = read(db, tasks)
    for t in tasks:
        k = digest(t)
        if k not in saved:
            return {
                "count": len(tasks),
                "done": len(saved),
                "item": {"digest": k, "kind": t["kind"], "card": t["card"]},
            }
    return {"count": len(tasks), "done": len(saved), "item": None}


def save(key, answers, seconds):
    task = next((t for t in load() if digest(t) == key), None)
    if task is None:
        raise ValueError("Comparison expired. Reload.")
    lines = task["card"].get("items", [])
    if len(answers) != (len(lines) or 1):
        raise ValueError("Rate every item.")
    for i, row in enumerate(answers):
        changed = row["text"].strip()
        if row["choice"] == "edit" and (
            not changed or (lines and changed == lines[i]["text"].strip())
        ):
            raise ValueError("Include the correction or select a different rating.")
        if row["choice"] != "edit" and changed:
            raise ValueError("Choose edit to save a correction.")
    with closing(sqlite3.connect(s.STATE / "comparisons" / "results.db")) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS results(task TEXT PRIMARY KEY,result TEXT,created REAL)"
        )
        try:
            db.execute(
                "INSERT INTO results VALUES(?,?,unixepoch())",
                (key, json.dumps({"answers": answers, "seconds": seconds})),
            )
        except sqlite3.IntegrityError:
            raise ValueError("Rating already saved. Reload.") from None


# @lat: [[lat.md/operation#Masked comparisons]]
def report():
    tasks = load()
    if not tasks or next_item()["item"]:
        raise ValueError(
            "Finish the masked reviews before inspecting the method breakdown."
        )
    path = s.STATE / "comparisons" / "results.db"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        saved = read(db, tasks)
    totals = defaultdict(Counter)
    for task in tasks:
        value = saved[digest(task)]
        for arm in task["arms"]:
            counts = totals[arm]
            counts["seconds"] += value["seconds"]
            counts["tasks"] += 1
            for row in value["answers"]:
                counts[row["choice"]] += 1
                for flag in set(row["flags"]):
                    counts[flag] += 1
    for counts in totals.values():
        counts["unchanged_keeps_per_hour"] = round(
            counts["keep"] * 3600 / counts["seconds"], 2
        )
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install", nargs=2, type=Path, metavar=("RATINGS", "OUTLINES")
    )
    args = parser.parse_args()
    os.umask(0o077)
    if args.install:
        tasks = schedule(*args.install)
        if not tasks or len({digest(t) for t in tasks}) != len(tasks):
            parser.error("Missing or duplicate tasks")
        folder = s.STATE / "comparisons"
        folder.mkdir(mode=0o700)
        (folder / "tasks.json").write_text(json.dumps(tasks))
        print(Counter(t["kind"] for t in tasks))
    else:
        print(json.dumps(report(), indent=2))
