"""Public employer boards. Only configured board identifiers are queried."""
import html
import re

GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards"
LEVER = "https://api.lever.co/v0/postings"
GREENHOUSE_BOARDS = {
    "stripe": "stripe", "self financial": "selffinancial",
    "sustainment": "sustainment", "miq": "miqdigital",
}
LEVER_BOARDS = {"paytm": "paytm", "fam": "fampay", "fampay": "fampay"}


def plain(raw):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())


def greenhouse_location(name):
    # Greenhouse often omits country. Accept only explicitly mapped locations.
    city, _, region = name.casefold().partition(",")
    region = region.strip()
    if city in ("bangalore", "bengaluru") and region in (
        "", "karnataka", "india", "karnataka, india"
    ):
        return {"city": city, "country": "in"}
    if city == "austin" and region in ("", "tx", "texas", "texas, united states", "tx, usa"):
        return {"city": city, "country": "us"}
    return {"city": "", "country": ""}


def greenhouse_jobs(client, board):
    url = f"{GREENHOUSE}/{board}/jobs"
    page = client.get(url).raise_for_status().json()
    if page["meta"]["total"] != len(page["jobs"]):
        return []
    return [dict(name=j["title"], id=str(j["id"]), location=greenhouse_location(j["location"]["name"]))
            for j in page["jobs"]]


def greenhouse_detail(detail, board, job_id):
    if not job_id.isdigit():
        return None
    url = f"{GREENHOUSE}/{board}/jobs/{job_id}"
    job = detail(url)
    if str(job["id"]) != job_id:
        return None
    return dict(url=url, name=job["title"], location=greenhouse_location(job["location"]["name"]),
                description=plain(html.unescape(job["content"])), qualifications="")


def lever_jobs(client, board):
    jobs = []
    for offset in range(0, 500, 100):
        page = client.get(f"{LEVER}/{board}", params={
            "mode": "json", "skip": offset, "limit": 100,
        }).raise_for_status().json()
        for job in page:
            city = job["categories"]["location"].split(",")[0].strip()
            location = dict(city=city, country=job.get("country") or "")
            jobs.append(dict(name=job["text"], id=job["id"], location=location, raw=job))
        if len(page) < 100:
            return jobs
    return []


def lever_detail(board, candidate):
    job = candidate["raw"]
    if not re.fullmatch(r"[a-f0-9-]{36}", job["id"]):
        return None
    body = [job.get("descriptionPlain") or ""]
    qualifications = []
    for item in job.get("lists") or []:
        heading = item["text"]
        target = qualifications if re.search(
            "qualifications|requirements|skills|experience|must have", heading, re.I
        ) else body
        target.extend([heading, plain(item["content"])])
    body.append(job.get("additionalPlain") or "")
    return dict(url=f"{LEVER}/{board}/{job['id']}?mode=json", name=candidate["name"],
                location=candidate["location"], description=" ".join(body).strip(),
                qualifications=" ".join(qualifications))
