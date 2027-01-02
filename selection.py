"""Choose a fresh private section batch without changing alert status."""

import json
import re
from urllib.parse import unquote

import store as s
from placement import catalog, key, wiki_domain


def previous():
    """Include prior private selections, including empty and held cases."""
    with s.db() as c:
        known = {
            r[0].casefold()
            for r in c.execute("SELECT json_extract(doc,'$.doi') FROM extracts")
            if r[0]
        }
        runs = [
            r[0]
            for r in c.execute(
                "SELECT id FROM jobs WHERE json_extract(options,'$.op')='batch'"
            )
        ]
    for jid in runs:
        path = s.STATE / "jobs" / str(jid)
        records = s.read(path / "input.json", [])
        results_file = path / "batch" / "results.jsonl"
        completed_cases = {}
        if results_file.is_file():
            for line in results_file.read_text().splitlines():
                try:
                    item = json.loads(line)
                    completed_cases[item.get("case")] = item.get("outcome")
                except json.JSONDecodeError:
                    continue
        for i, row in enumerate(records):
            done_path = path / "batch" / f"case{i:03}" / "done.json"
            if not done_path.is_file():
                continue
            done_data = s.read(done_path, {})
            outcome = completed_cases.get(i) or done_data.get("outcome")
            # Do not permanently hide a DOI whose extraction succeeded in a partial batch
            # unless it was actually registered in extracts or was a terminal hold/empty outcome.
            if outcome in {"suggestions", "candidate"}:
                continue
            known.add(row["doi"].strip().casefold())
    # Intake snapshots are outside the dashboard database. Read only the
    # established JSON formats, never the content of arbitrary run logs.
    for pattern in ("*/blind.json", "*/input.json"):
        for path in (s.ROOT / "logs").glob(pattern):
            if path.is_symlink() or path.parent.is_symlink():
                continue
            data = s.read(path, [])
            if isinstance(data, dict):
                result = data.get("result")
                data = (
                    result.get("articles", []) if isinstance(result, dict) else [data]
                )
            if isinstance(data, list):
                known.update(
                    row["doi"].strip().casefold()
                    for row in data
                    if isinstance(row, dict) and isinstance(row.get("doi"), str)
                )
    domain_dir = s.CONTENT / wiki_domain()
    if domain_dir.is_dir():
        for page in domain_dir.rglob("*.md"):
            if page.is_symlink() or not page.resolve().is_relative_to(
                s.CONTENT.resolve()
            ):
                continue
            references = unquote(page.read_text()).casefold()
            for doi in re.findall(r"\b10\.\d{4,9}/[-._;()/:a-z0-9]+", references):
                doi = doi.rstrip(".,;:")
                while doi.endswith(")") and doi.count(")") > doi.count("("):
                    doi = doi[:-1]
                known.add(doi)
    return known


def choose(count, *, sections=False):
    known = previous() if sections else set()
    if sections:
        anchors = [
            re.escape(name)
            for name, paths in catalog().items()
            if len(name) >= 4 and len(paths) == 1
        ]
        if not anchors:
            return []
        anchor = re.compile(r"\b(?:" + "|".join(anchors) + r")\b")
    selected = []
    with s.db(True) as c:
        sibling_clause = (
            " AND (paper_key IS NULL OR paper_key='' OR NOT EXISTS ("
            "SELECT 1 FROM articles s WHERE s.paper_key=articles.paper_key AND s.processed_at IS NOT NULL))"
            if s._alerts_has_paper_key(c)
            else ""
        )
        rows = c.execute(f"""
        SELECT title,url,doi FROM (
           SELECT title,url,trim(doi) AS doi,score,received_at,
              row_number() OVER(PARTITION BY lower(trim(doi))
              ORDER BY score DESC,received_at DESC,article_key) AS position
           FROM articles WHERE status='selected' AND processed_at IS NULL{sibling_clause}
             AND trim(doi)<>'' AND url LIKE 'https://%'
        ) WHERE position=1 ORDER BY score DESC,received_at DESC,doi""")
        for row in rows:
            if sections and (
                row["doi"].casefold() in known
                or not anchor.search(key(row["title"] or ""))
            ):
                continue
            selected.append(dict(row))
            if len(selected) == count:
                break
    return selected
