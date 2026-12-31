"""Opt-in, local import of verified section runs. No article cards or publication."""

import argparse
import json
import os
from pathlib import Path

import store as s


def source(folder):
    from controller import Hold, check_source, normalized

    packet = s.read(folder / "packet.json")
    receipt = s.read(folder / "verify.json", {})
    if not packet or not receipt.get("ok"):
        raise ValueError("Missing verified sample")
    try:
        check_source(packet)
    except Hold as error:
        raise ValueError("Source needs review") from error
    result = receipt.get("result", {})
    if (
        not packet.get("doi")
        or not packet.get("archive_sha256")
        or result.get("sha256") != packet["archive_sha256"]
        or result.get("coverage") not in ("abstract", "full")
        or result["coverage"] != packet["coverage"]
        or not (folder / "article.txt").is_file()
        or normalized((folder / "article.txt").read_text()) != packet["body_markdown"]
    ):
        raise ValueError("Unverified sample or changed source")
    return {
        "digest": s.desk.digest(folder),
        "title": packet["title"],
        "coverage": packet["coverage"],
    }


def lookup(cid):
    with s.db() as c:
        row = c.execute("SELECT path FROM samples WHERE id=?", (-cid,)).fetchone()
    if not row:
        raise LookupError
    folder = Path(row["path"])
    return folder, source(folder)


def register(folder):
    from extracts import validate

    folder = folder.resolve(strict=True)
    info = source(folder)
    doc = s.read(folder / "suggestions.json")
    if not doc or not doc.get("items"):
        raise ValueError("No suggestions")
    validate(folder, info, doc)
    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT id FROM samples WHERE path=?", (str(folder),)
        ).fetchone()
        if row:
            saved = c.execute(
                "SELECT doc FROM extracts WHERE card=?", (-row["id"],)
            ).fetchone()
            if not saved or json.loads(saved["doc"]) != doc:
                raise ValueError("Changed suggestions require a separate folder")
            return -row["id"]
        # Negative IDs keep sample edits outside the article review namespace.
        cid = -c.execute(
            "INSERT INTO samples(path,title,coverage) VALUES(?,?,?)",
            (str(folder), info["title"], info["coverage"]),
        ).lastrowid
        c.execute("INSERT INTO extracts(card,doc) VALUES(?,?)", (cid, json.dumps(doc)))
        return cid


def listing():
    with s.db() as c:
        return [
            dict(r)
            for r in c.execute("""
        WITH votes AS (
          SELECT card,ordinal,json_extract(data,'$.choice') AS choice,
          row_number() OVER (PARTITION BY card,ordinal ORDER BY id DESC) AS seq
          FROM statement_edits WHERE card<0)
        SELECT -s.id AS id,s.title,s.coverage,json_array_length(e.doc,'$.items') AS total,
               (SELECT count(*) FROM votes v WHERE v.card=e.card AND v.seq=1
                  AND v.choice IN ('keep','skip')) AS reviewed
        FROM samples s JOIN extracts e ON e.card=-s.id ORDER BY s.id""")
        ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    os.umask(0o077)
    for folder in parser.parse_args().folders:
        print(f"#review/statements/{register(folder)}")
