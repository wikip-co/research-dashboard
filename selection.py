"""Choose a fresh private section batch without changing alert status."""

import re

import store as s
from placement import catalog, key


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
                "SELECT id FROM jobs WHERE json_extract(options,'$.sections')=1"
            )
        ]
    for jid in runs:
        path = s.STATE / "jobs" / str(jid)
        records = s.read(path / "input.json", [])
        for i, row in enumerate(records):
            if (path / "batch" / f"case{i:03}" / "done.json").is_file():
                known.add(row["doi"].strip().casefold())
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
        rows = c.execute("""
        SELECT title,url,doi FROM (
           SELECT title,url,trim(doi) AS doi,score,received_at,
              row_number() OVER(PARTITION BY lower(trim(doi))
              ORDER BY score DESC,received_at DESC,article_key) AS position
           FROM articles WHERE status='selected' AND processed_at IS NULL
             AND trim(doi)<>'' AND url LIKE 'https://%'
        ) WHERE position=1 ORDER BY score DESC,received_at DESC,doi""")
        for row in rows:
            if sections and (
                row["doi"].casefold() in known or not anchor.search(key(row["title"]))
            ):
                continue
            selected.append(dict(row))
            if len(selected) == count:
                break
    return selected
