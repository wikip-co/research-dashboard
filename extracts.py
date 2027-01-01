"""Private, per-statement review. A selection never changes a publication receipt."""

import json
import re
from pathlib import Path

import samples
import store as s
from placement import catalog, placement, review_checks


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
    doc, _ = _review(cid)
    return doc


def abbreviation_context(body, text, flags):
    """Show source usage for all parenthetical codes on a suspect line."""
    if not flags:
        return []
    from wording import ACRONYM

    codes = list(dict.fromkeys([*flags, *ACRONYM.findall(text)]))
    excerpts = []
    for code in codes:
        # Look for the parenthetical form first, including singular forms
        # for abbreviations with a trailing lowercase plural s.
        pattern = re.escape(code.removesuffix("s")) + "s?"
        match = re.search(r"\(" + pattern + r"\)", body) or re.search(
            r"\b" + pattern + r"\b", body
        )
        if match:
            start, end = max(0, match.start() - 100), min(len(body), match.end() + 45)
            excerpts.append(
                {"code": code, "start": start, "end": end, "quote": body[start:end]}
            )
    return excerpts


def heading_paths(page):
    """Offer existing headings only from a catalog match. Skip code and reference sections."""
    current = []
    paths = []
    fenced = False
    for line in (s.CONTENT / page).read_text(encoding="utf-8-sig").splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if fenced or not (m := re.fullmatch(r"(#{2,4})\s+(.+)", line)):
            continue
        depth = len(m[1]) - 2
        label = m[2].strip().rstrip("#").strip()
        current = current[:depth]
        if (
            len(current) != depth
            or not 0 < len(label) <= 120
            or label.casefold()
            in {"references", "sources", "citations", "footnotes", "see also"}
        ):
            continue
        current = [*current, label]
        if current not in paths:
            paths.append(current)
    return paths


def _review(cid):
    import topic_paths
    from wording import check_expansions, vocabulary

    folder, info = samples.lookup(cid) if cid < 0 else s.card(cid)
    with s.db() as c:
        stored = c.execute("SELECT doc FROM extracts WHERE card=?", (cid,)).fetchone()
        if not stored:
            return {"ready": False, "title": info["title"]}, (set(), "")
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
    words = vocabulary(body)
    pages = catalog()
    page_paths = {}
    for i, item in enumerate(doc["items"]):
        item["ordinal"] = i
        item.setdefault("source_lead", False)
        item["version"] = 0
        item["choice"] = "pending"
        item["context"] = body[max(0, item["start"] - 460) : item["end"] + 460]
        if i in edits:
            item["original"] = item["text"]
            item.update(json.loads(edits[i]["data"]), version=edits[i]["id"])
        item.update(
            placement(pages, item["subject"], item.get("original", ""), item["text"])
        )
        item.setdefault("topic_parents", [])
        item["topic_suggestion"] = topic_paths.suggest(info["title"], item)
        if item["page"] and item["page"] not in page_paths:
            page_paths[item["page"]] = heading_paths(item["page"])
        item["check_expansions"] = check_expansions(item["text"], words)
        item["abbreviation_context"] = abbreviation_context(
            body, item["text"], item["check_expansions"]
        )
        item["checks"] = review_checks(
            item["subject"], item["text"], item["quote"], item["check_edit"]
        )
    coverage = (
        s.read(folder / "verify.json", {})
        .get("result", {})
        .get("coverage", info["coverage"])
    )
    return dict(
        doc,
        ready=True,
        heading_paths=page_paths,
        sample=cid < 0,
        progress=progress(doc["items"]),
        timed_seconds=effort,
        title=info["title"],
        coverage=coverage,
        draft_coverage=info["coverage"],
    ), (words, body)


# @lat: [[lat.md/operation#Start a private review desk]]
def save(cid, ordinal, version, fields):
    import topic_paths
    from wording import check_expansions

    doc, (words, body) = _review(cid)
    if not doc["ready"] or not 0 <= ordinal < len(doc["items"]):
        raise LookupError
    for key in ("text", "subject", "topic"):
        fields[key] = " ".join(fields[key].split())
        if not fields[key]:
            raise ValueError("Enter a subject, topic and statement")
    item = doc["items"][ordinal]
    parents = fields.get("topic_parents")
    if parents is None:
        parents = item.get("topic_parents", [])
    fields["topic_parents"] = topic_paths.normalize(parents, fields["topic"])[:-1]
    match = placement(
        catalog(), fields["subject"], item.get("original", item["text"]), fields["text"]
    )
    match["check_expansions"] = check_expansions(fields["text"], words)
    match["abbreviation_context"] = abbreviation_context(
        body, fields["text"], match["check_expansions"]
    )
    match["checks"] = review_checks(
        fields["subject"], fields["text"], item["quote"], match["check_edit"]
    )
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
            "topic_parents": fields["topic_parents"],
            **match,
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
        if item["ambiguous"]:
            group["ambiguous"] = item["ambiguous"]
        elif item["review_subject"]:
            group["review_subject"] = True
        elif item["parents"]:
            group["parent_context"] = item["parents"]
        elif not item["page"]:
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
                    "check_edit",
                    "checks",
                    "check_expansions",
                    "abbreviation_context",
                    "source_lead",
                    "start",
                    "end",
                    "quote",
                )
            }
            | {"topic_parents": item.get("topic_parents", [])}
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
    import topic_paths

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
        if group.get("ambiguous"):
            lines.extend(["Multiple pages match. Choose the existing destination.", ""])
        elif group.get("review_subject"):
            lines.extend(["Identify the natural item before choosing a page.", ""])
        elif group.get("proposed_stub"):
            lines.extend(["Proposed stub · check for an existing alias first.", ""])
        topics = []
        for item in group["statements"]:
            kind = item["kind"]
            if kind == "Cited background" and not item["markers"]:
                kind = "Background (verify attribution)"
            attribution = (kind, item["section"], tuple(item["markers"]))
            key = notes.setdefault(attribution, f"source{len(notes) + 1}")
            topics.append((topic_paths.path(item), f"- {plain(item['text'])}[^{key}]"))
        for depth, topic, bullets in topic_paths.outline(topics):
            lines.extend(["#" * (3 + depth) + " " + plain(topic), ""])
            if bullets:
                lines.extend([*bullets, ""])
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


def effort():
    """Time all saves and count only final decisions. Exclude partially timed histories from rates."""
    with s.db() as c:
        rows = c.execute("""
        WITH history AS (
          SELECT card,ordinal,data,
            row_number() OVER w AS seq,
            min(coalesce(json_extract(data,'$.seconds'),0)) OVER full_history AS shortest,
            sum(coalesce(json_extract(data,'$.seconds'),0)) OVER full_history AS seconds
          FROM statement_edits
          WINDOW w AS (PARTITION BY card,ordinal ORDER BY id DESC),
                 full_history AS (PARTITION BY card,ordinal)
        )
        SELECT h.seconds,h.shortest,json_extract(h.data,'$.choice') AS choice,
          json_extract(h.data,'$.text') != json_extract(e.doc,'$.items[' || h.ordinal || '].text') AS changed
        FROM history h JOIN extracts e ON e.card=h.card
        WHERE h.seq=1 AND json_extract(h.data,'$.choice') IN ('keep','skip')
        """).fetchall()
    kept = [r for r in rows if r["choice"] == "keep"]
    timed = [r for r in rows if r["shortest"] > 0]
    seconds = sum(r["seconds"] for r in timed)
    return {
        "decisions": len(rows),
        "kept": len(kept),
        "unchanged": sum(1 for r in kept if not r["changed"]),
        "timed": len(timed),
        "seconds": seconds,
        "kept_per_hour": round(
            3600 * sum(r["choice"] == "keep" for r in timed) / seconds, 1
        )
        if seconds
        else None,
    }
