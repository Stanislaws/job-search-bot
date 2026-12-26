"""US listings from The Jobs API. The shared sample is for previews only."""
from __future__ import annotations

import os

from ..models import Job
from ..utils import clean_text, parse_dt
from . import SkipSource

BASE = "https://api.thejobsapi.com/v1"


def parse(payload) -> list[Job]:
    jobs = []
    for item in payload["jobs"]:
        locations = [p["label"] for p in item.get("locations") or [] if p.get("label")]
        if item.get("remote"):
            locations = [f"{loc} (Remote)" for loc in locations] or ["Remote (US)"]
        salary = item.get("salary") or {}
        # The digest only displays dollar amounts in these four units.
        if salary.get("currency") != "USD" or salary.get("period") not in ("YEAR", "MONTH", "WEEK", "HOUR"):
            salary = {}
        types = item.get("employment_types") or []
        description = clean_text(item.get("description_text"))
        jobs.append(Job(
            source="The Jobs API",
            source_id=str(item["id"]),
            title=clean_text(item["title"]),
            company=item.get("organization") or "",
            url=item.get("url") or item.get("apply_url") or "",
            locations=locations,
            description=description,
            has_description=bool(description),
            posted_at=parse_dt(item.get("posted_at")),
            pay_min=salary.get("min") or None,
            pay_max=salary.get("max"),
            pay_period=(salary.get("period") or "").lower() or None,
            employment_type="INTERN" if "INTERN" in types else (types[0].replace("_", "") if types else ""),
            is_remote=item.get("remote"),
            country_scoped=True,
        ))
    return jobs


def fetch(session, cfg) -> list[Job]:
    src = cfg["sources"].get("thejobsapi") or {}
    if not src.get("enabled"):
        raise SkipSource("disabled")
    mode = src.get("mode", "sample")
    headers = {}
    if mode == "sample":
        if not cfg.get("_dry_run"):
            raise SkipSource("sample requires --dry-run")
        # Apply the bot's own filters locally, even with narrow search terms.
        url, params = f"{BASE}/demo/jobs", {"limit": 100}
    elif mode == "account":
        key = os.getenv("THEJOBSAPI_KEY", "").strip()
        if not key:
            raise SkipSource("no THEJOBSAPI_KEY secret")
        title = " OR ".join(q.strip() for q in cfg["search"]["queries"] if q.strip())
        if not title:
            raise SkipSource("no search queries")
        url = f"{BASE}/jobs"
        headers["Authorization"] = f"Bearer {key}"
        params = {"country": "US", "title": title, "description": "text", "limit": 50}
    else:
        raise ValueError("thejobsapi.mode must be sample or account")

    jobs = []
    seen = set()
    for _ in range(5):
        response = session.get(url, params=params, headers=headers, timeout=30)
        response.raise_for_status()
        page = response.json()
        jobs.extend(parse(page))
        cursor = page.get("next_cursor")
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
        params = {**params, "cursor": cursor}
        if mode == "account":
            if len(jobs) >= 50:
                break
            params["limit"] = 50 - len(jobs)
        elif len(jobs) >= page.get("sample", {}).get("size", 500):
            break
    return jobs
