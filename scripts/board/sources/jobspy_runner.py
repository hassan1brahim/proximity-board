"""Run JobSpy searches and print one JSON array of postings.

Executed by the separate JobSpy interpreter (Python 3.10+ with pandas), never
imported by the board, which stays standard-library only on /usr/bin/python3.
Reads {"queries": [...], "sites": [...], "hours_old": N, "results": N} on stdin.
"""

import json
import sys

from jobspy import scrape_jobs


def main() -> int:
    spec = json.load(sys.stdin)
    out, errors = [], []
    for query in spec["queries"]:
        try:
            frame = scrape_jobs(
                site_name=spec["sites"], search_term=query["term"], location=query["location"],
                results_wanted=spec.get("results", 50), hours_old=spec.get("hours_old", 72),
                country_indeed="USA", description_format="markdown", distance=query.get("distance", 50),
            )
        except Exception as exc:  # noqa: BLE001 - one query must not end the sweep
            errors.append(f"{query['term']} @ {query['location']}: {exc}"[:200])
            continue
        frame = frame.astype(object).where(frame.notna(), None)
        for row in frame.to_dict("records"):
            posted = row.get("date_posted")
            out.append({
                "site": row.get("site"), "company": row.get("company"), "title": row.get("title"),
                "location": row.get("location"), "url": row.get("job_url"),
                "direct": row.get("job_url_direct"), "posted": str(posted) if posted else None,
                "remote": bool(row.get("is_remote")), "description": row.get("description"),
            })
    json.dump({"rows": out, "errors": errors}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
