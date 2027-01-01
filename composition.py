"""Read-only article previews from latest keeps. No article decision or publisher interface."""

import re
from collections import defaultdict

import store as s
from placement import catalog, resolve, review_checks


def section_text(article):
    """Index article sections by their exact path. Preserve repeated heading occurrences."""
    parts = defaultdict(list)
    path = []
    fenced = False
    for line in article.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        match = None if fenced else re.fullmatch(r"(#{2,6})\s+(.+)", line)
        if match:
            path = path[: len(match[1]) - 2] + [match[2].strip().rstrip("#").strip()]
            parts[tuple(path)].append("")
        elif path:
            parts[tuple(path)].append(line)
    return {k: "\n".join(v).strip() for k, v in parts.items()}


def compile_pages(bundles, pages):
    import topic_paths
    from reading_checks import cues, norm
    from wording import check_expansions, vocabulary

    groups = {}
    for cid, doc, title, coverage, history in bundles:
        versions = {i: (version, data) for version, i, data, _ in history}
        words = None
        for ordinal, (version, edit) in versions.items():
            if edit["choice"] != "keep":
                continue
            if not 0 <= ordinal < len(doc["items"]):
                raise ValueError("Unknown statement")
            raw = doc["items"][ordinal]
            text = edit["text"]
            subject = edit["subject"]
            assigned = resolve(
                pages, subject, raw["text"], text, edit.get("destination", "")
            )
            page = assigned["page"]
            group = groups.setdefault(
                ("page", page) if page else ("unmatched", norm(subject)),
                {
                    "page": page,
                    "name": page.split("/")[-1][:-3].replace("-", " ")
                    if page
                    else subject,
                    "entries": [],
                    "sources": {},
                },
            )
            source = group["sources"].setdefault(
                doc["doi"],
                {
                    "number": len(group["sources"]) + 1,
                    "title": title,
                    "doi": doc["doi"],
                },
            )
            checks = review_checks(subject, text, raw["quote"], assigned["check_edit"])
            if assigned["check_edit"]:
                checks.append(
                    "Earlier wording mentioned "
                    + ", ".join(assigned["check_edit"])
                    + "."
                )
            if assigned["route_warning"]:
                checks.append(assigned["route_warning"])
            if words is None:
                words = vocabulary(" ".join(i["quote"] for i in doc["items"]))
            if check_expansions(text, words):
                checks.append("Check abbreviations against the full paper.")
            group["entries"].append(
                (
                    topic_paths.path(edit),
                    {
                        "card": cid,
                        "ordinal": ordinal,
                        "version": version,
                        "number": source["number"],
                        "doi": doc["doi"],
                        "sha256": doc["sha256"],
                        "coverage": coverage,
                        "section": raw["section"],
                        "kind": edit["kind"],
                        "subject": subject,
                        "text": text,
                        "quote": raw["quote"],
                        "start": raw["start"],
                        "end": raw["end"],
                        "markers": raw.get("markers", []),
                        "checks": checks,
                        "cues": cues(raw["quote"]),
                    },
                )
            )
    for group in groups.values():
        raw_page = (
            (s.CONTENT / group["page"]).read_text(encoding="utf-8-sig")
            if group["page"]
            else ""
        )
        group["current_page"] = raw_page
        headings = section_text(raw_page)
        article = norm(raw_page)
        group["existing_headings"] = [" › ".join(p) for p in headings]
        existing = {}
        for path, content in headings.items():
            k = tuple(label.casefold() for label in path)
            existing[k] = (existing.get(k, "") + "\n" + content).strip()
        group["sources"] = list(group["sources"].values())
        entries = group.pop("entries")
        group["count"] = len(entries)
        group["sections"] = []
        seen = {}
        stack = []
        for depth, label, rows in topic_paths.outline(entries):
            stack = stack[:depth] + [label]
            path = tuple(k.casefold() for k in stack)
            for row in rows:
                text = norm(row["text"])
                if text in article:
                    row["checks"].append("Same wording appears on this page.")
                if text in seen:
                    row["checks"].append("Repeated wording across kept statements.")
                    if (
                        "Repeated wording across kept statements."
                        not in seen[text]["checks"]
                    ):
                        seen[text]["checks"].append(
                            "Repeated wording across kept statements."
                        )
                seen[text] = row
            if (
                len({r["doi"] for r in rows}) > 1
                and len({"Null result" in r["cues"] for r in rows}) > 1
            ):
                for r in rows:
                    r["checks"].append(
                        "Compare null and other results under this heading. Check populations and outcomes."
                    )
            group["sections"].append(
                {
                    "depth": depth,
                    "label": label,
                    "existing": existing.get(path),
                    "items": rows,
                }
            )
    return sorted(
        groups.values(), key=lambda g: (-len(g["sources"]), -g["count"], g["name"])
    )


def preview():
    from statement_index import read_desk

    groups = compile_pages(read_desk(s.STATE / "desk.db"), catalog())
    return {
        "private_review_only": True,
        "groups": groups,
        "kept": sum(g["count"] for g in groups),
    }
