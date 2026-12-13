"""Group reposts against the first ad in each group, without chaining fuzzy matches."""
import re
from collections import defaultdict
from difflib import SequenceMatcher
from unicodedata import normalize

from rapidfuzz.fuzz import ratio


def words(text: str) -> str:
    return " ".join(re.findall(r"[\w+#]+", normalize("NFKC", text).casefold()))


def title_key(title: str) -> str:
    levels = {"ii": "2", "iii": "3", "iv": "4"}
    return " ".join(levels.get(token, token) for token in words(title).split())


def employer(name: str) -> str:
    return re.sub(r"(?: (?:inc|llc|ltd|limited|pvt|private|corp|corporation))+$", "", words(name))


def place_matches(left: dict, right: dict) -> bool:
    def parts(location):
        return [words(part).replace("bengaluru", "bangalore") for part in location.split(",")]

    a, b = parts(left["location"]), parts(right["location"])
    if not a[0] or not b[0]:
        return False
    # Allow a neighbourhood followed by the other ad's city, but never
    # merge two cities just because they share a county or state.
    if (left.get("provider") or right.get("provider")) and a[0] == b[0]:
        return left["id"].split("/")[0] == right["id"].split("/")[0]
    if a == b or a[0] in b[1:2] or b[0] in a[1:2]:
        return True
    if len(a) < 2 or a[1:] != b[1:]:
        return False
    # Geocoded suburbs can disagree even when both ads explicitly name one city.
    def stated_city(ad):
        match = re.search(r"\blocation:\s*([^,;\n(]+)", ad["description"], re.I)
        return words(match[1]) if match else ""

    city = stated_city(left)
    return city in (a[0], b[0]) and city == stated_city(right)


def references(text: str) -> set[str]:
    pattern = (
        r"\b(?:req(?:uisition)?|job|posting)[\s-]*(?:id|number|no\.?|#)\s*[:#-]?\s*([\w.-]*\d[\w.-]*)"
        r"|(?<=\()(\d{2,}\.\d{4,})(?=\))"
    )
    return {match[1] or match[2] for match in re.finditer(pattern, text.casefold())}


def same_ad(left: dict, right: dict) -> bool:
    a, b = left["description"], right["description"]
    if not a.strip() or not b.strip() or not place_matches(left, right):
        return False
    company, other = employer(left["company"]), employer(right["company"])
    if not company or not other or references(a) != references(b):
        return False
    if not left.get("salary_is_predicted") and not right.get("salary_is_predicted"):
        for field in ("salary_min", "salary_max"):
            if left.get(field) is not None and right.get(field) is not None and left[field] != right[field]:
                return False
    x, y = words(a), words(b)
    if not x or not y:
        return False
    if company == other and x == y:
        return True
    if min(len(x), len(y)) < 160:
        return False
    # An aggregator excerpt can be much shorter than the original listing.
    if company == other and bool(left.get("provider")) != bool(right.get("provider")):
        full, excerpt = (x, y) if left.get("provider") else (y, x)
        prefix = excerpt.removeprefix("job description ").split()[:-1]
        if len(prefix) >= 50 and full.split()[:len(prefix)] == prefix:
            return True
    similarity = ratio(x, y)
    if company == other:
        return similarity >= 94
    # Syndicated postings sometimes list the publisher as employer.
    if x == y and len(x) >= 300 and x.startswith((company + " ", other + " ")):
        return True
    if company.removesuffix(" ai") != other.removesuffix(" ai") or similarity < 85:
        return False
    # A brand suffix alone is weak evidence. Require a long identical passage.
    return SequenceMatcher(None, x, y, autojunk=False).find_longest_match().size >= 250


def unique(rows: list[dict]) -> list[dict]:
    seen = set()
    groups = defaultdict(list)
    result = []
    for row in rows:
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        key = title_key(row["title"])
        group = groups[key]
        match = next((ad for ad in group if key and same_ad(ad, row)), None)
        copies = list(row.get("duplicates", []))
        if match is None:
            primary = {**row, "duplicates": copies}
            group.append(primary)
            result.append(primary)
        else:
            match["duplicates"].append({"id": row["id"], "url": row.get("url", "")})
            match["duplicates"].extend(copies)
        seen.update(copy["id"] for copy in copies)
    return result
