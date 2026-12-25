"""Reconcile extraction with printed structure before showing a private review."""

import re
from difflib import SequenceMatcher


def numbered_sections(text):
    """Only use section counts when every printed number and the totals agree."""
    total = re.search(r"\b(?:paper contains|there are)\s+(\d+)\s+questions", text, re.I)
    sections = re.findall(
        r"Section\s+[A-Z]\s+consists of\s+(\d+)\s+(?:case study-based\s+)?questions\s+of\s+(\d+)\s+marks?\s+each",
        text, re.I,
    )
    if not total or not sections or sum(int(count) for count, _ in sections) != int(total[1]):
        return []
    marks = [int(value) for count, value in sections for _ in range(int(count))]
    if len(marks) > 100 or not all(1 <= n <= 10 for n in marks):
        return []
    start = re.search(r"Section\s+A\s+consists of", text, re.I)
    if not start:
        return []
    cursor = start.end()
    matches = []
    for number in range(1, len(marks) + 1):
        match = re.search(rf"(?m)^[ \t]*{number}[.)](?=\s|\()", text[cursor:])
        if not match:
            return []
        position = cursor + match.start()
        cursor += match.end()
        matches.append(position)
    results = []
    for i, position in enumerate(matches):
        raw = text[position:matches[i + 1] if i + 1 < len(matches) else None]
        raw = re.split(r"\*Please note|\(Section\s*[–-]", raw, maxsplit=1, flags=re.I)[0]
        raw = re.sub(r"\[PDF PAGE \d+\]", "", raw)
        page = re.findall(r"\[PDF PAGE (\d+)\]", text[:position])
        results.append({"text": raw.strip(), "source_page": int(page[-1]) if page else None, "marks": marks[i]})
    return results


def reconcile_paper(text, drafts):
    """Keep OR alternatives together and require review when a choice is ambiguous."""
    printed = numbered_sections(text)
    if not printed:
        return drafts
    candidates = list(drafts)
    rows = []
    for i, official in enumerate(printed):
        source = official["text"]
        normalized = " ".join(source.split()).casefold()
        def similarity(item):
            draft = " ".join(str(item.get("text") or "").split()).casefold()
            return SequenceMatcher(None, normalized[:220], draft[:220]).ratio()

        best = max(candidates, key=similarity, default=None)
        confident = best is not None and similarity(best) >= 0.39
        if confident:
            candidates.remove(best)
            row = dict(best)
        else:
            row = {"text": source, "type": "short", "options": [], "chapter_id": "", "answer": ""}
        has_choices = bool(re.search(r"(?m)^\s*OR\s*$", source))
        if has_choices or not confident:
            row.update(text=source, type="case" if row.get("type") == "case" else "short", options=[], answer="", explanation="")
        if not confident:
            row["chapter_id"] = ""
        row.update(source_number=i + 1, source_page=official["source_page"], marks=official["marks"])
        row["needs_review"] = has_choices or not confident or not row.get("chapter_id")
        if re.search(r"\b(?:in figure|picture|given below|shown by the points|following distribution|following data)\b", source, re.I):
            row["requires_figure"] = True
        rows.append(row)
    return rows


def prepare_for_review(drafts, pages):
    for item in drafts:
        if not isinstance(item, dict):
            continue
        if pages == 1:
            item["source_page"] = 1
        if item.get("type") == "mcq":
            options = item.get("options") or []
            if not isinstance(options, list) or any(not isinstance(o, str) or not o.strip() for o in options):
                options = []
            if len(options) < 2 or len(options) != len(set(options)):
                item.update(needs_review=True, confidence=0, answer="", answer_source="not_provided")
                # Preserve the student's original question and show missing options explicitly.
                if len(options) < 2:
                    item.update(type="short", options=[])
        if item.get("needs_review"):
            item["confidence"] = 0
    return drafts


def suggest_chapters(review, syllabus, subject):
    """Offer editable hints where extraction omitted a chapter, preserving user tags."""
    if syllabus.slug != "cbse-10-2026-27" or subject["id"] != "mathematics":
        return review
    patterns = {
        "real-numbers": r"\b(?:hcf|lcm|prime factors?|irrational|natural number)\b",
        "polynomials": r"\b(?:polynomial|zeroes of)\b",
        "quadratic-equations": r"\bquadratic equation\b",
        "arithmetic-progressions": r"\b(?:a\.?p\.?|arithmetic progression|common difference)\b",
        "coordinate-geometry": r"\b(?:[xy]-axis|coordinates?|vertices)\b",
        "triangles": r"\btriangles?\b|∆",
        "circles": r"\b(?:circumscribe|tangent)\b",
        "introduction-to-trigonometry": r"\b(?:sin|cos|tan|sec|cosec|cot)(?=[a-z0-9θ\s])",
        "areas-related-to-circles": r"\b(?:sector|arc of length)\b",
        "surface-areas-and-volumes": r"\b(?:volume|cone|cylinder|sphere)\b",
        "statistics": r"\b(?:median|mode|frequency distribution)\b",
        "probability": r"\bprobability\b",
    }
    import unicodedata
    chapters = {c["id"] for c in subject["chapters"]}
    result = []
    for item in review:
        if item.get("chapter_id"):
            result.append(item)
            continue
        text = unicodedata.normalize("NFKC", item["text"])
        matches = [key for key, pattern in patterns.items()
                   if key in chapters and re.search(pattern, text, re.I)]
        if len(matches) == 1:
            item = dict(item, chapter_id=matches[0], confidence=0, needs_review=True)
        result.append(item)
    return result
