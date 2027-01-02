"""Multi-paper article composition, exact diffing, reversible drafts, approval binding, and mock proposals."""

from __future__ import annotations

import difflib
import hashlib
import inspect
import json
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote, unquote

import yaml

import store as s
from placement import catalog, resolve, review_checks


def _load_publisher_rules():
    """Use wiki-research-publisher's footnote and Markdown rules when the sibling checkout is present."""
    src = Path(__file__).resolve().parents[1] / "wiki-research-publisher" / "src"
    if src.is_dir():
        entry = str(src)
        if entry not in sys.path:
            sys.path.insert(0, entry)
    try:
        from wiki_research_publisher import render as publisher_render
    except ImportError:
        return None
    return {
        "next": publisher_render.next_footnote_number,
        "doi": publisher_render.normalize_doi,
        "index": publisher_render.parse_footnote_index,
        "validate": publisher_render.validate_rendered_markdown,
        "split_tail": getattr(publisher_render, "split_trailing_footnotes", None),
        "dedupe_authors": getattr(publisher_render, "dedupe_authors", None),
    }


_PUBLISHER = _load_publisher_rules()

_FOOTNOTE_DEF_RE = re.compile(r"^\[\^(\d+)\]:(.*)$", re.MULTILINE)
_FOOTNOTE_REF_RE = re.compile(r"\[\^(\d+)\](?!:)")
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s<>\"'`\]]+)", re.IGNORECASE)
_DOSE_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mg|g|µg|ug|mcg|ng|ml|mL|L|IU|µM|uM|mM|nM|%|mg/kg|g/day|mg/day|mg/d)\b",
    re.IGNORECASE,
)
_MODEL_PATTERNS = {
    "human": re.compile(
        r"\b(?:patients?|participants?|subjects?|adults?|children|women|men|clinical trial|randomized|placebo|volunteers?|human)\b",
        re.IGNORECASE,
    ),
    "rat": re.compile(r"\b(?:rats?|wistar|sprague[- ]dawley)\b", re.IGNORECASE),
    "mouse": re.compile(r"\b(?:mice|mouse|murine|c57bl|balb/c)\b", re.IGNORECASE),
    "cell": re.compile(
        r"\b(?:in vitro|cell lines?|cultured cells?|pc12|hepg2|hela|macrophages?|neurons? in culture)\b",
        re.IGNORECASE,
    ),
}
_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "were",
    "was",
    "are",
    "has",
    "have",
    "had",
    "not",
    "but",
    "into",
    "than",
    "compared",
    "significantly",
    "group",
    "groups",
    "study",
    "levels",
}


def canonical_doi(raw: str | None) -> str:
    """Normalize a DOI string for exact deduplication without substring collisions."""
    if _PUBLISHER is not None:
        return _PUBLISHER["doi"](raw).casefold()
    if not raw or not isinstance(raw, str):
        return ""
    value = unquote(raw).strip()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^doi:\s*", "", value, flags=re.IGNORECASE)
    value = value.split("?", 1)[0].split("#", 1)[0].strip()
    value = re.sub(
        r"(?:/(?:full|abstract|pdf|epdf|html|tables/\d+|figures/\d+)|\.(?:pdf|full|html))$",
        "",
        value,
        flags=re.IGNORECASE,
    )
    value = value.rstrip(".,;:!?")
    while value.endswith(")") and value.count(")") > value.count("("):
        value = value[:-1]
    value = value.rstrip(".,;:!?")
    return value.casefold()


def _extract_dois(text: str) -> set[str]:
    dois = set()
    for m in _DOI_RE.finditer(text or ""):
        token = m.group(1)
        # Trim unbalanced trailing ')' if inside Markdown link (...).
        while token.endswith(")") and token.count(")") > token.count("("):
            token = token[:-1]
        norm = canonical_doi(token)
        if norm:
            dois.add(norm)
    return dois


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_json(obj) -> str:
    return _sha256_bytes(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode(
            "utf-8"
        )
    )


def _content_git_head() -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(s.CONTENT), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "untracked"


def _page_path(destination: str):
    if not destination or not isinstance(destination, str):
        raise ValueError("Choose a destination page from the current catalog.")
    pages = catalog()
    all_pages = {p for paths in pages.values() for p in paths}
    if destination not in all_pages:
        raise ValueError("Destination page is not in the current catalog.")
    path = (s.CONTENT / destination).resolve()
    if not path.is_relative_to(s.CONTENT.resolve()) or not path.is_file():
        raise ValueError("Destination file unavailable.")
    return path


def _source_body(cid, doc):
    try:
        import samples

        folder, _ = samples.lookup(cid) if cid < 0 else s.card(cid)
        packet = s.read(folder / "packet.json", {})
        if isinstance(packet.get("body_markdown"), str) and packet["body_markdown"]:
            return packet["body_markdown"]
    except (LookupError, OSError, ValueError, KeyError):
        return " ".join(i["quote"] for i in doc["items"])
    return " ".join(i["quote"] for i in doc["items"])


def _source_metadata(cid, doc):
    meta = {
        "journal": "",
        "pub_date": "",
        "authors": [],
        "study_type": "",
        "archive_url": "",
    }
    try:
        import samples

        folder, _ = samples.lookup(cid) if cid < 0 else s.card(cid)
        packet = s.read(folder / "packet.json", {})
        for k in ("journal", "pub_date", "study_type", "archive_url"):
            if isinstance(packet.get(k), str):
                meta[k] = packet[k]
        if isinstance(packet.get("authors"), list):
            meta["authors"] = [str(a) for a in packet["authors"] if a]
    except (LookupError, OSError, ValueError, KeyError):
        return meta
    return meta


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


def _read_bundles():
    from statement_index import read_desk

    source_errors = []
    params = inspect.signature(read_desk).parameters
    if "only_kept" in params and "errors" in params:
        bundles = read_desk(s.STATE / "desk.db", only_kept=True, errors=source_errors)
    else:
        bundles = read_desk(s.STATE / "desk.db")
    return bundles, source_errors


def compile_pages(bundles, pages):
    import topic_paths
    from reading_checks import cues, norm
    from wording import check_expansions, vocabulary

    groups = {}
    for cid, doc, title, coverage, history in bundles:
        versions = {i: (version, data) for version, i, data, _ in history}
        words = None
        src_meta = None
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
            doi_key = canonical_doi(doc["doi"]) or doc["doi"]
            if src_meta is None:
                src_meta = _source_metadata(cid, doc)
            source = group["sources"].setdefault(
                doi_key,
                {
                    "number": len(group["sources"]) + 1,
                    "title": title,
                    "doi": doc["doi"],
                    "canonical_doi": doi_key,
                    "coverage": coverage,
                    **src_meta,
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
                words = vocabulary(_source_body(cid, doc))
            if check_expansions(text, words):
                checks.append("Check abbreviations against the full paper.")
            group["entries"].append(
                (
                    topic_paths.path(edit),
                    {
                        "card": cid,
                        "ordinal": ordinal,
                        "version": version,
                        "extract_digest": doc.get("digest", ""),
                        "number": source["number"],
                        "title": title,
                        "doi": doc["doi"],
                        "canonical_doi": doi_key,
                        "sha256": doc["sha256"],
                        "coverage": coverage,
                        "section": raw["section"],
                        "kind": edit["kind"],
                        "subject": subject,
                        "topic": edit["topic"],
                        "topic_parents": list(edit.get("topic_parents", [])),
                        "text": text,
                        "quote": raw["quote"],
                        "start": raw["start"],
                        "end": raw["end"],
                        "markers": raw.get("markers", []),
                        "checks": checks,
                        "cues": cues(raw["quote"]),
                        **src_meta,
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
                len({r["canonical_doi"] for r in rows}) > 1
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
    bundles, source_errors = _read_bundles()
    groups = compile_pages(bundles, catalog())
    return {
        "private_review_only": True,
        "groups": groups,
        "kept": sum(g["count"] for g in groups),
        "unverified_sources": source_errors,
    }


# ---------------------------------------------------------------------------
# Priority 1: Complete Multi-Paper Article Composition
# ---------------------------------------------------------------------------


def _normalize_heading_path(path: list[str]) -> list[str]:
    if not isinstance(path, list) or not 1 <= len(path) <= 4:
        raise ValueError("Heading path must contain 1 to 4 headings.")
    cleaned = []
    seen = set()
    for raw in path:
        if not isinstance(raw, str):
            raise TypeError("Heading must be text.")
        label = re.sub(r"^#+\s*", "", " ".join(raw.split())).strip()
        if not 0 < len(label) <= 120:
            raise ValueError("Each heading must be 1 to 120 characters.")
        if label.casefold() in seen:
            raise ValueError("Use each heading only once in a path.")
        seen.add(label.casefold())
        cleaned.append(label)
    return cleaned


def _split_frontmatter(text: str) -> tuple[dict, str]:
    normalized = text.lstrip("\ufeff").replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return {}, normalized
    lines = normalized.splitlines()
    for idx, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            fm_raw = "\n".join(lines[1:idx])
            body = "\n".join(lines[idx + 1 :]).lstrip("\n")
            try:
                meta = yaml.safe_load(fm_raw) or {}
            except yaml.YAMLError as exc:
                raise ValueError(f"Malformed target frontmatter: {exc}") from exc
            return (meta if isinstance(meta, dict) else {}), body
    raise ValueError("Unclosed YAML frontmatter in target article.")


def _build_frontmatter_doc(meta: dict, body: str) -> str:
    cleaned = {k: v for k, v in meta.items() if v not in (None, "", [])}
    if not cleaned:
        return body.strip() + "\n"
    fm = yaml.safe_dump(
        cleaned, sort_keys=False, allow_unicode=True, default_flow_style=False
    ).strip()
    return f"---\n{fm}\n---\n\n{body.strip()}\n"


def existing_doi_footnotes(body: str) -> dict[str, int]:
    """Map exact canonical DOIs to existing footnote numbers (no substring matching)."""
    if _PUBLISHER is not None:
        mapping: dict[str, int] = {}
        for num, identifiers in _PUBLISHER["index"](body).items():
            for doi in identifiers.get("dois") or ():
                mapping.setdefault(str(doi).casefold(), num)
        return mapping
    mapping: dict[str, int] = {}
    blocks = re.split(r"(?=^\[\^\d+\]:)", body, flags=re.MULTILINE)
    for block in blocks:
        m = re.match(r"^\[\^(\d+)\]:", block)
        if not m:
            continue
        num = int(m.group(1))
        for doi in _extract_dois(block):
            mapping.setdefault(doi, num)
    return mapping


def _next_footnote_number(body: str) -> int:
    if _PUBLISHER is not None:
        return _PUBLISHER["next"](body)
    nums = [int(m.group(1)) for m in _FOOTNOTE_DEF_RE.finditer(body)]
    return (max(nums) + 1) if nums else 1


def _render_footnote_block(fn_num: int, src: dict) -> str:
    doi = src.get("doi", "").strip()
    title = src.get("title") or "Source"
    link_url = "https://doi.org/" + quote(doi, safe="/:@-._~!$&'()*+,;=") if doi else ""
    title_line = f"[{title}]({link_url})" if link_url else title
    lines = [f"[^{fn_num}]: **Title:** {title_line}<br>"]
    if src.get("journal"):
        lines.append(f"**Publication:** {src['journal']}<br>")
    if src.get("pub_date"):
        lines.append(f"**Date:** {src['pub_date']}<br>")
    if src.get("study_type"):
        lines.append(f"**Study Type:** {src['study_type']}<br>")
    if src.get("authors"):
        unique_authors = _dedupe_authors(list(src["authors"]))
        if unique_authors:
            lines.append(f"**Author(s):** {', '.join(unique_authors[:10])}<br>")
    if src.get("coverage") == "abstract":
        lines.append(
            "**Evidence note:** These findings come from the abstract. "
            "We could not check the full methods or results. See the linked study for details.<br>"
        )
    archive = (src.get("archive_url") or "").strip()
    if archive.startswith(("https://", "http://")):
        lines.append(f"**Copy:** [archive]({archive})")
    lines[-1] = re.sub(r"<br>$", "", lines[-1])
    return "\n".join(lines)


def _dedupe_authors(authors: list[str]) -> list[str]:
    if _PUBLISHER is not None and _PUBLISHER.get("dedupe_authors") is not None:
        return list(_PUBLISHER["dedupe_authors"](authors))
    seen: set[str] = set()
    out: list[str] = []
    for raw in authors:
        cleaned = " ".join(str(raw).split()).strip(" ;,")
        if not cleaned:
            continue
        norm_name = cleaned
        if "," in norm_name:
            parts = [p.strip() for p in norm_name.split(",", 1)]
            if parts[0] and parts[1]:
                norm_name = f"{parts[1]} {parts[0]}"
        key = " ".join(
            t.strip(".") for t in norm_name.casefold().split() if t.strip(".")
        )
        if key and key not in seen:
            seen.add(key)
            out.append(cleaned)
    return out


def _split_trailing_footnotes(body: str) -> tuple[str, str]:
    """Split only trailing footnote block without trapping later headings."""
    if _PUBLISHER is not None and _PUBLISHER.get("split_tail") is not None:
        return _PUBLISHER["split_tail"](body)
    lines = body.splitlines()
    if not lines:
        return "", ""
    spans: list[tuple[int, int]] = []
    fenced = False
    i = 0
    n = len(lines)
    while i < n:
        if lines[i].lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            i += 1
            continue
        if fenced or not _FOOTNOTE_DEF_RE.match(lines[i]):
            i += 1
            continue
        start = i
        i += 1
        while i < n:
            if lines[i].lstrip().startswith(("```", "~~~")):
                break
            if _FOOTNOTE_DEF_RE.match(lines[i]) or re.match(r"^#{1,6}\s", lines[i]):
                break
            if not lines[i].strip():
                nxt = i + 1
                while nxt < n and not lines[nxt].strip():
                    nxt += 1
                if nxt < n and lines[nxt].startswith(("    ", "\t")):
                    i = nxt
                    continue
                break
            i += 1
        spans.append((start, i))
    if not spans:
        return body.rstrip(), ""
    last_nonblank = n - 1
    while last_nonblank >= 0 and not lines[last_nonblank].strip():
        last_nonblank -= 1
    if spans[-1][1] - 1 < last_nonblank:
        return body.rstrip(), ""
    first_tail = spans[-1][0]
    for prev_idx in range(len(spans) - 2, -1, -1):
        prev_start, prev_end = spans[prev_idx]
        if all(not lines[k].strip() for k in range(prev_end, first_tail)):
            first_tail = prev_start
        else:
            break
    main_body = "\n".join(lines[:first_tail]).rstrip()
    footnotes_tail = "\n".join(lines[first_tail:]).strip()
    return main_body, footnotes_tail


def _insert_heading_bullets(
    lines: list[str], heading_path: list[str], bullets: list[str]
):
    """Insert rendered bullets under an existing or new 1..4-level heading path."""
    # Walk down the path matching existing headings inside the parent span.
    span_start = 0
    span_end = len(lines)
    matched_depth = 0

    for depth, label in enumerate(heading_path):
        level = depth + 2  # depth 0 -> ##, depth 1 -> ###, ...
        found = None
        fenced = False
        for i in range(span_start, span_end):
            if lines[i].lstrip().startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if fenced:
                continue
            m = re.fullmatch(r"(#{2,6})\s+(.+)", lines[i].strip())
            if m and len(m.group(1)) == level:
                cur_label = m.group(2).strip().rstrip("#").strip()
                if cur_label.casefold() == label.casefold():
                    found = i
                    break
        if found is None:
            break
        # Find end of this heading's subtree (next heading of <= level, ignoring fences)
        next_end = span_end
        fenced = False
        for j in range(found + 1, span_end):
            if lines[j].lstrip().startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if fenced:
                continue
            m = re.match(r"^(#{1,6})\s+", lines[j])
            if m and len(m.group(1)) <= level:
                next_end = j
                break
        span_start = found + 1
        span_end = next_end
        matched_depth = depth + 1

    # Determine exact insertion point inside [span_start, span_end)
    if matched_depth == len(heading_path):
        # Insert before the first child heading under the matched heading
        pos = span_end
        fenced = False
        for j in range(span_start, span_end):
            if lines[j].lstrip().startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if not fenced and lines[j].startswith("#"):
                pos = j
                break
        while pos > span_start and lines[pos - 1].strip() == "":
            pos -= 1
        block = []
        if pos > 0 and lines[pos - 1].strip() and not lines[pos - 1].startswith("- "):
            block.append("")
        block.extend(bullets)
        if pos < len(lines) and lines[pos].strip():
            block.append("")
        lines[pos:pos] = block
    else:
        # Append remaining missing heading levels at span_end
        pos = span_end
        while pos > 0 and lines[pos - 1].strip() == "":
            pos -= 1
        block = []
        if pos > 0:
            block.append("")
        for d in range(matched_depth, len(heading_path)):
            block.append("#" * (d + 2) + " " + heading_path[d])
            block.append("")
        block.extend(bullets)
        if pos < len(lines) and lines[pos].strip():
            block.append("")
        lines[pos:pos] = block


def _local_validate_rendered_markdown(markdown: str) -> list[str]:
    """Local structural checks used only when the publisher package cannot be imported."""
    errors = []
    try:
        meta, body = _split_frontmatter(markdown)
    except ValueError as exc:
        return [f"rendered:frontmatter:{exc}"]
    if not isinstance(meta.get("title"), str) or not meta["title"].strip():
        errors.append("rendered:missing_title")
    if "tags" in meta and not isinstance(meta["tags"], list):
        errors.append("rendered:tags_not_list")
    if re.search(r"\[[^\]]+\]\(#[^)]+\)", body):
        errors.append("rendered:internal_anchor_link_detected")
    fenced = False
    for line in body.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if not fenced and re.match(r"^#{2,6}\s+#+", line):
            errors.append(f"rendered:malformed_heading:{line.strip()}")
    defined = {m.group(1) for m in _FOOTNOTE_DEF_RE.finditer(body)}
    referenced = {m.group(1) for m in _FOOTNOTE_REF_RE.finditer(body)}
    missing = sorted(referenced - defined)
    if missing:
        errors.append(f"rendered:undefined_footnotes:{','.join(missing)}")
    return errors


def _introduced(current: list[str], baseline: list[str]) -> list[str]:
    remaining = Counter(baseline)
    introduced = []
    for err in current:
        if remaining[err]:
            remaining[err] -= 1
        else:
            introduced.append(err)
    return introduced


def validate_rendered_markdown(
    markdown: str, *, baseline: str | None = None
) -> list[str]:
    """Apply wiki-research-publisher validation. Legacy page issues are not charged to the draft."""
    check = (
        _PUBLISHER["validate"]
        if _PUBLISHER is not None
        else _local_validate_rendered_markdown
    )
    current = list(check(markdown))
    if baseline is None:
        return current
    return _introduced(current, list(check(baseline)))


def _assert_diff_applies(diff: str) -> None:
    """Prove the unified diff applies to the content checkout without modifying it."""
    if not diff.strip():
        return
    repo = str(s.CONTENT)
    probe = subprocess.run(
        ["git", "-C", repo, "rev-parse", "--is-inside-work-tree"],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        raise ValueError(
            "Content checkout is not a git worktree, so the diff cannot be checked."
        )
    result = subprocess.run(
        ["git", "-C", repo, "apply", "--check", "--whitespace=nowarn", "-"],
        input=diff,
        check=False,
        text=True,
        capture_output=True,
        timeout=20,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "git apply --check failed").strip()
        raise ValueError(
            "Proposed diff does not apply cleanly to the content checkout: "
            + detail[:500]
        )


def render_composition_markdown(
    existing_markdown: str, destination: str, items: list[dict]
) -> dict:
    """Deterministically render composed multi-paper items into exact Markdown + unified diff."""
    meta, body = _split_frontmatter(existing_markdown)
    doi_to_fn = existing_doi_footnotes(body)
    next_fn = _next_footnote_number(body)
    new_footnotes: list[tuple[int, dict]] = []
    citations: list[dict] = []
    seen_citation_dois: set[str] = set()

    # Assign footnote numbers deterministically in order of appearance, consolidating duplicate DOIs.
    item_footnotes: list[list[int]] = []
    for entry in items:
        fns = []
        for src in entry["sources"]:
            cdoi = (
                canonical_doi(src.get("doi")) or src.get("doi", "").strip().casefold()
            )
            if cdoi in doi_to_fn:
                fn = doi_to_fn[cdoi]
                reused = True
            else:
                fn = next_fn
                next_fn += 1
                doi_to_fn[cdoi] = fn
                new_footnotes.append((fn, src))
                reused = False
            if fn not in fns:
                fns.append(fn)
            if cdoi not in seen_citation_dois:
                seen_citation_dois.add(cdoi)
                citations.append(
                    {
                        "number": fn,
                        "doi": src.get("doi", ""),
                        "canonical_doi": cdoi,
                        "title": src.get("title", ""),
                        "coverage": src.get("coverage", ""),
                        "reused_existing": reused,
                    }
                )
        item_footnotes.append(sorted(fns))

    main_body, footnotes_tail = _split_trailing_footnotes(body)
    lines = main_body.splitlines() if main_body else []

    # Group consecutive/same-path items in user-specified order
    grouped_order: list[tuple[tuple[str, ...], list[str], list[str]]] = []
    group_map: dict[tuple[str, ...], int] = {}
    for entry, fns in zip(items, item_footnotes, strict=True):
        hpath = _normalize_heading_path(entry["heading_path"])
        key = tuple(h.casefold() for h in hpath)
        prefix = ""
        if entry.get("kind") == "Cited background":
            prefix = (
                "**Background from cited research.** The article summarizes earlier work. "
                "The original study was not independently checked. "
            )
        fn_tags = "".join(f"[^{n}]" for n in fns)
        text = " ".join(entry["text"].split())
        bullet_line = f"- {prefix}{text}{fn_tags}"
        if key not in group_map:
            group_map[key] = len(grouped_order)
            grouped_order.append((key, hpath, [bullet_line]))
        else:
            grouped_order[group_map[key]][2].append(bullet_line)

    for _, hpath, bullets in grouped_order:
        _insert_heading_bullets(lines, hpath, bullets)

    rebuilt = "\n".join(lines).strip()
    fn_blocks = []
    if footnotes_tail:
        fn_blocks.append(footnotes_tail)
    for fn, src in new_footnotes:
        fn_blocks.append(_render_footnote_block(fn, src))
    if fn_blocks:
        rebuilt = f"{rebuilt}\n\n" + "\n\n".join(fn_blocks)

    rendered = _build_frontmatter_doc(meta, rebuilt)
    before = existing_markdown.lstrip("\ufeff").replace("\r\n", "\n")
    diff = "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in difflib.unified_diff(
            before.splitlines(keepends=True),
            rendered.splitlines(keepends=True),
            fromfile=f"a/{destination}",
            tofile=f"b/{destination}",
        )
    )
    validation_errors = validate_rendered_markdown(rendered, baseline=before)
    return {
        "rendered": rendered,
        "rendered_sha256": _sha256_bytes(rendered.encode("utf-8")),
        "diff": diff,
        "diff_sha256": _sha256_bytes(diff.encode("utf-8")),
        "citations": citations,
        "validation_errors": validation_errors,
    }


def _tokens(text: str) -> set[str]:
    return {
        w
        for w in re.findall(r"[a-z0-9]+", text.casefold())
        if len(w) >= 3 and w not in _STOPWORDS
    }


def _detected_models(text: str) -> set[str]:
    return {name for name, pat in _MODEL_PATTERNS.items() if pat.search(text)}


def check_merge_compatibility(entries: list[dict]) -> dict:
    """Warn if candidate merge entries differ materially in model, subject, dose, or polarity."""
    from reading_checks import NULL

    warnings = []
    subjects = {
        e.get("subject", "").strip().casefold() for e in entries if e.get("subject")
    }
    if len(subjects) > 1:
        warnings.append(
            f"Different substances/formulations ({', '.join(sorted(subjects))}). Do not merge distinct interventions."
        )
    models = [
        _detected_models(e["text"] + " " + " ".join(s["quote"] for s in e["sources"]))
        for e in entries
    ]
    non_empty_models = [m for m in models if m]
    if len(non_empty_models) >= 2 and len({frozenset(m) for m in non_empty_models}) > 1:
        warnings.append(
            "Different populations or experimental models detected ("
            + " vs ".join(", ".join(sorted(m)) for m in non_empty_models)
            + "). Keep distinct models separate."
        )
    polarities = [bool(NULL.search(e["text"])) for e in entries]
    if len(set(polarities)) > 1:
        warnings.append(
            "Conflicting null vs non-null findings. Retain contradictory findings separately."
        )
    doses = [set(_DOSE_RE.findall(e["text"])) for e in entries]
    non_empty_doses = [d for d in doses if d]
    if len(non_empty_doses) >= 2 and len({frozenset(d) for d in non_empty_doses}) > 1:
        warnings.append(
            "Different doses/concentrations detected. Verify equivalence before merging."
        )
    kinds = {e.get("kind", "") for e in entries}
    if "Limitation" in kinds and len(kinds) > 1:
        warnings.append("Do not merge a Limitation into a primary Finding.")
    return {"compatible": not warnings, "warnings": warnings}


def find_potential_duplicates(items: list[dict], existing_page: str) -> list[dict]:
    """Identify potential duplicate statements across papers or against the existing page."""
    from reading_checks import norm

    page_norm = norm(existing_page)
    alerts = []
    tok_list = [_tokens(item["text"]) for item in items]
    for i, item in enumerate(items):
        if norm(item["text"]) in page_norm:
            alerts.append(
                {
                    "kind": "existing_page",
                    "item_ids": [item["id"]],
                    "similarity": 1.0,
                    "message": "Same wording already appears on the target page.",
                }
            )
        for j in range(i + 1, len(items)):
            a, b = tok_list[i], tok_list[j]
            if not a or not b:
                continue
            sim = len(a & b) / len(a | b)
            same_norm = norm(item["text"]) == norm(items[j]["text"])
            if same_norm or sim >= 0.65:
                compat = check_merge_compatibility([item, items[j]])
                alerts.append(
                    {
                        "kind": "near_duplicate",
                        "item_ids": [item["id"], items[j]["id"]],
                        "similarity": round(1.0 if same_norm else sim, 3),
                        "merge_compatible": compat["compatible"],
                        "merge_warnings": compat["warnings"],
                        "message": (
                            "Potential duplicate statement across entries."
                            if compat["compatible"]
                            else "Similar wording with material differences; review carefully before merging."
                        ),
                    }
                )
    return alerts


def _evidence_fingerprint(items: list[dict]) -> str:
    records = []
    for entry in items:
        for src in entry["sources"]:
            records.append(
                {
                    "card": src["card"],
                    "ordinal": src["ordinal"],
                    "version": src["version"],
                    "extract_digest": src.get("extract_digest", ""),
                    "doi": canonical_doi(src.get("doi")) or src.get("doi", ""),
                    "sha256": src["sha256"],
                    "start": src["start"],
                    "end": src["end"],
                    "quote": src["quote"],
                }
            )
    records.sort(key=lambda r: (r["card"], r["ordinal"], r["version"]))
    return _sha256_json(records)


def _fresh_entries_for_destination(destination: str) -> tuple[list[dict], list[dict]]:
    bundles, source_errors = _read_bundles()
    groups = compile_pages(bundles, catalog())
    group = next((g for g in groups if g["page"] == destination), None)
    if group is None:
        return [], source_errors
    entries = []
    stack = []
    for section in group["sections"]:
        stack = stack[: section["depth"]] + [section["label"]]
        for row in section["items"]:
            entry_id = f"stmt:{row['card']}:{row['ordinal']}"
            src = {
                "card": row["card"],
                "ordinal": row["ordinal"],
                "version": row["version"],
                "extract_digest": row.get("extract_digest", ""),
                "doi": row["doi"],
                "canonical_doi": row["canonical_doi"],
                "title": row["title"],
                "sha256": row["sha256"],
                "coverage": row["coverage"],
                "section": row["section"],
                "kind": row["kind"],
                "subject": row["subject"],
                "text": row["text"],
                "quote": row["quote"],
                "start": row["start"],
                "end": row["end"],
                "markers": row.get("markers", []),
                "journal": row.get("journal", ""),
                "pub_date": row.get("pub_date", ""),
                "authors": row.get("authors", []),
                "study_type": row.get("study_type", ""),
                "archive_url": row.get("archive_url", ""),
            }
            entries.append(
                {
                    "id": entry_id,
                    "heading_path": list(stack),
                    "text": row["text"],
                    "kind": row["kind"],
                    "subject": row["subject"],
                    "merged": False,
                    "sources": [src],
                    "original_entries": [],
                }
            )
    return entries, source_errors


def _current_keep_versions(destination: str) -> dict[tuple[int, int], dict]:
    entries, _ = _fresh_entries_for_destination(destination)
    live = {}
    for e in entries:
        src = e["sources"][0]
        live[(src["card"], src["ordinal"])] = src
    return live


def check_staleness(draft_row: dict, destination: str) -> dict:
    """Detect stale article base revision, changed target page, or changed/removed keeps."""
    page_file = _page_path(destination)
    current_page_bytes = page_file.read_bytes()
    current_page_sha = _sha256_bytes(current_page_bytes)
    current_git_head = _content_git_head()
    state = json.loads(draft_row["state"])
    items = state.get("items", [])

    reasons = []
    if draft_row["base_page_sha256"] != current_page_sha:
        reasons.append(
            "Target encyclopedia article has changed since this draft was saved."
        )
    if (
        draft_row["base_revision"]
        and current_git_head != "untracked"
        and draft_row["base_revision"] != current_git_head
    ):
        reasons.append(
            "Content repository HEAD revision changed since this draft was saved."
        )

    live = _current_keep_versions(destination)
    draft_keys = set()
    for entry in items:
        for src in entry["sources"]:
            k = (src["card"], src["ordinal"])
            draft_keys.add(k)
            cur = live.get(k)
            if cur is None:
                reasons.append(
                    f"Statement #{src['card']}:{src['ordinal']} is no longer kept for this destination."
                )
            elif (
                cur["version"] != src["version"]
                or cur["sha256"] != src["sha256"]
                or cur["quote"] != src["quote"]
            ):
                reasons.append(
                    f"Statement #{src['card']}:{src['ordinal']} changed in the review desk (v{src['version']} -> v{cur['version']})."
                )
    new_keeps = sorted(set(live) - draft_keys)
    return {
        "stale": bool(reasons),
        "reasons": reasons,
        "new_keeps_available": len(new_keeps),
        "current_base_revision": current_git_head,
        "current_base_page_sha256": current_page_sha,
        "current_evidence_sha256": _evidence_fingerprint(items),
    }


def _validate_draft_items(items: list[dict], destination: str) -> list[dict]:
    if not isinstance(items, list) or not items:
        raise ValueError("Draft must include at least one composed statement.")
    live = _current_keep_versions(destination)
    cleaned = []
    seen_ids = set()
    for idx, entry in enumerate(items):
        if not isinstance(entry, dict):
            raise TypeError("Invalid draft entry.")
        eid = str(entry.get("id") or f"item-{idx}")
        if eid in seen_ids:
            raise ValueError(f"Duplicate item id: {eid}")
        seen_ids.add(eid)
        hpath = _normalize_heading_path(entry.get("heading_path", []))
        text = " ".join(str(entry.get("text", "")).split())
        if not 5 <= len(text) <= 2000:
            raise ValueError("Composed statement text must be 5 to 2000 characters.")
        kind = entry.get("kind", "Finding")
        if kind not in (
            "Finding",
            "Authors' interpretation",
            "Cited background",
            "Background",
            "Limitation",
        ):
            raise ValueError("Invalid statement kind.")
        subject = " ".join(str(entry.get("subject", "")).split())
        if not 1 <= len(subject) <= 120:
            raise ValueError("Each statement must retain a subject.")
        sources = entry.get("sources")
        if not isinstance(sources, list) or not sources:
            raise ValueError(
                "Every composed statement must preserve at least one verified source."
            )
        verified_sources = []
        for src in sources:
            k = (int(src["card"]), int(src["ordinal"]))
            cur = live.get(k)
            if cur is None:
                # Preserve exact provenance even if later flagged stale; verify mandatory fields.
                for req in ("doi", "sha256", "quote", "start", "end", "version"):
                    if req not in src:
                        raise ValueError(f"Missing source provenance field: {req}")
                verified_sources.append(src)
            else:
                verified_sources.append(
                    cur | {"version": int(src.get("version", cur["version"]))}
                )
        merged = bool(entry.get("merged", len(verified_sources) > 1))
        originals = entry.get("original_entries", [])
        if not isinstance(originals, list):
            originals = []
        cleaned.append(
            {
                "id": eid,
                "heading_path": hpath,
                "text": text,
                "kind": kind,
                "subject": subject,
                "merged": merged,
                "sources": verified_sources,
                "original_entries": originals,
            }
        )
    return cleaned


def _latest_approval(conn, destination: str):
    row = conn.execute(
        "SELECT * FROM article_approvals WHERE destination=? ORDER BY id DESC LIMIT 1",
        (destination,),
    ).fetchone()
    return dict(row) if row else None


def _build_draft_response(
    conn, draft_row: dict, source_errors: list[dict] | None = None
) -> dict:
    destination = draft_row["destination"]
    page_file = _page_path(destination)
    existing_markdown = page_file.read_text(encoding="utf-8-sig")
    state = json.loads(draft_row["state"])
    items = state["items"]
    rendered = render_composition_markdown(existing_markdown, destination, items)
    staleness = check_staleness(draft_row, destination)
    duplicates = find_potential_duplicates(items, existing_markdown)
    history_count = conn.execute(
        "SELECT count(*) FROM composition_history WHERE draft_id=?",
        (draft_row["id"],),
    ).fetchone()[0]
    approval = _latest_approval(conn, destination)
    approval_valid = False
    approval_stale_reasons = []
    if approval and approval["status"] == "approved":
        if approval["draft_version"] != draft_row["version"]:
            approval_stale_reasons.append("Draft edited after approval.")
        if approval["diff_sha256"] != rendered["diff_sha256"]:
            approval_stale_reasons.append(
                "Proposed Markdown diff changed after approval."
            )
        if approval["base_page_sha256"] != staleness["current_base_page_sha256"]:
            approval_stale_reasons.append("Target article changed after approval.")
        if (
            approval["base_revision"]
            and staleness["current_base_revision"] != "untracked"
            and approval["base_revision"] != staleness["current_base_revision"]
        ):
            approval_stale_reasons.append("Content Git HEAD changed after approval.")
        if approval["evidence_sha256"] != staleness["current_evidence_sha256"]:
            approval_stale_reasons.append("Underlying evidence changed after approval.")
        if staleness["stale"]:
            approval_stale_reasons.extend(staleness["reasons"])
        approval_valid = not approval_stale_reasons
    receipts = [
        dict(r)
        for r in conn.execute(
            "SELECT id, approval_id, transport, simulated, status, diff_sha256, base_revision, created "
            "FROM publication_receipts WHERE destination=? ORDER BY id DESC LIMIT 10",
            (destination,),
        )
    ]
    headings = section_text(existing_markdown)
    return {
        "draft_id": draft_row["id"],
        "destination": destination,
        "version": draft_row["version"],
        "base_revision": draft_row["base_revision"],
        "base_page_sha256": draft_row["base_page_sha256"],
        "evidence_sha256": draft_row["evidence_sha256"],
        "items": items,
        "existing_headings": [" › ".join(p) for p in headings],
        "current_page": existing_markdown,
        "rendered": rendered["rendered"],
        "rendered_sha256": rendered["rendered_sha256"],
        "diff": rendered["diff"],
        "diff_sha256": rendered["diff_sha256"],
        "citations": rendered["citations"],
        "validation_errors": rendered["validation_errors"],
        "duplicates": duplicates,
        "staleness": staleness,
        "can_undo": history_count > 1,
        "history_count": history_count,
        "approval": (
            {
                **approval,
                "valid": approval_valid,
                "stale_reasons": approval_stale_reasons,
            }
            if approval
            else None
        ),
        "receipts": receipts,
        "unverified_sources": source_errors or [],
    }


def load_draft(destination: str, *, refresh: bool = False) -> dict:
    """Load an existing composition draft or create one from current verified keeps."""
    page_file = _page_path(destination)
    page_sha = _sha256_bytes(page_file.read_bytes())
    git_head = _content_git_head()
    fresh_items, source_errors = _fresh_entries_for_destination(destination)

    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT * FROM composition_drafts WHERE destination=?", (destination,)
        ).fetchone()
        if row is None:
            if not fresh_items:
                raise ValueError(
                    "No kept statements currently point to this destination."
                )
            state_obj = {"items": fresh_items}
            ev_sha = _evidence_fingerprint(fresh_items)
            now = time.time()
            cur = c.execute(
                "INSERT INTO composition_drafts(destination,version,state,base_revision,base_page_sha256,evidence_sha256,updated) "
                "VALUES(?,1,?,?,?,?,?)",
                (destination, json.dumps(state_obj), git_head, page_sha, ev_sha, now),
            )
            draft_id = cur.lastrowid
            c.execute(
                "INSERT INTO composition_history(draft_id,version,action,state,active_seconds,created) VALUES(?,1,'init',?,0,?)",
                (draft_id, json.dumps(state_obj), now),
            )
            row = c.execute(
                "SELECT * FROM composition_drafts WHERE id=?", (draft_id,)
            ).fetchone()
        elif refresh:
            # Refresh base revision & sync latest statement versions/new keeps without losing manual edits.
            old_state = json.loads(row["state"])
            live = _current_keep_versions(destination)
            refreshed_items = []
            present_keys = set()
            for entry in old_state["items"]:
                kept_sources = []
                for src in entry["sources"]:
                    k = (src["card"], src["ordinal"])
                    if k in live:
                        kept_sources.append(live[k])
                        present_keys.add(k)
                if kept_sources:
                    refreshed_items.append(entry | {"sources": kept_sources})
            for fresh in fresh_items:
                k = (fresh["sources"][0]["card"], fresh["sources"][0]["ordinal"])
                if k not in present_keys:
                    refreshed_items.append(fresh)
            if not refreshed_items:
                raise ValueError("No kept statements remain for this destination.")
            new_ver = row["version"] + 1
            state_obj = {"items": refreshed_items}
            ev_sha = _evidence_fingerprint(refreshed_items)
            now = time.time()
            c.execute(
                "UPDATE composition_drafts SET version=?,state=?,base_revision=?,base_page_sha256=?,evidence_sha256=?,updated=? WHERE id=?",
                (
                    new_ver,
                    json.dumps(state_obj),
                    git_head,
                    page_sha,
                    ev_sha,
                    now,
                    row["id"],
                ),
            )
            c.execute(
                "INSERT INTO composition_history(draft_id,version,action,state,active_seconds,created) VALUES(?,?,'refresh',?,0,?)",
                (row["id"], new_ver, json.dumps(state_obj), now),
            )
            c.execute(
                "UPDATE article_approvals SET status='superseded' WHERE destination=? AND status='approved'",
                (destination,),
            )
            row = c.execute(
                "SELECT * FROM composition_drafts WHERE id=?", (row["id"],)
            ).fetchone()
        return _build_draft_response(c, dict(row), source_errors)


def save_draft(
    destination: str,
    expected_version: int,
    items: list[dict],
    *,
    action: str = "edit",
    seconds: float = 0.0,
) -> dict:
    """Save reordered/moved/edited/merged draft with optimistic locking and undo history."""
    page_file = _page_path(destination)
    page_sha = _sha256_bytes(page_file.read_bytes())
    git_head = _content_git_head()
    cleaned = _validate_draft_items(items, destination)
    ev_sha = _evidence_fingerprint(cleaned)
    state_json = json.dumps({"items": cleaned})
    now = time.time()

    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT * FROM composition_drafts WHERE destination=?", (destination,)
        ).fetchone()
        if row is None:
            raise LookupError("Draft not found")
        if row["version"] != expected_version:
            raise ValueError("Draft was updated concurrently. Reload before saving.")
        new_ver = row["version"] + 1
        c.execute(
            "UPDATE composition_drafts SET version=?,state=?,base_revision=?,base_page_sha256=?,evidence_sha256=?,updated=? WHERE id=?",
            (new_ver, state_json, git_head, page_sha, ev_sha, now, row["id"]),
        )
        c.execute(
            "INSERT INTO composition_history(draft_id,version,action,state,active_seconds,created) VALUES(?,?,?,?,?,?)",
            (row["id"], new_ver, action, state_json, float(seconds), now),
        )
        c.execute(
            "UPDATE article_approvals SET status='superseded' WHERE destination=? AND status='approved'",
            (destination,),
        )
        updated = c.execute(
            "SELECT * FROM composition_drafts WHERE id=?", (row["id"],)
        ).fetchone()
        return _build_draft_response(c, dict(updated))


def merge_draft_items(
    destination: str,
    expected_version: int,
    item_ids: list[str],
    merged_text: str,
    heading_path: list[str] | None = None,
    *,
    confirm_material_differences: bool = False,
    seconds: float = 0.0,
) -> dict:
    """Merge 2+ equivalent statements with explicit editorial confirmation, preserving all sources."""
    if len(item_ids) < 2 or len(set(item_ids)) != len(item_ids):
        raise ValueError("Select at least two distinct statements to merge.")
    with s.db() as c:
        row = c.execute(
            "SELECT * FROM composition_drafts WHERE destination=?", (destination,)
        ).fetchone()
    if row is None:
        raise LookupError("Draft not found")
    if row["version"] != expected_version:
        raise ValueError("Draft was updated concurrently. Reload before merging.")
    items = json.loads(row["state"])["items"]
    by_id = {e["id"]: e for e in items}
    targets = []
    for iid in item_ids:
        if iid not in by_id:
            raise ValueError(f"Unknown statement in draft: {iid}")
        targets.append(by_id[iid])

    compat = check_merge_compatibility(targets)
    if not compat["compatible"] and not confirm_material_differences:
        raise ValueError(
            "Merge blocked due to material differences: " + " ".join(compat["warnings"])
        )

    all_sources = []
    seen_src = set()
    originals = []
    for t in targets:
        if t.get("merged") and t.get("original_entries"):
            originals.extend(t["original_entries"])
        else:
            originals.append(t)
        for src in t["sources"]:
            sk = (src["card"], src["ordinal"])
            if sk not in seen_src:
                seen_src.add(sk)
                all_sources.append(src)

    merged_entry = {
        "id": "merged:" + "+".join(sorted(item_ids))[:80],
        "heading_path": heading_path or list(targets[0]["heading_path"]),
        "text": " ".join(merged_text.split()),
        "kind": targets[0]["kind"],
        "subject": targets[0]["subject"],
        "merged": True,
        "sources": all_sources,
        "original_entries": originals,
    }
    first_idx = min(items.index(t) for t in targets)
    target_set = set(item_ids)
    new_items = [e for e in items if e["id"] not in target_set]
    new_items.insert(first_idx, merged_entry)
    return save_draft(
        destination, expected_version, new_items, action="merge", seconds=seconds
    )


def unmerge_draft_item(
    destination: str, expected_version: int, item_id: str, *, seconds: float = 0.0
) -> dict:
    """Reversibly split a merged statement back into its original contributing entries."""
    with s.db() as c:
        row = c.execute(
            "SELECT * FROM composition_drafts WHERE destination=?", (destination,)
        ).fetchone()
    if row is None:
        raise LookupError("Draft not found")
    if row["version"] != expected_version:
        raise ValueError("Draft was updated concurrently. Reload before unmerging.")
    items = json.loads(row["state"])["items"]
    idx = next((i for i, e in enumerate(items) if e["id"] == item_id), None)
    if idx is None:
        raise LookupError("Merged item not found")
    entry = items[idx]
    if not entry.get("merged"):
        raise ValueError("Statement is not merged.")
    restored = entry.get("original_entries") or [
        {
            "id": f"stmt:{src['card']}:{src['ordinal']}",
            "heading_path": list(entry["heading_path"]),
            "text": src["text"],
            "kind": src["kind"],
            "subject": src["subject"],
            "merged": False,
            "sources": [src],
            "original_entries": [],
        }
        for src in entry["sources"]
    ]
    new_items = items[:idx] + restored + items[idx + 1 :]
    return save_draft(
        destination, expected_version, new_items, action="unmerge", seconds=seconds
    )


def undo_draft(destination: str, expected_version: int) -> dict:
    """Revert the composition draft to its previous recorded history state."""
    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT * FROM composition_drafts WHERE destination=?", (destination,)
        ).fetchone()
        if row is None:
            raise LookupError("Draft not found")
        if row["version"] != expected_version:
            raise ValueError("Draft was updated concurrently. Reload before undoing.")
        hist = c.execute(
            "SELECT id, state FROM composition_history WHERE draft_id=? ORDER BY id DESC LIMIT 2",
            (row["id"],),
        ).fetchall()
        if len(hist) < 2:
            raise ValueError("Nothing to undo.")
        latest_id = hist[0]["id"]
        prev_state = hist[1]["state"]
        prev_items = json.loads(prev_state)["items"]
        ev_sha = _evidence_fingerprint(prev_items)
        new_ver = row["version"] + 1
        now = time.time()
        c.execute("DELETE FROM composition_history WHERE id=?", (latest_id,))
        c.execute(
            "UPDATE composition_drafts SET version=?,state=?,evidence_sha256=?,updated=? WHERE id=?",
            (new_ver, prev_state, ev_sha, now, row["id"]),
        )
        c.execute(
            "UPDATE article_approvals SET status='superseded' WHERE destination=? AND status='approved'",
            (destination,),
        )
        updated = c.execute(
            "SELECT * FROM composition_drafts WHERE id=?", (row["id"],)
        ).fetchone()
        return _build_draft_response(c, dict(updated))


def approve_draft(
    destination: str,
    expected_version: int,
    expected_diff_sha256: str,
    *,
    seconds: float = 0.0,
    note: str = "",
) -> dict:
    """Bind explicit article-level approval to the exact reviewed diff, evidence, and base revision."""
    page_file = _page_path(destination)
    existing_markdown = page_file.read_text(encoding="utf-8-sig")

    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT * FROM composition_drafts WHERE destination=?", (destination,)
        ).fetchone()
        if row is None:
            raise LookupError("Draft not found")
        if row["version"] != expected_version:
            raise ValueError("Draft version changed. Reload and review the diff again.")
        staleness = check_staleness(dict(row), destination)
        if staleness["stale"]:
            raise ValueError(
                "Cannot approve a stale draft: " + " ".join(staleness["reasons"])
            )
        items = json.loads(row["state"])["items"]
        rendered = render_composition_markdown(existing_markdown, destination, items)
        if rendered["validation_errors"]:
            raise ValueError(
                "Rendered Markdown failed validation: "
                + ", ".join(rendered["validation_errors"])
            )
        if not rendered["diff"].strip():
            raise ValueError("Draft produces an empty diff.")
        if rendered["diff_sha256"] != expected_diff_sha256:
            raise ValueError(
                "Reviewed diff hash does not match current rendered diff. Reload before approving."
            )
        now = time.time()
        c.execute(
            "UPDATE article_approvals SET status='superseded' WHERE destination=? AND status='approved'",
            (destination,),
        )
        cur = c.execute(
            "INSERT INTO article_approvals("
            "draft_id,draft_version,destination,base_revision,base_page_sha256,"
            "evidence_sha256,diff_sha256,rendered_sha256,seconds,note,status,created"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,'approved',?)",
            (
                row["id"],
                row["version"],
                destination,
                staleness["current_base_revision"],
                staleness["current_base_page_sha256"],
                staleness["current_evidence_sha256"],
                rendered["diff_sha256"],
                rendered["rendered_sha256"],
                float(seconds),
                note.strip(),
                now,
            ),
        )
        approval_id = cur.lastrowid
        # Record workflow instrumentation event (Priority 5)
        event_key = f"approved:{destination}:{approval_id}:{rendered['diff_sha256']}"
        c.execute(
            "INSERT OR IGNORE INTO workflow_events(event_key,stage,destination,simulated,status,seconds,payload,created) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                event_key,
                "approved_markdown",
                destination,
                0,
                "approved",
                float(seconds),
                json.dumps(
                    {
                        "approval_id": approval_id,
                        "draft_version": row["version"],
                        "diff_sha256": rendered["diff_sha256"],
                        "sources": len(rendered["citations"]),
                    }
                ),
                now,
            ),
        )
        return _build_draft_response(c, dict(row))


def propose_publication(
    destination: str,
    approval_id: int,
    expected_diff_sha256: str,
    *,
    transport: str = "mock",
) -> dict:
    """Prepare one controlled publication proposal per approved article using a mock transport."""
    if transport != "mock":
        raise ValueError(
            "Live publication transport is disabled until separately authorized. Use transport='mock'."
        )
    page_file = _page_path(destination)
    existing_markdown = page_file.read_text(encoding="utf-8-sig")

    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT * FROM composition_drafts WHERE destination=?", (destination,)
        ).fetchone()
        if row is None:
            raise LookupError("Draft not found")
        approval = c.execute(
            "SELECT * FROM article_approvals WHERE id=? AND destination=?",
            (approval_id, destination),
        ).fetchone()
        if approval is None or approval["status"] != "approved":
            raise ValueError(
                "Explicit article approval is required before preparing a publication proposal."
            )
        staleness = check_staleness(dict(row), destination)
        if staleness["stale"]:
            raise ValueError(
                "Approval is stale and blocked from submission: "
                + " ".join(staleness["reasons"])
            )
        if approval["draft_version"] != row["version"]:
            raise ValueError(
                "Draft was edited after approval. Re-approve before submitting."
            )
        if (
            approval["base_page_sha256"] != staleness["current_base_page_sha256"]
            or approval["evidence_sha256"] != staleness["current_evidence_sha256"]
            or (
                approval["base_revision"]
                and staleness["current_base_revision"] != "untracked"
                and approval["base_revision"] != staleness["current_base_revision"]
            )
        ):
            raise ValueError(
                "Article base revision or evidence changed after approval."
            )

        items = json.loads(row["state"])["items"]
        rendered = render_composition_markdown(existing_markdown, destination, items)
        if rendered["validation_errors"]:
            raise ValueError(
                "Validation failed: " + ", ".join(rendered["validation_errors"])
            )
        if (
            rendered["diff_sha256"] != approval["diff_sha256"]
            or rendered["diff_sha256"] != expected_diff_sha256
        ):
            raise ValueError("Rendered diff hash mismatch. Approval blocked.")
        _assert_diff_applies(rendered["diff"])

        # Idempotent check: return existing mock receipt for this exact approval+diff if already created
        existing_receipt = c.execute(
            "SELECT * FROM publication_receipts WHERE approval_id=? AND diff_sha256=? AND transport=?",
            (approval_id, rendered["diff_sha256"], transport),
        ).fetchone()
        if existing_receipt:
            return {
                "receipt_id": existing_receipt["id"],
                "duplicate_suppressed": True,
                "simulated": bool(existing_receipt["simulated"]),
                "published": False,
                "transport": existing_receipt["transport"],
                "status": existing_receipt["status"],
                "destination": destination,
                "base_revision": existing_receipt["base_revision"],
                "diff_sha256": existing_receipt["diff_sha256"],
                "apply_check": "clean",
                "proposal": json.loads(existing_receipt["payload"]),
            }

        now = time.time()
        proposal_payload = {
            "destination": destination,
            "approval_id": approval_id,
            "draft_version": row["version"],
            "base_revision": approval["base_revision"],
            "base_page_sha256": approval["base_page_sha256"],
            "evidence_sha256": approval["evidence_sha256"],
            "diff_sha256": rendered["diff_sha256"],
            "rendered_sha256": rendered["rendered_sha256"],
            "citations": rendered["citations"],
            "contributing_sources": [
                {
                    "card": src["card"],
                    "ordinal": src["ordinal"],
                    "version": src["version"],
                    "doi": src["doi"],
                    "sha256": src["sha256"],
                    "start": src["start"],
                    "end": src["end"],
                    "quote": src["quote"],
                    "coverage": src["coverage"],
                }
                for entry in items
                for src in entry["sources"]
            ],
            "diff": rendered["diff"],
            "simulated": True,
            "published": False,
            "apply_check": "clean",
        }
        cur = c.execute(
            "INSERT INTO publication_receipts("
            "approval_id,destination,transport,simulated,status,diff_sha256,base_revision,payload,created"
            ") VALUES(?,?,?,1,'proposed_simulated',?,?,?,?)",
            (
                approval_id,
                destination,
                transport,
                rendered["diff_sha256"],
                approval["base_revision"],
                json.dumps(proposal_payload),
                now,
            ),
        )
        receipt_id = cur.lastrowid
        event_key = f"proposal:{transport}:{approval_id}:{rendered['diff_sha256']}"
        c.execute(
            "INSERT OR IGNORE INTO workflow_events(event_key,stage,destination,simulated,status,payload,created) "
            "VALUES(?,?,?,1,'proposed_simulated',?,?)",
            (
                event_key,
                "publication_proposal",
                destination,
                json.dumps(
                    {
                        "receipt_id": receipt_id,
                        "approval_id": approval_id,
                        "diff_sha256": rendered["diff_sha256"],
                        "sources": len(rendered["citations"]),
                    }
                ),
                now,
            ),
        )
        return {
            "receipt_id": receipt_id,
            "duplicate_suppressed": False,
            "simulated": True,
            "published": False,
            "transport": transport,
            "status": "proposed_simulated",
            "destination": destination,
            "base_revision": approval["base_revision"],
            "diff_sha256": rendered["diff_sha256"],
            "apply_check": "clean",
            "proposal": proposal_payload,
        }
