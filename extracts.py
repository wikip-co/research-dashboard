"""Private, per-statement review. A selection never changes a publication receipt."""

import json
import re
from pathlib import Path

import store as s


def catalog():
    pages = {}
    for path in (s.CONTENT / "Natural Healing").rglob("*.md"):
        if path.is_symlink():
            continue
        title = path.stem.replace("-", " ")
        name = re.sub(r"^what (are|is) ", "", title.casefold())
        pages.setdefault(name, []).append(str(path.relative_to(s.CONTENT)))
    return {name: v[0] for name, v in pages.items() if len(v) == 1}


def validate(folder, info, doc):
    packet = s.read(folder / "packet.json")
    if (
        doc["digest"] != info["digest"]
        or doc["sha256"] != packet["archive_sha256"]
        or doc["doi"] != packet["doi"]
    ):
        raise ValueError("Wrong source or draft")
    body = packet["body_markdown"]
    for item in doc["items"]:
        a, b = item["start"], item["end"]
        if not (0 <= a < b <= len(body)) or body[a:b] != item["quote"]:
            raise ValueError("Evidence has changed")
    return body


def register(cid, path):
    folder, info = s.card(cid)
    doc = json.loads(Path(path).read_text())
    validate(folder, info, doc)
    with s.db() as c:
        c.execute("INSERT INTO extracts(card,doc) VALUES(?,?)", (cid, json.dumps(doc)))
    return len(doc["items"])


def progress(items):
    focused = [item for item in items if item.get("highlight", True)]
    keeps = [item for item in items if item["choice"] == "keep"]
    return {
        "highlighted": len(focused),
        "highlights_reviewed": sum(item["choice"] != "pending" for item in focused),
        "pending": sum(item["choice"] == "pending" for item in items),
        "kept": len(keeps),
        "edited_keeps": sum(item["original"] != item["text"] for item in keeps),
        "skipped": sum(item["choice"] == "skip" for item in items),
    }


def load(cid):
    folder, info = s.card(cid)
    with s.db() as c:
        stored = c.execute("SELECT doc FROM extracts WHERE card=?", (cid,)).fetchone()
        if not stored:
            return {"ready": False, "title": info["title"]}
        edits = {
            r["ordinal"]: r
            for r in c.execute(
                """SELECT id,ordinal,data FROM statement_edits
        WHERE id IN (SELECT max(id) FROM statement_edits WHERE card=? GROUP BY ordinal)""",
                (cid,),
            )
        }
        # Each saved interval contributes effort, but only the last vote counts.
        effort = c.execute(
            """
            SELECT coalesce(sum(json_extract(data,'$.seconds')),0)
            FROM statement_edits WHERE card=?""",
            (cid,),
        ).fetchone()[0]
    doc = json.loads(stored["doc"])
    body = validate(folder, info, doc)
    pages = catalog()
    for i, item in enumerate(doc["items"]):
        item["ordinal"] = i
        item["version"] = 0
        item["choice"] = "pending"
        item["context"] = body[max(0, item["start"] - 460) : item["end"] + 460]
        if i in edits:
            item["original"] = item["text"]
            item.update(json.loads(edits[i]["data"]), version=edits[i]["id"])
        item["page"] = pages.get(item["subject"].casefold())
    coverage = (
        s.read(folder / "verify.json", {})
        .get("result", {})
        .get("coverage", info["coverage"])
    )
    return dict(
        doc,
        ready=True,
        progress=progress(doc["items"]),
        timed_seconds=effort,
        title=info["title"],
        coverage=coverage,
        draft_coverage=info["coverage"],
    )


def save(cid, ordinal, version, fields):
    doc = load(cid)
    if not doc["ready"] or not 0 <= ordinal < len(doc["items"]):
        raise LookupError
    for key in ("text", "subject", "topic"):
        fields[key] = " ".join(fields[key].split())
        if not fields[key]:
            raise ValueError("Enter a subject, topic and statement")
    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        latest = c.execute(
            "SELECT coalesce(max(id),0) FROM statement_edits WHERE card=? AND ordinal=?",
            (cid, ordinal),
        ).fetchone()[0]
        if latest != version:
            raise ValueError("Another edit was saved. Reload to see it.")
        row = c.execute(
            "INSERT INTO statement_edits(card,ordinal,data,created) VALUES(?,?,?,unixepoch())",
            (cid, ordinal, json.dumps(fields)),
        )
        return {
            "version": row.lastrowid,
            "page": catalog().get(fields["subject"].casefold()),
        }


def export(cid):
    doc = load(cid)
    if not doc["ready"]:
        raise LookupError
    groups = {}
    for item in doc["items"]:
        if item["choice"] != "keep":
            continue
        name = item["subject"]
        group = groups.setdefault(name, {"page": item["page"], "statements": []})
        if not item["page"]:
            group.update(proposed_stub={"title": name}, suggested_alert=name)
        group["statements"].append(
            {
                k: item[k]
                for k in (
                    "section",
                    "topic",
                    "kind",
                    "text",
                    "markers",
                    "start",
                    "end",
                    "quote",
                )
            }
        )
    return {
        "title": doc["title"],
        "doi": doc["doi"],
        "archive_sha256": doc["sha256"],
        "coverage": doc["coverage"],
        "private_review_only": True,
        "progress": doc["progress"],
        "timed_seconds": doc["timed_seconds"],
        "groups": groups,
    }


def markdown(doc):
    """Render a private editorial outline, never a validated publisher plan."""

    def plain(value):
        return re.sub(r"([\\`*_{}\[\]()<>#|!~])", r"\\\1", " ".join(value.split()))

    lines = [
        "# Private editorial outline",
        "",
        "Review before publication. The source links below identify the paper consulted. Earlier studies it cites have not been independently checked.",
        "",
    ]
    notes = {}
    for name, group in doc["groups"].items():
        lines.extend(["## " + plain(name), ""])
        if not group["page"]:
            lines.extend(["Proposed stub · check for an existing alias first.", ""])
        topics = {}
        for item in group["statements"]:
            kind = item["kind"]
            if kind == "Cited background" and not item["markers"]:
                kind = "Background (verify attribution)"
            attribution = (kind, item["section"], tuple(item["markers"]))
            key = notes.setdefault(attribution, f"source{len(notes) + 1}")
            topics.setdefault(item["topic"], []).append(
                f"- {plain(item['text'])}[^{key}]"
            )
        for topic, bullets in topics.items():
            lines.extend(["### " + plain(topic), "", *bullets, ""])
    if not doc["groups"]:
        lines.extend(["No statements kept yet.", ""])
    else:
        from urllib.parse import quote

        doi = doc["doi"]
        link = "https://doi.org/" + quote(doi, safe="/") if doi else "DOI unavailable"
        lines.extend(
            [
                "## Evidence",
                "",
                f"{plain(doc['title'])}. {link} · {plain(doc['coverage'])} source.",
                "",
            ]
        )
        for (kind, section, markers), key in notes.items():
            detail = plain(" ".join(markers))
            lines.extend(
                [f"[^{key}]: {plain(kind)} · {plain(section)} {detail}".rstrip(), ""]
            )
    return "\n".join(lines)
