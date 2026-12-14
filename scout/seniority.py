"""Keep explicit software job grades separate from employer-specific seniority labels."""
import re

_ROMAN = ("I", "II", "III", "IV", "V", "VI")
_GRADE = re.compile(
    r"\b(?:sde|swe|software(?: development)? engineer|software developer)"
    r"[\s–—-]*(?:level[\s–—-]*)?(?P<grade>[1-6]|vi|iv|v|iii|ii|i)\b(?!\s*(?:\+|[-–]\s*\d|years?\b|yrs?\b))",
    re.I,
)


def grades(text):
    result = set()
    for match in _GRADE.finditer(text):
        grade = match["grade"].upper()
        result.add(int(grade) if grade.isdigit() else _ROMAN.index(grade) + 1)
    return result


def requested_grade(original, history=()):
    for text in reversed([original, *(item["answer"] for item in history)]):
        found = grades(text)
        if found:
            return next(iter(found)) if len(found) == 1 else None
        if re.search(r"\b(?:any level|all levels|no level|junior|senior|mid[- ]level|staff|principal)\b", text, re.I):
            return None
    return None


def canonical_role(role, grade):
    # Keep specializations such as backend or mobile when normalizing the title.
    if grades(role):
        return _GRADE.sub(grade_label(grade), role, count=1)
    return re.sub(r"\b(?:software(?: development)? engineer|software developer|sde|swe|engineer)\b",
                  grade_label(grade), role, count=1, flags=re.I)


def grade_label(grade):
    return f"Software Engineer {_ROMAN[grade - 1]}"


def grade_conflict(grade, title):
    found = grades(title)
    if found:
        return grade not in found
    if grade <= 3 and re.search(r"\b(?:director|principal|staff|manager|lead)\b", title, re.I):
        return True
    return bool(grade >= 3 and re.search(r"\b(?:intern(?:ship)?|junior|jr|entry[- ]level|graduate trainee)\b",
                                          title, re.I))
