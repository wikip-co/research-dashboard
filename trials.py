"""Private paired review. Only a local operator can install the frozen task file."""

import argparse
import hashlib
import json
import math
import os
import random
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from statistics import median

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
            headings = {
                id(i): name
                if i.get("topic_parents")
                or len({r["topic"].strip().casefold() for r in rows}) > 1
                else i["topic"]
                for name, rows in topics.items()
                for i in rows
            }
            for item in items:
                label = headings[id(item)] if axis == "topic" else item[axis]
                blocks[label].append(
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


ROUNDS = {
    "pilot": "comparisons",
    "replication": "comparisons-replication",
    "exp0033": "comparisons-exp0033",
}


def directory(round):
    return s.STATE / ROUNDS[round]


def load(round="pilot"):
    path = directory(round) / "tasks.json"
    if not path.exists():
        return []
    return json.loads(path.read_text())


def read(db, tasks):
    has_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='results'"
    ).fetchone()
    if not has_table:
        return {}
    saved = {
        r[0]: json.loads(r[1]) for r in db.execute("SELECT task,result FROM results")
    }
    return {digest(t): saved[digest(t)] for t in tasks if digest(t) in saved}


def next_item(round="pilot"):
    tasks = load(round)
    path = directory(round) / "results.db"
    saved = {}
    if path.is_file() and path.stat().st_size > 0:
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


def save(key, answers, seconds, timing=None, round="pilot"):
    task = next((t for t in load(round) if digest(t) == key), None)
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
    result = {"answers": answers, "seconds": seconds}
    if timing is not None:
        active = sum(timing[k] for k in ("reading", "source", "editing"))
        if (
            abs(active - seconds) > 0.01
            or timing["wall"] + 0.01 < seconds
            or timing["idle_pauses"] > timing["pauses"]
        ):
            raise ValueError("Inconsistent review timing.")
        result["timing"] = timing
    with closing(sqlite3.connect(directory(round) / "results.db")) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS results(task TEXT PRIMARY KEY,result TEXT,created REAL)"
        )
        try:
            db.execute(
                "INSERT INTO results VALUES(?,?,unixepoch())",
                (key, json.dumps(result)),
            )
        except sqlite3.IntegrityError:
            raise ValueError("Rating already saved. Reload.") from None


# @lat: [[lat.md/operation#Masked comparisons]]
def completed(round):
    tasks = load(round)
    if not tasks or next_item(round)["item"]:
        raise ValueError(
            "Finish the masked reviews before inspecting the method breakdown."
        )
    path = directory(round) / "results.db"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        saved = read(db, tasks)
    return [(t, saved[digest(t)]) for t in tasks]


def effort(round_name="pilot"):
    """One observation per saved screen, even if shared. No method names before completion."""
    samples = defaultdict(list)
    for task, result in completed(round_name):
        for name in ["all", task["kind"], *("method_" + a for a in task["arms"])]:
            samples[name].append((task, result))
    report = {}
    for name, rows in samples.items():
        durations = sorted(r["seconds"] for _, r in rows)
        timings = [r["timing"] for _, r in rows if "timing" in r]
        counts = Counter(a["choice"] for _, r in rows for a in r["answers"])
        report[name] = {
            "screens": len(rows),
            "seconds": round(sum(durations), 2),
            "median_seconds": round(median(durations), 2),
            "p90_seconds": round(durations[math.ceil(0.9 * len(rows)) - 1], 2),
            "over_five_minutes": sum(d > 300 for d in durations),
            "shared": sum(len(t["arms"]) > 1 for t, _ in rows),
            "timed_by_phase": len(timings),
            "ratings": dict(counts),
            "phase_totals": {
                k: round(sum(t[k] for t in timings), 2)
                for k in (
                    "reading",
                    "editing",
                    "source",
                    "wall",
                    "pauses",
                    "idle_pauses",
                    "interrupted",
                )
            }
            if timings
            else None,
        }
    return report


def report(round_name="pilot"):
    totals = defaultdict(Counter)
    for task, value in completed(round_name):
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


def summary(round_name):
    """Show aggregate screen effort only after the entire schedule has been completed."""
    rows = completed(round_name)
    groups = effort(round_name)
    rates = report(round_name)
    result = []
    for arm, counts in rates.items():
        metrics = groups["method_" + arm]
        ratings = sum(metrics["ratings"].values())
        result.append(
            dict(
                method=arm,
                **metrics,
                unchanged_percent=round(100 * counts["keep"] / ratings, 1),
                unchanged_per_hour=counts["unchanged_keeps_per_hour"],
                flags=sum(
                    counts[k]
                    for k in ("scope", "factual", "duplicate", "conflict", "omission")
                ),
            )
        )
    return {
        "overall": groups["all"],
        "methods": result,
        "longest": round(max(value["seconds"] for _, value in rows), 2),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install", nargs=2, type=Path, metavar=("RATINGS", "OUTLINES")
    )
    parser.add_argument("--round", choices=list(ROUNDS), default="pilot")
    parser.add_argument(
        "--effort",
        action="store_true",
        help="Show distinct-screen and per-method effort after completion",
    )
    args = parser.parse_args()
    os.umask(0o077)
    if args.install:
        tasks = schedule(*args.install)
        if not tasks or len({digest(t) for t in tasks}) != len(tasks):
            parser.error("Missing or duplicate tasks")
        folder = directory(args.round)
        folder.mkdir(mode=0o700)
        (folder / "tasks.json").write_text(json.dumps(tasks))
        print(Counter(t["kind"] for t in tasks))
    else:
        print(json.dumps((effort if args.effort else report)(args.round), indent=2))
