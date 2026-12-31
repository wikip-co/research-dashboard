"""Conservative page lookup and editorial cues for private statement review."""

import re
import unicodedata
from collections import defaultdict

import yaml

import store as s


def key(value):
    name = unicodedata.normalize("NFC", value.casefold())
    name = re.sub(r"[\s‐‑–-]+", " ", name).strip()
    return re.sub(r"^what (are|is) ", "", name).rstrip("?")


def names(path):
    yield path.stem
    with path.open(encoding="utf-8-sig") as f:
        if f.readline().strip() != "---":
            return
        header = []
        for line in f:
            if line.strip() == "---":
                break
            header.append(line)
            if len(header) > 500:
                return
        else:
            return
        lead = f.read(512).lstrip()
    try:
        meta = yaml.safe_load("".join(header))
    except yaml.YAMLError:
        return
    if not isinstance(meta, dict):
        return
    for field in ("title", "aliases", "synonyms"):
        values = meta.get(field, [])
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, str) and value.strip():
                yield value
                if (
                    field == "title"
                    and (
                        definition := re.match(
                            r"\*\*([^*\n]+)\*\* +\(([A-Z]{2,10})\)", lead
                        )
                    )
                    and key(definition[1]) == key(value)
                ):
                    yield definition[2]
                if field == "title" and (
                    match := re.fullmatch(r"(.+?)\s+\(([A-Z]{2,10})\)", value)
                ):
                    yield from match.groups()


def catalog():
    pages = defaultdict(set)
    for path in (s.CONTENT / "Natural Healing").rglob("*.md"):
        if path.is_symlink() or not path.resolve().is_relative_to(s.CONTENT.resolve()):
            continue
        for name in names(path):
            if k := key(name):
                pages[k].add(str(path.relative_to(s.CONTENT)))
    return {name: sorted(paths) for name, paths in pages.items()}


# A cue asks for another look. An editor can have good reasons to omit a detail.
CUES = {
    "rat model": r"\brats?\b",
    "mouse model": r"\b(?:mice|mouse|murine)\b",
    "cell experiment": r"\b(?:in vitro|cell lines?|cultured cells?)\b",
    "uncertainty": r"\b(?:may|might|could|potential(?:ly)?|suggest(?:ed|s)?)\b",
    "negative result": r"\b(?:not|no|neither|non[- ]?significant(?:ly)?)\b",
}


def subject_cue(subject):
    if re.search(
        r"\b(?:disease|syndrome|carcinoma|cancer|\w+itis|tumou?r|disorder|inflammation|starvation)s?$",
        subject,
        re.IGNORECASE,
    ):
        return "Check whether the subject describes a condition. Use the natural item for page placement."
    if re.search(
        r"\b(?:genotype|polymorphism|biomarker|nanoparticle|nanocarrier|nanohybrid|(?:quantum|carbon) dot|mesoporous material)s?\b",
        subject,
        re.IGNORECASE,
    ):
        return "Check whether the subject is a genetic marker or engineered material. Identify the natural item before placement."
    return None


def placement(pages, subject, original, text):
    matches = pages.get(key(subject), [])
    page = matches[0] if len(matches) == 1 else None
    parents = []
    if page:
        for category in reversed(page.split("/")[1:-1]):
            related = pages.get(key(category), [])
            if len(related) == 1 and related[0] != page and related[0] not in parents:
                parents.append(related[0])
    return {
        "page": page,
        "review_subject": not matches and bool(subject_cue(subject)),
        "ambiguous": matches if len(matches) > 1 else [],
        "parents": parents,
        "check_edit": [
            cue
            for cue, pattern in CUES.items()
            if re.search(pattern, original, re.IGNORECASE)
            and not re.search(pattern, text, re.IGNORECASE)
        ],
    }


def review_checks(subject, text, quote, edit_cues):
    """Surface scope risks independently from keep/skip and placement."""
    checks = []
    omitted = [
        label
        for label, pattern in CUES.items()
        if label not in edit_cues
        and re.search(pattern, quote, re.IGNORECASE)
        and not re.search(pattern, text, re.IGNORECASE)
    ]
    if omitted:
        checks.append("Compare with the quotation for " + ", ".join(omitted) + ".")
    if re.search(
        r"\b(?:safe|proven|highly effective|unequivocal\w*|cures?|guarantee\w*|without side effects)\b",
        text,
        re.IGNORECASE,
    ):
        checks.append(
            "Check the scope of this safety or efficacy claim. Keep the population and conditions explicit."
        )
    if cue := subject_cue(subject):
        checks.append(cue)
    if re.search(
        r"\b(?:these|those|such|this|they|it|its|their)\b", quote, re.IGNORECASE
    ) and not re.search(r"(?<!\w)" + re.escape(key(subject)) + r"(?!\w)", key(quote)):
        checks.append(
            "The quotation may depend on earlier text. Check the surrounding passage for the named subject."
        )
    return checks
