from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.board.filters import BoardConfig, classify, keep_job
from scripts.board.scoring import freshness_score, location_score, score_job
from scripts.board.resume_downloads import sync_ready_resumes
from scripts.board.render import render
from scripts.board.sources.ats import _plain, _timestamp, discover_boards
from scripts.board.sources.linkedin import _parse_cards
from scripts.board.sources.vansh import REPOS as VANSH_REPOS
from scripts.board.sources.yc import _payload as parse_yc_payload, fetch as fetch_yc
from scripts.board.sources.weworkremotely import fetch as fetch_wwr
from scripts.board.sources import wellfound as wellfound_source
from scripts.board.store import (Job, applied_at_map, classify_run, connect, dedupe_key,
                                 delete_recruiter, request_resume, resume_requests,
                                 latest_runs, mark_inactive_missing_ats, mark_seen, record_run,
                                 recruiters_for, retire_filtered, save_artifacts, save_recruiter,
                                 set_saved, set_status,
                                 sources_for, upsert)


from scripts.board import health as board_health

_HEALTH_DIR = tempfile.mkdtemp()


def setUpModule():
    # Sources record board health on every fetch: keep tests off the real ledger and notifications.
    board_health.HEALTH_PATH = Path(_HEALTH_DIR) / "board_health.json"
    board_health.REPORT_PATH = Path(_HEALTH_DIR) / "board-health.md"
    board_health.NOTIFY = lambda *a: True
    # Rank NJ and NY first, so geo-dependent assertions do not depend on a private board.json.
    from scripts.board import geo
    geo.PRIMARY_STATE, geo.SECONDARY_STATE = "NJ", "NY"



class ScoringTests(unittest.TestCase):
    def test_freshness_decays(self):
        now = 2_000_000_000
        self.assertGreater(freshness_score(now - 900, now, now), freshness_score(now - 86400 * 4, now, now))

    def test_unknown_posting_date_is_not_treated_as_fresh(self):
        self.assertEqual(freshness_score(None, 2_000_000_000, 2_000_000_000), 20)

    def test_location_order(self):
        self.assertGreater(location_score(0, 10, "Primary City, CA"), location_score(1, 31, "Secondary City, WA"))
        self.assertGreater(location_score(1, 31, "Secondary City, WA"), location_score(2, None, "Remote (US)"))
        self.assertGreater(location_score(2, None, "Remote (US)"), location_score(4, None, "Toronto"))

    def test_explainable_score(self):
        now = 2_000_000_000
        result = score_job({
            "title": "Backend Software Engineer Intern", "company": "Example",
            "url": "https://jobs.lever.co/example/123", "tier": 1,
            "distance_mi": 31, "place_label": "New York, NY",
            "date_posted": now - 1200, "first_seen": now - 1200,
            "description": "Build Python APIs on AWS with PostgreSQL.",
            "ats_vendor": "lever", "sponsorship": None,
        }, now=now)
        self.assertGreaterEqual(result.priority, 90)
        self.assertTrue(any("Skills" in reason for reason in result.reasons))


class YCombinatorSourceTests(unittest.TestCase):
    PAGE = """<html><body><div data-page="{&quot;props&quot;:{&quot;season&quot;:&quot;N/A&quot;,&quot;jobPostings&quot;:[{&quot;id&quot;:42,&quot;title&quot;:&quot;Software Engineer Intern&quot;,&quot;url&quot;:&quot;/companies/acme/jobs/abc-intern&quot;,&quot;location&quot;:&quot;New York, NY, US&quot;,&quot;prettyRole&quot;:&quot;Engineering&quot;,&quot;companyName&quot;:&quot;Acme&quot;,&quot;visa&quot;:&quot;US citizen/visa only&quot;}]}}"></div></body></html>"""

    def test_parses_public_data_page(self):
        props = parse_yc_payload(self.PAGE)
        self.assertEqual(props["jobPostings"][0]["companyName"], "Acme")

    def test_successful_fetch_returns_jobs(self):
        with patch("scripts.board.sources.yc._get", return_value=self.PAGE):
            result = fetch_yc(BoardConfig())
        self.assertTrue(result.ok)
        self.assertEqual(result.fetched, 1)
        self.assertEqual(len(result.jobs), 1)
        self.assertEqual(result.jobs[0].source, "yc")

    def test_missing_payload_is_reported_blocked(self):
        with patch("scripts.board.sources.yc._get", return_value="<html></html>"):
            result = fetch_yc(BoardConfig())
        self.assertFalse(result.ok)
        self.assertIn("payload missing", result.note)

    def test_zero_upstream_rows_is_reported_blocked(self):
        page = '<div data-page="{&quot;props&quot;:{&quot;jobPostings&quot;:[]}}"></div>'
        with patch("scripts.board.sources.yc._get", return_value=page):
            result = fetch_yc(BoardConfig())
        self.assertFalse(result.ok)
        self.assertIn("zero postings", result.note)


class WeWorkRemotelySourceTests(unittest.TestCase):
    FEED = """<rss><channel><title>WWR</title>
<item><title>Ritual: Software Engineer Intern</title><region>Anywhere in the World</region>
<category>Full-Stack Programming</category><guid>https://weworkremotely.com/remote-jobs/ritual-swe-intern</guid>
<pubDate>Tue, 24 Nov 2026 18:32:09 +0000</pubDate><description>&lt;p&gt;Build things&lt;/p&gt;</description></item>
<item><title>Acme: Backend Engineer Intern</title><region>Europe Only</region>
<category>Back-End Programming</category><guid>https://weworkremotely.com/remote-jobs/acme-intern</guid>
<pubDate>Tue, 24 Nov 2026 18:32:09 +0000</pubDate><description>x</description></item>
<item><title>Coinbase: Internal Audit Senior Associate</title><region>Anywhere in the World</region>
<category>Full-Stack Programming</category><guid>https://weworkremotely.com/remote-jobs/coinbase-audit</guid>
<pubDate>Tue, 24 Nov 2026 18:32:09 +0000</pubDate><description>x</description></item>
</channel></rss>"""

    def test_keeps_interns_and_maps_region_to_tier(self):
        with patch("scripts.board.sources.weworkremotely._get", return_value=self.FEED):
            result = fetch_wwr(BoardConfig())
        self.assertTrue(result.ok)
        self.assertEqual(result.fetched, 3)  # same items in every feed dedupe by guid
        jobs = {job.company: job for job in result.jobs}
        self.assertEqual(set(jobs), {"Ritual", "Acme"})
        self.assertEqual(jobs["Ritual"].title, "Software Engineer Intern")
        self.assertEqual(jobs["Ritual"].tier, 2)
        self.assertEqual(jobs["Acme"].tier, 4)
        self.assertEqual(jobs["Ritual"].description, "Build things")

    def test_empty_feeds_are_reported_blocked(self):
        with patch("scripts.board.sources.weworkremotely._get", return_value="<rss></rss>"):
            result = fetch_wwr(BoardConfig())
        self.assertFalse(result.ok)
        self.assertIn("zero items", result.note)


class WellfoundSourceTests(unittest.TestCase):
    STATE = {
        "StartupResult:1": {"name": "Acme", "highlightedJobListings": [
            {"__ref": "JobListingSearchResult:10"}, {"__ref": "JobListingSearchResult:11"},
            {"__ref": "JobListingSearchResult:12"}]},
        "JobListingSearchResult:10": {"id": "10", "slug": "swe-intern", "title": "Software Engineer Intern",
                                      "jobType": "internship", "locationNames": ["New York"], "remote": False,
                                      "liveStartAt": 1795000000},
        "JobListingSearchResult:11": {"id": "11", "slug": "platform", "title": "Backend Engineer",
                                      "jobType": "internship", "locationNames": [], "remote": True},
        "JobListingSearchResult:12": {"id": "12", "slug": "senior", "title": "Senior Software Engineer",
                                      "jobType": "full-time", "locationNames": ["New York"]},
    }

    def page(self, state):
        data = json.dumps({"props": {"pageProps": {"apolloState": {"data": state}}}})
        return f'<script id="__NEXT_DATA__" type="application/json">{data}</script>"pageCount":1'

    def test_keeps_internships_from_cached_role_pages(self):
        with patch.object(wellfound_source, "_get", return_value=self.page(self.STATE)):
            result = wellfound_source.fetch(BoardConfig(), sleep=lambda _: None)
        self.assertTrue(result.ok)
        self.assertEqual(result.fetched, 3)  # roles repeat the same listings; deduped by id
        jobs = {job.title: job for job in result.jobs}
        self.assertEqual(set(jobs), {"Software Engineer Intern", "Backend Engineer"})
        intern = jobs["Software Engineer Intern"]
        self.assertEqual(intern.company, "Acme")
        self.assertEqual(intern.url, "https://wellfound.com/jobs/10-swe-intern")
        self.assertEqual(intern.tier, 1)
        self.assertEqual(jobs["Backend Engineer"].tier, 2)

    def test_partial_read_says_failed_so_nothing_is_removed(self):
        import urllib.error
        good = self.page(self.STATE)
        calls = []

        def flaky(url):
            calls.append(url)
            if len(calls) == 2:
                raise urllib.error.URLError("[Errno 51] Network is unreachable")
            return good

        with patch.object(wellfound_source, "_get", side_effect=flaky):
            result = wellfound_source.fetch(BoardConfig(), sleep=lambda _: None)
        self.assertTrue(result.ok)
        self.assertIn("failed", result.note)  # jobboard.py skips mark_inactive_missing on "failed"

    def test_challenge_page_is_reported_blocked(self):
        page = '<html><script src="/cdn-cgi/challenge-platform/x.js"></script></html>'
        with patch.object(wellfound_source, "_get", return_value=page):
            result = wellfound_source.fetch(BoardConfig(), sleep=lambda _: None)
        self.assertFalse(result.ok)
        self.assertIn("challenge page", result.note)


class WorkdayPacingTests(unittest.TestCase):
    def http_429(self):
        import urllib.error
        return urllib.error.HTTPError("https://x.wd5.myworkdayjobs.com", 429, "Too Many Requests", {}, None)

    def test_breaker_trips_and_skips_without_requests(self):
        from scripts.board.sources import ats
        pacer = ats._Pacer(gap=0, cooldowns=(0,), trip_after=2)
        calls = []

        def refuse(endpoint, payload):
            calls.append(endpoint)
            raise self.http_429()

        with patch.object(ats, "_post_json", side_effect=refuse):
            with self.assertRaises(Exception):
                ats._workday_post("e", {}, pacer)
            self.assertTrue(pacer.tripped)
            sent = len(calls)
            with self.assertRaises(ats.Throttled):
                ats._workday_post("e", {}, pacer)
        self.assertEqual(len(calls), sent)  # tripped: nothing more sent
        self.assertFalse(ats._transient(ats.Throttled("x")))

    def test_success_clears_strikes(self):
        from scripts.board.sources import ats
        pacer = ats._Pacer(gap=0, cooldowns=(0,), trip_after=3)
        replies = [self.http_429(), {"jobPostings": []}]

        def reply(endpoint, payload):
            item = replies.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        with patch.object(ats, "_post_json", side_effect=reply):
            self.assertEqual(ats._workday_post("e", {}, pacer), {"jobPostings": []})
        self.assertEqual(pacer.strikes, 0)
        self.assertFalse(pacer.tripped)


class HandshakeImportTests(unittest.TestCase):
    def test_missing_file_is_idle_not_blocked(self):
        from scripts.board.sources import handshake
        result = handshake.fetch(BoardConfig(), path=Path("/nonexistent/handshake.json"))
        self.assertTrue(result.ok)
        self.assertEqual(result.jobs, [])

    def test_import_file_becomes_board_rows(self):
        from scripts.board.sources import handshake
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "handshake.json"
            path.write_text(json.dumps({"imported_at": time.time(), "imported_on": "2026-12-08", "jobs": [
                {"id": 1, "title": "Software Engineer Intern", "company": "Acme",
                 "url": "https://app.joinhandshake.com/jobs/1", "locations": ["Newark, NJ"],
                 "job_type": "Internship"},
                {"id": 2, "title": "Store Manager", "company": "Acme",
                 "url": "https://app.joinhandshake.com/jobs/2", "locations": ["Newark, NJ"]},
            ]}))
            result = handshake.fetch(BoardConfig(), path=path)
        self.assertEqual([job.title for job in result.jobs], ["Software Engineer Intern"])
        self.assertEqual(result.jobs[0].tier, 0)


class CountryOnlyUSLocationTests(unittest.TestCase):
    def test_city_with_country_but_no_state(self):
        from scripts.board.geo import best_place
        self.assertEqual(best_place(["Armonk, United States"]).tier, 1)
        self.assertEqual(best_place(["Tucson, US"]).tier, 3)
        self.assertEqual(best_place(["Multiple Cities, United States"]).tier, 3)
        self.assertEqual(best_place(["Toronto, CA, Canada"]).tier, 4)


class Fortune500RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.registry = root / "fortune500.json"
        self.health = root / "health.json"
        self.report = root / "report.md"
        self.registry.write_text(json.dumps({"companies": [
            {"rank": 1, "name": "Good Co", "status": "covered", "boards": [{"vendor": "fake", "board": "good"}]},
            {"rank": 2, "name": "Blocked Co", "status": "covered", "boards": [{"vendor": "fake", "board": "bad"}]},
            {"rank": 3, "name": "Unmapped Co", "status": "needs-discovery"},
        ]}))
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, board, company, region):
        import urllib.error
        self.calls.append(board)
        if board == "bad":
            raise urllib.error.HTTPError("https://x", 403, "Forbidden", {}, None)
        return [Job(source="ats", company=company, title="Software Engineer Intern",
                    url=f"https://jobs.example.com/{board}/1", locations=["Newark, NJ"], tier=0,
                    ats_vendor="fake", ats_board=board, ats_requisition_id="1")]

    def run_once(self):
        from scripts.board.sources import ats, f500
        with patch.dict(ats.FETCHERS, {"fake": self.fake}):
            return f500.fetch(BoardConfig(), registry_path=self.registry, health_path=self.health,
                              report_path=self.report, sleep=lambda _: None)

    def test_tied_ranks_and_throttled_boards_are_tracked_apart(self):
        from scripts.board.sources import ats
        self.registry.write_text(json.dumps({"companies": [
            {"rank": 160, "name": "Tied A", "status": "covered", "boards": [{"vendor": "fake", "board": "good"}]},
            {"rank": 160, "name": "Tied B", "status": "covered", "boards": [{"vendor": "fake", "board": "slow"}]},
        ]}))
        original = self.fake

        def fake(board, company, region):
            if board == "slow":
                raise ats.Throttled("429")
            return original(board, company, region)

        self.fake = fake
        self.run_once()
        self.run_once()
        health = json.loads(self.health.read_text())
        self.assertEqual(health["160 Tied A"]["fail_runs"], 0)
        self.assertEqual(health["160 Tied B"]["throttled_runs"], 2)
        report = self.report.read_text()
        self.assertNotIn("Tied B", report.split("## Went quiet")[0])
        self.assertIn("#160 Tied B", report.split("## Skipped")[1])

    def test_three_tries_then_report_after_two_failed_runs(self):
        first = self.run_once()
        self.assertEqual(self.calls.count("bad"), 3)
        self.assertEqual(len(first.jobs), 1)
        self.assertIn(("fake", "good"), first.successful_boards)
        self.assertNotIn("Blocked Co", self.report.read_text().split("## Went quiet")[0])
        self.run_once()
        report = self.report.read_text()
        failing = report.split("## Went quiet")[0]
        self.assertIn("#2 Blocked Co", failing)
        self.assertIn("blocked (403)", failing)
        self.assertNotIn("Good Co", failing)
        self.assertIn("#3 Unmapped Co", report)

    def test_recovery_clears_and_quiet_board_is_flagged(self):
        from scripts.board.sources import ats, f500
        self.run_once()
        self.run_once()
        empty = lambda board, company, region: []  # noqa: E731 - site answers but lists nothing
        for _ in range(2):
            with patch.dict(ats.FETCHERS, {"fake": empty}):
                f500.fetch(BoardConfig(), registry_path=self.registry, health_path=self.health,
                           report_path=self.report, sleep=lambda _: None)
        report = self.report.read_text()
        failing, quiet = report.split("## Went quiet")[0], report.split("## Went quiet")[1]
        self.assertNotIn("Blocked Co", failing)
        self.assertIn("Good Co", quiet)


class WorkdayInternFacetTests(unittest.TestCase):
    def test_picks_the_widest_intern_filter_only(self):
        from scripts.board.sources.ats import _intern_facets
        data = {"facets": [
            {"facetParameter": "workerSubType", "values": [
                {"descriptor": "Regular", "id": "r", "count": 900},
                {"descriptor": "Intern", "id": "i", "count": 40},
                {"descriptor": "Co-op", "id": "c", "count": 5}]},
            {"facetParameter": "jobFamilyGroup", "values": [
                {"descriptor": "University Relations", "id": "u", "count": 12},
                {"descriptor": "Internal Audit", "id": "a", "count": 30}]},
            {"facetParameter": "locationMainGroup", "values": [
                {"facetParameter": "locations", "values": [{"descriptor": "Summerville, SC", "id": "s", "count": 3}]}]},
        ]}
        self.assertEqual(_intern_facets(data), {"workerSubType": ["i", "c"]})
        self.assertEqual(_intern_facets({"facets": []}), {})


class SuccessFactorsReaderTests(unittest.TestCase):
    def page(self, start, total):
        rows = "".join(
            f'<tr class="data-row"><a href="/job/City-Intern/{start + i}/" class="jobTitle-link">Software Engineer Intern {start + i}</a>'
            f'<span class="jobLocation">\n Newark, NJ, US, 07102 \n</span><span class="jobDate">Dec 2, 2026\n</span></tr>'
            for i in range(min(25, total - start)))
        return f'<form><input name="q"></form>{rows}<span class="paginationLabel">Results <b>1</b> of <b>{total}</b></span>'

    def test_pages_until_the_total(self):
        from scripts.board.sources import career_sites
        served = []

        def fake(url, *args, **kwargs):
            start = int(url.rsplit("startrow=", 1)[1])
            served.append(start)
            return self.page(start, 30)

        with patch.object(career_sites, "_request", side_effect=fake):
            jobs = career_sites._successfactors("jobs.example.com", "Example", "us")
        self.assertEqual(served, [0, 25])
        self.assertEqual(len(jobs), 30)
        self.assertEqual(jobs[0].locations, ["Newark, NJ"])
        self.assertEqual(jobs[0].tier, 0)
        self.assertIsNotNone(jobs[0].date_posted)


    def test_reads_the_tile_layout(self):
        from scripts.board.sources import career_sites
        tile = ('<li class="job-tile job-id-9 job-row-index-1" data-url="/job/x/9/"><a class="jobTitle-link fontcolor2c9a" '
                'href="/job/Newark-Summer-2027-Intern-NJ-07101/9/">\n Summer 2027 Software Intern\n</a>'
                '<div id="job-9-desktop-section-location-value">Newark, NJ, US, 07101\n</div>'
                '<div id="job-9-desktop-section-date-value">Nov 11, 2026\n</div></li>')
        page = f'<form><input name="q"></form><ul>{tile}</ul>Showing 1 to 1 of 1 Jobs'
        with patch.object(career_sites, "_request", return_value=page):
            jobs = career_sites._successfactors("jobs.example.com", "Example", "us")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].title, "Summer 2027 Software Intern")
        self.assertEqual(jobs[0].locations, ["Newark, NJ"])
        self.assertIsNotNone(jobs[0].date_posted)

class IcimsReaderTests(unittest.TestCase):
    def test_parses_cards_and_location(self):
        from scripts.board.sources import career_sites
        card = ('<li class="iCIMS_JobCardItem"><a href="https://careers-x.icims.com/jobs/77/swe-intern/job?in_iframe=1">'
                '<h3 > Software Engineer Intern</h3></a><dt class="iCIMS_JobHeaderField"><span class="sr-only field-label">Location</span> '
                '</dt> <dd class="iCIMS_JobHeaderData"><span > US-NJ-Newark</span></dd>'
                '<dt class="iCIMS_JobHeaderField">Position Type</dt> <dd class="iCIMS_JobHeaderData"><span > Intern</span></dd></li>')
        page = f"<div>iCIMS</div><ul>{card}</ul>Page 1 of 1"
        with patch.object(career_sites, "_request", return_value=page):
            jobs = career_sites._icims("careers-x.icims.com", "X", "us")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].locations, ["Newark, NJ"])
        self.assertEqual(jobs[0].tier, 0)
        self.assertEqual(jobs[0].terms, ["Intern"])


class JsonFeedReaderTests(unittest.TestCase):
    def test_atlassian_place_and_remote_only_with_us(self):
        from scripts.board.sources import career_sites
        rows = [{"id": "1", "title": "Software Engineer Intern, 2027 Summer U.S.", "applyUrl": "https://x/1",
                 "locations": ["Seattle - United States -   Seattle, Washington  United States", "Remote - Remote"]},
                {"id": "2", "title": "Software Engineer Intern, 2027 Canada", "applyUrl": "https://x/2",
                 "locations": ["Canada -     Canada", "Remote - Remote"]}]
        with patch.object(career_sites, "_request", return_value=json.dumps(rows)):
            us, ca = career_sites._atlassian("atlassian", "Atlassian", "us")
        self.assertEqual(us.locations, ["Seattle, United States", "Remote"])
        self.assertEqual(ca.locations, ["Canada"])
        self.assertEqual(ca.tier, 4)

    def test_rippling_reads_every_page(self):
        from scripts.board.sources import career_sites
        served = []

        def fake(url, *args, **kwargs):
            page = int(url.split("page=")[1].split("&")[0])
            served.append(page)
            item = {"id": str(page), "name": "SWE Intern", "url": f"https://r/{page}",
                    "locations": [{"countryCode": "US", "city": "Newark", "stateCode": "NJ", "workplaceType": "ON_SITE"}]}
            return json.dumps({"items": [item], "totalPages": 3})

        with patch.object(career_sites, "_request", side_effect=fake):
            jobs = career_sites._rippling("x", "X", "us")
        self.assertEqual(served, [0, 1, 2])
        self.assertEqual(jobs[0].locations, ["Newark, NJ"])
        self.assertEqual(jobs[0].tier, 0)


class StoreTests(unittest.TestCase):
    def test_alias_dedupe(self):
        a = dedupe_key("Campbell Soup Company", "Software Engineer Intern", "a")
        b = dedupe_key("The Campbell's Company", "Software Engineering Internship", "b")
        self.assertEqual(a, b)

    def test_migration_workflow_and_artifact_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            job = Job(source="test", company="Example", title="Software Engineer Intern",
                      url="https://jobs.lever.co/example/abc", locations=["New York, NY"],
                      tier=1, distance_mi=31, place_label="New York, NY")
            upsert(conn, [job])
            row = conn.execute("SELECT * FROM jobs").fetchone()
            self.assertGreater(row["priority_score"], 0)
            self.assertEqual(row["status"], "NEW")
            self.assertTrue(set_status(conn, row["key"], "READY_TO_APPLY"))
            self.assertEqual(conn.execute("SELECT status FROM jobs").fetchone()[0], "READY_TO_APPLY")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM job_events").fetchone()[0], 1)

    def test_ready_resume_download_sync_is_add_only_after_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            conn = connect(root / "board.db")
            job = Job(source="test", company="Example", title="Software Engineer Intern",
                      url="https://jobs.lever.co/example/abc", locations=["New York, NY"],
                      tier=1, distance_mi=31, place_label="New York, NY")
            upsert(conn, [job])
            row = conn.execute("SELECT * FROM jobs").fetchone()
            resume = root / "Example_Resume.pdf"
            resume.write_bytes(b"%PDF-test")
            conn.execute(
                "UPDATE jobs SET status='READY_TO_APPLY',resume_pdf_path=? WHERE key=?",
                (str(resume), row["key"]),
            )
            conn.commit()
            downloads = root / "downloads"
            result = sync_ready_resumes(conn, downloads)
            self.assertEqual(result["ready"], 1)
            copied = downloads / "Example_Software_Engineer_Intern_Your_Name_Resume.pdf"
            self.assertTrue(copied.is_file())

            set_status(conn, row["key"], "APPLIED")
            result = sync_ready_resumes(conn, downloads)
            self.assertEqual(result["removed"], 0)
            self.assertTrue(copied.exists())

    def test_ready_resume_download_sync_respects_user_deletion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            conn = connect(root / "board.db")
            job = Job(source="test", company="Example", title="Software Engineer Intern",
                      url="https://jobs.lever.co/example/abc", locations=["New York, NY"],
                      tier=1, distance_mi=31, place_label="New York, NY")
            upsert(conn, [job])
            row = conn.execute("SELECT * FROM jobs").fetchone()
            resume = root / "Example_Resume.pdf"
            resume.write_bytes(b"%PDF-test")
            conn.execute(
                "UPDATE jobs SET status='READY_TO_APPLY',resume_pdf_path=? WHERE key=?",
                (str(resume), row["key"]),
            )
            conn.commit()
            downloads = root / "downloads"

            first = sync_ready_resumes(conn, downloads)
            copied = downloads / "Example_Software_Engineer_Intern_Your_Name_Resume.pdf"
            self.assertEqual(first["copied"], 1)
            copied.unlink()

            second = sync_ready_resumes(conn, downloads)
            self.assertEqual(second["copied"], 0)
            self.assertEqual(second["suppressed"], 1)
            self.assertFalse(copied.exists())

            third = sync_ready_resumes(conn, downloads)
            self.assertEqual(third["suppressed"], 1)
            self.assertFalse(copied.exists())

    def test_ready_resume_download_sync_retries_a_copy_that_never_succeeded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            conn = connect(root / "board.db")
            job = Job(source="test", company="Example", title="Software Engineer Intern",
                      url="https://jobs.lever.co/example/abc", locations=["New York, NY"],
                      tier=1, distance_mi=31, place_label="New York, NY")
            upsert(conn, [job])
            row = conn.execute("SELECT * FROM jobs").fetchone()
            resume = root / "Example_Resume.pdf"
            resume.write_bytes(b"%PDF-test")
            conn.execute(
                "UPDATE jobs SET status='READY_TO_APPLY',resume_pdf_path=? WHERE key=?",
                (str(resume), row["key"]),
            )
            conn.commit()
            downloads = root / "downloads"

            with patch("scripts.board.resume_downloads.shutil.copy2", side_effect=OSError):
                failed = sync_ready_resumes(conn, downloads)
            self.assertEqual(failed["errors"], 1)
            self.assertEqual(failed["suppressed"], 0)

            retried = sync_ready_resumes(conn, downloads)
            copied = downloads / "Example_Software_Engineer_Intern_Your_Name_Resume.pdf"
            self.assertEqual(retried["copied"], 1)
            self.assertEqual(retried["suppressed"], 0)
            self.assertTrue(copied.exists())

    def test_board_renders_applied_checkbox_control(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            conn = connect(root / "board.db")
            job = Job(source="test", company="Example", title="Software Engineer Intern",
                      url="https://jobs.lever.co/example/abc", locations=["New York, NY"],
                      tier=1, distance_mi=31, place_label="New York, NY")
            upsert(conn, [job])
            output = root / "board.html"
            render(conn, output)
            html = output.read_text()
            self.assertIn('type="checkbox" data-applied=', html)
            # The checkbox now toggles both ways rather than being a one-way latch.
            self.assertIn('applied.checked ? "APPLIED" : "NEW"', html)
            # Freshness leads the row; fit is demoted to a small right-hand column.
            self.assertIn('class="when', html)
            self.assertIn('class="fit"', html)
            self.assertNotIn('<small>priority</small>', html)
            self.assertIn('id="fReady"', html)
            self.assertIn('Resume ready', html)
            self.assertIn('id="scope"', html)
            self.assertIn('scope.addEventListener("change"', html)
            self.assertIn('More filters', html)
            self.assertNotIn('id="tierPills"', html)
            self.assertIn('id="pageNext"', html)
            self.assertIn('pageSize:50', html)
            self.assertIn('matched.slice(state.page*state.pageSize', html)
            self.assertIn('setTimeout(() => {', html)
            self.assertIn('/api/description?key=', html)
            self.assertIn('row.pendingSaved = true', html)
            self.assertIn('other.pendingStatus = true', html)

    def test_direct_feed_marks_only_successful_board_removals(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            jobs = [
                Job(source="ats", company="One", title=f"Software Engineer Intern {n}",
                    url=f"https://jobs.ashbyhq.com/one/{n}", ats_vendor="ashby",
                    ats_board="one", ats_requisition_id=str(n))
                for n in (1, 2)
            ]
            upsert(conn, jobs)
            removed = mark_inactive_missing_ats(conn, jobs[:1], {("ashby", "one")})
            self.assertEqual(removed, 1)
            self.assertEqual(conn.execute("SELECT SUM(active) FROM jobs").fetchone()[0], 1)


class AtsTests(unittest.TestCase):
    def test_html_and_timestamp(self):
        self.assertEqual(_plain("&lt;p&gt;Build APIs&lt;/p&gt;"), "Build APIs")
        self.assertIsInstance(_timestamp("2026-09-16T10:30:00-04:00"), int)

    def test_discovers_tenants_from_known_urls(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.db"
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE jobs (company TEXT, url TEXT)")
            conn.executemany("INSERT INTO jobs VALUES (?,?)", [
                ("One", "https://job-boards.greenhouse.io/one/jobs/12"),
                ("Two", "https://jobs.lever.co/two/abc/apply"),
                ("Three", "https://jobs.ashbyhq.com/three/uuid/application"),
                ("Xcel", "https://xcelenergy.wd1.myworkdayjobs.com/External/job/Denver/Intern_JR1"),
                ("Brevan", "https://wd3.myworkdaysite.com/recruiting/brevanhoward/BH_ExternalCareers/job/New-York/Intern_JR2"),
                ("Wellmark", "https://jobs.smartrecruiters.com/WellmarkInc/7440001-intern"),
                ("Intel", "https://intel.wd1.myworkdayjobs.com/en-us/external/job/Phoenix/Intern_JR3"),
                ("JPMorgan", "https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/job/210799739"),
            ])
            conn.commit(); conn.close()
            boards = discover_boards(path)
            self.assertIn(("greenhouse", "global", "one"), boards)
            self.assertIn(("lever", "global", "two"), boards)
            self.assertIn(("ashby", "global", "three"), boards)
            self.assertIn(("workday", "us", "xcelenergy.wd1.myworkdayjobs.com|xcelenergy|External"), boards)
            self.assertIn(("workday", "us", "wd3.myworkdaysite.com|brevanhoward|BH_ExternalCareers"), boards)
            self.assertIn(("smartrecruiters", "us", "WellmarkInc"), boards)
            self.assertIn(("workday", "us", "intel.wd1.myworkdayjobs.com|intel|external"), boards)
            self.assertIn(("oracle", "us", "jpmc.fa.oraclecloud.com|CX_1001"), boards)

    def test_eightfold_country_first_location_is_readable(self):
        from scripts.board.sources.career_sites import _eightfold_location
        self.assertEqual(_eightfold_location("United States-California-Manhattan Beach"),
                         "Manhattan Beach, California")
        self.assertEqual(_eightfold_location("Sunnyvale, CA"), "Sunnyvale, CA")

    def test_plural_internships_and_full_us_name_are_recognised(self):
        from scripts.board.filters import INTERN_WORDS
        from scripts.board.geo import best_place
        self.assertTrue(INTERN_WORDS.search("Machine Learning and AI Masters Internships"))
        self.assertLessEqual(best_place(["United States of America"]).tier, 3)

    def test_goldman_division_makes_engineering_summer_analyst_a_tech_role(self):
        from scripts.board.sources import career_sites
        payload = {"data": {"roleSearch": {"totalCount": 2, "items": [
            {"roleId": "1_GS_CAMPUS", "jobTitle": "2027 | Americas | New York | Engineering | Summer Analyst",
             "jobFunction": None, "locations": [{"city": "New York", "state": "NY", "country": "United States"}]},
            {"roleId": "2_GS_CAMPUS", "jobTitle": "2027 | Americas | New York | Global Banking | Summer Analyst",
             "jobFunction": None, "locations": [{"city": "New York", "state": "NY", "country": "United States"}]},
        ]}}}
        with patch.object(career_sites, "_json", return_value=payload):
            jobs = career_sites._goldman("goldman", "Goldman Sachs", "us")
        kept = [j.title for j in jobs if keep_job(j, BoardConfig())]
        self.assertEqual(kept, ["2027 | Americas | New York | Engineering | Summer Analyst"])

    def test_board_fetch_retries_transient_errors_but_not_404(self):
        import urllib.error
        from scripts.board.sources import ats
        calls = {"flaky": 0, "gone": 0}

        def flaky(token, company, region):
            calls[token] += 1
            if token == "gone":
                raise urllib.error.HTTPError("u", 404, "Not Found", None, None)
            if calls[token] < 3:
                raise urllib.error.URLError("nodename nor servname provided")
            return []

        boards = {("flaky", "us", "flaky"): "A", ("flaky", "us", "gone"): "B"}
        with patch.object(ats, "discover_boards", return_value=boards), \
                patch.object(ats, "load_companies", return_value=[]), \
                patch.dict(ats.FETCHERS, {"flaky": flaky}), patch.object(ats.time, "sleep"):
            result = ats._fetch_vendors(BoardConfig(), {"flaky"}, "career_pages")
        self.assertEqual(calls, {"flaky": 3, "gone": 1})
        self.assertEqual(result.successful_boards, {("flaky", "flaky")})

    def test_avature_cards_parse_title_link_and_us_location(self):
        from scripts.board.sources import career_sites
        page = """<article class="article"><h3><a class="link"
            href="https://careers.twosigma.com/careers/JobDetail/New-York-SWE-Internship/14100">
            Software Engineering Internship (Summer 2027) </a></h3>
            <span class="paragraph_inner-span">United States - NY New York</span></article>"""
        with patch.object(career_sites, "_request", side_effect=[page, page]):
            jobs = career_sites._avature("careers.twosigma.com|/careers/OpenRoles", "Two Sigma", "us")
        self.assertEqual([(j.title, j.locations, j.ats_requisition_id) for j in jobs],
                         [("Software Engineering Internship (Summer 2027)", ["New York, NY"], "14100")])
        self.assertTrue(keep_job(jobs[0], BoardConfig()))

    def test_company_list_is_valid(self):
        from scripts.board.sources.ats import FETCHERS
        from scripts.board.sources.career_sites import load_companies
        companies = load_companies()
        self.assertTrue(companies)
        for entry in companies:
            self.assertIn(entry["vendor"], FETCHERS, entry)
            self.assertTrue(entry["company"] and entry["board"], entry)

    def test_direct_board_discovery_uses_only_us_sightings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.db"
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE jobs (company TEXT, url TEXT, tier INTEGER)")
            conn.executemany("INSERT INTO jobs VALUES (?,?,?)", [
                ("US", "https://us.wd1.myworkdayjobs.com/Careers/job/A/Intern_1", 3),
                ("Intl", "https://intl.wd1.myworkdayjobs.com/Careers/job/B/Intern_2", 4),
            ])
            conn.commit(); conn.close()
            boards = discover_boards(path)
            self.assertTrue(any("us.wd1.myworkdayjobs.com" in key[2] for key in boards))
            self.assertFalse(any("intl.wd1.myworkdayjobs.com" in key[2] for key in boards))

    def test_greenhouse_embed_widget_uses_for_param_not_path(self):
        """boards.greenhouse.io/embed/job_app is a shared widget path across every
        tenant; the real board slug rides in ?for=, and a bare numeric ?token= (an
        older widget shape) identifies a job, not a board, so it can't be learned."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.db"
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE jobs (company TEXT, url TEXT)")
            conn.executemany("INSERT INTO jobs VALUES (?,?)", [
                ("Gemini", "https://boards.greenhouse.io/embed/job_app?for=gemini&token=8214272"),
                ("Jump Trading", "https://boards.greenhouse.io/embed/job_app?token=8052351"),
            ])
            conn.commit(); conn.close()
            boards = discover_boards(path)
            self.assertIn(("greenhouse", "global", "gemini"), boards)
            self.assertNotIn(("greenhouse", "global", "embed"), boards)
            self.assertEqual(len(boards), 1)

    def test_workday_link_without_a_site_is_not_learned_as_site_job(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.db"
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE jobs (company TEXT, url TEXT)")
            conn.executemany("INSERT INTO jobs VALUES (?,?)", [
                ("KLA", "https://kla.wd1.myworkdayjobs.com/job/San-Jose-CA/Intern_R1"),
                ("KLA", "https://kla.wd1.myworkdayjobs.com/en-US/Search/job/Ann-Arbor/Intern_R2"),
            ])
            conn.commit(); conn.close()
            self.assertEqual(set(discover_boards(path)), {("workday", "us", "kla.wd1.myworkdayjobs.com|kla|Search")})

    def test_linkedin_card_keeps_source_posting_date(self):
        body = '''<li><div class="base-card" data-entity-urn="urn:li:jobPosting:1234567">
        <h3 class="base-search-card__title">Software Engineer Intern</h3>
        <h4 class="base-search-card__subtitle"><a>Example</a></h4>
        <span class="job-search-card__location">New York, NY</span>
        <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/1234567"></a>
        <time class="job-search-card__listdate" datetime="2026-09-10"></time>
        </div></li>'''
        jobs = _parse_cards(body)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].date_posted, 1788998400)


class PostedDateTests(unittest.TestCase):
    """Workday's "Posted Today" is stamped at scan time; rescans must not make it look newer."""

    def test_rescan_never_moves_post_date_past_first_seen(self):
        job = lambda posted: Job(source="ats", company="KLA", title="Software Engineer Intern - AI",
                                 url="https://kla.wd1.myworkdayjobs.com/x/job/1", locations=["Remote"],
                                 tier=1, distance_mi=0, place_label="Remote", date_posted=posted)
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            with patch("scripts.board.store.time.time", return_value=1_000):
                upsert(conn, [job(1_000)])
            with patch("scripts.board.store.time.time", return_value=5_000):
                upsert(conn, [job(5_000)])
            row = conn.execute("SELECT date_posted, first_seen FROM jobs").fetchone()
            self.assertEqual((row["date_posted"], row["first_seen"]), (1_000, 1_000))


class SourceHealthTests(unittest.TestCase):
    """A source that answers with a frozen list must not report itself healthy."""

    NOW = 2_000_000_000

    def _job(self, date_posted):
        return Job(source="test", company="Example", title="Software Engineer Intern",
                   url=f"https://jobs.lever.co/example/{date_posted}",
                   locations=["New York, NY"], tier=1, distance_mi=31,
                   place_label="New York, NY", date_posted=date_posted)

    def test_recent_posting_is_ok(self):
        jobs = [self._job(self.NOW - 86400 * 2), self._job(self.NOW - 86400 * 40)]
        status, newest = classify_run(jobs, 14, now=self.NOW)
        self.assertEqual(status, "ok")
        self.assertEqual(newest, self.NOW - 86400 * 2)

    def test_every_posting_older_than_window_is_degraded(self):
        # The real vanshb03 failure: 200 OK, well-formed, newest posting 27 days old.
        jobs = [self._job(self.NOW - 86400 * 27), self._job(self.NOW - 86400 * 400)]
        status, newest = classify_run(jobs, 14, now=self.NOW)
        self.assertEqual(status, "degraded")
        self.assertEqual(newest, self.NOW - 86400 * 27)

    def test_boundary_posting_is_still_ok(self):
        status, _ = classify_run([self._job(self.NOW - 86400 * 14)], 14, now=self.NOW)
        self.assertEqual(status, "ok")

    def test_undated_listings_are_not_reported_healthy(self):
        status, newest = classify_run([self._job(None)], 14, now=self.NOW)
        self.assertEqual(status, "undated")
        self.assertIsNone(newest)

    def test_no_listings_is_empty(self):
        self.assertEqual(classify_run([], 14, now=self.NOW), ("empty", None))

    def test_run_status_round_trips_through_the_database(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            record_run(conn, "vansh", True, 471, 269, "stale: newest posting 27d old",
                       status="degraded", newest_posting=self.NOW - 86400 * 27)
            run = latest_runs(conn)[0]
            self.assertTrue(run["ok"])
            self.assertEqual(run["status"], "degraded")
            self.assertEqual(run["newest_posting"], self.NOW - 86400 * 27)

    def test_legacy_runs_are_marked_unknown_not_ok(self):
        """Runs written before the guard existed never had their age checked."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.db"
            legacy = sqlite3.connect(path)
            legacy.execute("""CREATE TABLE source_runs (source TEXT NOT NULL, ran_at INTEGER NOT NULL,
                              ok INTEGER NOT NULL, fetched INTEGER NOT NULL DEFAULT 0,
                              kept INTEGER NOT NULL DEFAULT 0, note TEXT)""")
            legacy.execute("INSERT INTO source_runs VALUES ('vansh', 1, 1, 942, 269, '2/2 repos')")
            legacy.execute("INSERT INTO source_runs VALUES ('yc', 2, 0, 0, 0, 'blocked')")
            legacy.commit()
            legacy.close()

            runs = {row["source"]: row for row in latest_runs(connect(path))}
            self.assertEqual(runs["vansh"]["status"], "unknown")
            self.assertEqual(runs["vansh"]["kept"], 269)
            self.assertEqual(runs["yc"]["status"], "blocked")

    def test_vansh_does_not_fetch_the_same_repo_twice(self):
        """Summer2026 was renamed to Summer2027; both URLs served identical bytes."""
        self.assertEqual(len(VANSH_REPOS), len(set(VANSH_REPOS)))
        self.assertNotIn("vanshb03/Summer2026-Internships", VANSH_REPOS)


class FeedTrackingTests(unittest.TestCase):
    """Triage, recruiter CRM and multi-source sightings."""

    def _conn(self, directory):
        return connect(Path(directory) / "board.db")

    def _job(self, source="simplify", url="https://jobs.lever.co/example/abc", **kw):
        base = dict(source=source, company="Example", title="Software Engineer Intern",
                    url=url, locations=["New York, NY"], tier=1, distance_mi=31,
                    place_label="New York, NY")
        base.update(kw)
        return Job(**base)

    def test_seen_is_separate_from_the_processing_pipeline(self):
        """Reading a job must not pretend the evaluator has queued it."""
        with tempfile.TemporaryDirectory() as directory:
            conn = self._conn(directory)
            upsert(conn, [self._job()])
            key = conn.execute("SELECT key FROM jobs").fetchone()["key"]
            self.assertEqual(mark_seen(conn, [key]), 1)
            row = conn.execute("SELECT status, seen_at FROM jobs").fetchone()
            self.assertEqual(row["status"], "NEW")
            self.assertIsNotNone(row["seen_at"])

    def test_seen_keeps_its_first_stamp(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = self._conn(directory)
            upsert(conn, [self._job()])
            key = conn.execute("SELECT key FROM jobs").fetchone()["key"]
            mark_seen(conn, [key])
            first = conn.execute("SELECT seen_at FROM jobs").fetchone()["seen_at"]
            self.assertEqual(mark_seen(conn, [key]), 0)
            self.assertEqual(conn.execute("SELECT seen_at FROM jobs").fetchone()["seen_at"], first)

    def test_saved_toggles_without_touching_status(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = self._conn(directory)
            upsert(conn, [self._job()])
            key = conn.execute("SELECT key FROM jobs").fetchone()["key"]
            self.assertTrue(set_saved(conn, key, True))
            self.assertEqual(conn.execute("SELECT saved, status FROM jobs").fetchone()["saved"], 1)
            self.assertTrue(set_saved(conn, key, False))
            self.assertEqual(conn.execute("SELECT saved FROM jobs").fetchone()["saved"], 0)
            self.assertFalse(set_saved(conn, "nosuchjob", True))

    def test_recruiter_contact_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = self._conn(directory)
            upsert(conn, [self._job()])
            key = conn.execute("SELECT key FROM jobs").fetchone()["key"]
            cid = save_recruiter(conn, key, name="Jane Smith",
                                 profile_url="https://linkedin.com/in/janesmith",
                                 status="messaged", notes="University recruiter")
            contact = recruiters_for(conn)[key][0]
            self.assertEqual(contact["name"], "Jane Smith")
            self.assertEqual(contact["status"], "messaged")
            self.assertIsNotNone(contact["contacted_at"], "messaged must carry a date")

            save_recruiter(conn, key, contact_id=cid, name="Jane Smith", status="replied")
            self.assertEqual(recruiters_for(conn)[key][0]["status"], "replied")
            self.assertEqual(len(recruiters_for(conn)[key]), 1, "update must not duplicate")

            self.assertTrue(delete_recruiter(conn, key, cid))
            self.assertNotIn(key, recruiters_for(conn))

    def test_one_job_can_hold_several_recruiters(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = self._conn(directory)
            upsert(conn, [self._job()])
            key = conn.execute("SELECT key FROM jobs").fetchone()["key"]
            save_recruiter(conn, key, name="First", status="messaged")
            save_recruiter(conn, key, name="Second", status="found")
            self.assertEqual(len(recruiters_for(conn)[key]), 2)

    def test_recruiter_rejects_unknown_job_and_bad_status(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = self._conn(directory)
            upsert(conn, [self._job()])
            key = conn.execute("SELECT key FROM jobs").fetchone()["key"]
            with self.assertRaises(KeyError):
                save_recruiter(conn, "nosuchjob", name="X")
            with self.assertRaises(ValueError):
                save_recruiter(conn, key, status="ghosted")

    def test_sightings_record_every_source_that_found_a_job(self):
        """A deduped job should prove which feeds merged into it."""
        with tempfile.TemporaryDirectory() as directory:
            conn = self._conn(directory)
            upsert(conn, [self._job(source="simplify", url="https://simplify.jobs/p/1")])
            key = conn.execute("SELECT key FROM jobs").fetchone()["key"]
            upsert(conn, [self._job(source="vansh", url="https://github.com/vansh/listing")])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1,
                             "the two sightings must dedupe to one job")
            found = {s["source"]: s["url"] for s in sources_for(conn)[key]}
            self.assertEqual(set(found), {"simplify", "vansh"})
            self.assertEqual(found["vansh"], "https://github.com/vansh/listing")

    def test_repeat_sighting_updates_rather_than_duplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = self._conn(directory)
            upsert(conn, [self._job(source="simplify")])
            upsert(conn, [self._job(source="simplify")])
            key = conn.execute("SELECT key FROM jobs").fetchone()["key"]
            self.assertEqual(len(sources_for(conn)[key]), 1)


class FeedOrderingTests(unittest.TestCase):
    """The rendered payload must carry a freshness-first ordering key."""

    def test_when_is_the_posting_date_and_falls_back_to_discovery(self):
        from scripts.board.render import _rows_payload
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            posted = Job(source="simplify", company="Dated", title="Software Engineer Intern",
                         url="https://jobs.lever.co/a/1", locations=["New York, NY"], tier=1,
                         distance_mi=31, place_label="New York, NY", date_posted=1_791_000_000)
            undated = Job(source="simplify", company="Undated", title="Software Engineer Intern",
                          url="https://jobs.lever.co/b/2", locations=["New York, NY"], tier=1,
                          distance_mi=31, place_label="New York, NY", date_posted=None)
            upsert(conn, [posted, undated])
            rows = {r["c"]: r for r in _rows_payload(conn)}
            # An old posting a source surfaces today must not pose as new.
            self.assertEqual(rows["Dated"]["when"], 1_791_000_000)
            self.assertTrue(rows["Dated"]["postedKnown"])
            self.assertEqual(rows["Undated"]["when"], rows["Undated"]["discovered"])
            self.assertFalse(rows["Undated"]["postedKnown"],
                             "a missing posting date must not be presented as known")

    def test_old_postings_remain_searchable_whether_or_not_applied(self):
        from scripts.board.render import _rows_payload
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            old = lambda name: Job(source="simplify", company=name, title="Software Engineer Intern",
                                   url=f"https://jobs.lever.co/{name}/1", locations=["New York, NY"],
                                   tier=1, distance_mi=31, place_label="New York, NY",
                                   date_posted=1_788_000_000)  # 2026-08-29
            upsert(conn, [old("Skipped"), old("Applied")])
            key = conn.execute("SELECT key FROM jobs WHERE company='Applied'").fetchone()["key"]
            set_status(conn, key, "APPLIED")
            self.assertEqual({r["c"] for r in _rows_payload(conn)}, {"Skipped", "Applied"})


class DiscoveryVisibilityTests(unittest.TestCase):
    def test_autoqueue_uses_discovery_time_not_the_source_posting_date(self):
        from scripts import jobboard

        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            job = Job(
                source="simplify", company="Citizens", title="Data Analytics Intern",
                url="https://example.com/citizens/1", locations=["Johnston, RI"],
                tier=3, distance_mi=174, place_label="Johnston, RI",
                date_posted=int(time.time()) - 10 * 86400,
            )
            upsert(conn, [job])
            conn.execute("UPDATE jobs SET priority_score=90")
            conn.commit()
            args = SimpleNamespace(max_age_hours=24, tier=3, limit=8, min_score=75)
            with patch.object(jobboard.store, "connect", return_value=conn), \
                    patch.object(jobboard, "_queue_row", return_value=True) as queue:
                self.assertEqual(jobboard.cmd_autoqueue(args), 0)
            queue.assert_called_once()

    def _five_ny_jobs(self, conn):
        upsert(conn, [
            Job(
                source="simplify", company=f"Company {index}",
                title="Software Engineer Intern",
                url=f"https://example.com/jobs/{index}", locations=["New York, NY"],
                tier=1, distance_mi=31, place_label="New York, NY",
            )
            for index in range(5)
        ])

    def test_delivered_summary_marks_every_counted_job(self):
        from scripts.board import notify

        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            self._five_ny_jobs(conn)
            with patch.object(notify.shutil, "which", return_value="/usr/bin/osascript"), \
                    patch.object(notify, "_osascript", return_value=True):
                result = notify.send(conn, max_tier=3, limit=5)
            self.assertEqual(result["new"], 5)
            self.assertEqual(result["sent"], 4)
            self.assertEqual(len(result["keys"]), 5)
            self.assertEqual(notify.unnotified(conn, max_tier=3), [])

    def test_failed_summary_marks_only_jobs_named_successfully(self):
        from scripts.board import notify

        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            self._five_ny_jobs(conn)
            expected = [row["key"] for row in notify.unnotified(conn, max_tier=3)[:3]]
            # The summary banner is the first call; it fails, the three named ones land.
            with patch.object(notify.shutil, "which", return_value="/usr/bin/osascript"), \
                    patch.object(notify, "_osascript", side_effect=[False, True, True, True]):
                result = notify.send(conn, max_tier=3, limit=5)
            self.assertEqual(result["keys"], expected)
            self.assertEqual(result["sent"], 3)
            self.assertEqual(len(notify.unnotified(conn, max_tier=3)), 2)

    def test_unavailable_notification_service_keeps_jobs_pending(self):
        from scripts.board import notify

        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [Job(
                source="simplify", company="Citizens", title="Software Engineer Intern",
                url="https://example.com/citizens/2", locations=["Johnston, RI"],
                tier=3, distance_mi=174, place_label="Johnston, RI",
            )])
            with patch.object(notify.shutil, "which", return_value=None):
                result = notify.send(conn)
            self.assertEqual(result["keys"], [])
            self.assertEqual(conn.execute("SELECT notified FROM jobs").fetchone()[0], 0)


class FilterTests(unittest.TestCase):
    """A source's own category and the title are both evidence; neither is a veto."""

    def _job(self, title, category=None, terms=None, tier=1, source="vansh"):
        return Job(source=source, company="Example", title=title,
                   url="https://jobs.lever.co/example/abc", locations=["New York, NY"],
                   category=category, terms=terms or [], tier=tier, distance_mi=31,
                   place_label="New York, NY")

    def test_simplify_listings_are_kept_whole(self):
        """Simplify is hand-curated: hardware and quant interns show; new-grad rows are paused."""
        cfg = BoardConfig()
        self.assertTrue(keep_job(self._job("Signal Integrity Intern", "Hardware", source="simplify"), cfg))
        self.assertTrue(keep_job(self._job("Quantitative Investment Intern", "Quant", source="simplify"), cfg))
        self.assertFalse(keep_job(self._job("Software Engineer, New Grad", "Software", source="simplify"), cfg))

    def test_member_of_technical_staff_is_not_a_staff_role(self):
        cfg = BoardConfig()
        self.assertTrue(keep_job(self._job("Frontend Engineer Intern - Member of Technical Staff", "Software"), cfg))
        self.assertFalse(keep_job(self._job("Staff Software Engineer", "Software"), cfg))

    def test_trusted_category_admits_an_unusual_title(self):
        """Simplify tagged Waymo's 'Scenes Intern' Software; the title regex did not."""
        self.assertTrue(keep_job(self._job("Scenes Intern", "Software"), BoardConfig()))
        self.assertTrue(keep_job(self._job("IoT Intern", "Software"), BoardConfig()))

    def test_explicit_software_title_survives_a_wrong_category(self):
        """REV Robotics filed a literal Software Engineer Intern under hardware."""
        self.assertTrue(keep_job(self._job("Software Engineer Intern", "Hardware"), BoardConfig()))

    def test_a_category_veto_still_blocks_genuine_hardware(self):
        cfg = BoardConfig()
        self.assertFalse(keep_job(self._job("Analog Design Intern - Hardware Engineering", "Hardware"), cfg))
        self.assertFalse(keep_job(self._job("Embedded Systems Intern", "Hardware"), cfg))
        self.assertFalse(keep_job(self._job("Electrical Engineer Intern", "Hardware"), cfg))

    def test_non_engineering_roles_stay_out(self):
        cfg = BoardConfig()
        self.assertFalse(keep_job(self._job("Marketing Analyst Intern", "AI/ML/Data"), cfg))
        self.assertFalse(keep_job(self._job("Quantitative Strategist Intern", "Quant"), cfg))
        self.assertFalse(keep_job(self._job("Product Management Analyst Intern", "Product"), cfg))

    def test_a_feed_without_a_category_still_needs_an_engineering_title(self):
        """LinkedIn carries no category, so the title stays the only guard."""
        cfg = BoardConfig()
        self.assertTrue(keep_job(self._job("Software Engineer Intern", None), cfg))
        self.assertFalse(keep_job(self._job("Scenes Intern", None), cfg))

    def test_off_cycle_internship_terms_are_rejected(self):
        cfg = BoardConfig()
        for term in ("Winter 2026", "Fall 2026", "Spring 2027", "Winter 2027", "Summer 2028"):
            self.assertFalse(keep_job(self._job("Software Engineer Intern", "Software", [term]), cfg), term)

    def test_past_cycles_are_still_rejected(self):
        cfg = BoardConfig()
        self.assertFalse(keep_job(self._job("Software Engineer Intern", "Software", ["Summer 2026"]), cfg))


class RecruitingCycleTests(unittest.TestCase):
    """Summer 2027 interns, Fall 2027 interns and co-ops, Spring 2028 new grad."""

    def _job(self, title, terms=(), source="linkedin", category=None):
        return Job(source=source, company="Example", title=title,
                   url="https://jobs.lever.co/example/abc", locations=["New York, NY"],
                   category=category, terms=list(terms), tier=1, distance_mi=31,
                   place_label="New York, NY")

    def test_internship_terms_map_to_cycles(self):
        self.assertEqual(classify(self._job("Software Engineer Intern", ["Summer 2027"])),
                         ("intern", ["summer-2027"]))
        self.assertEqual(classify(self._job("Software Engineer Co-op", ["Fall 2027"])),
                         ("coop", ["fall-2027"]))
        self.assertEqual(classify(self._job("Data Science Intern", ["Summer 2027", "Fall 2027"]))[1],
                         ["summer-2027", "fall-2027"])

    def test_season_in_the_title_counts(self):
        self.assertEqual(classify(self._job("Fall 2027 Co-op - Software"))[1], ["fall-2027"])
        self.assertEqual(classify(self._job("Software Intern (Summer '27)"))[1], ["summer-2027"])

    def test_no_stated_start_is_kept_as_unspecified(self):
        cfg = BoardConfig()
        for job in (self._job("Software Engineer Intern"),
                    self._job("Software Engineer Intern", ["N/A"], source="simplify"),
                    self._job("Software Engineer Intern", ["Summer"]),
                    self._job("Software Engineer Intern - 12 week Summer program"),
                    self._job("Software Engineer Co-op")):
            self.assertEqual(classify(job)[1], ["unspecified"], job.title)
            self.assertTrue(keep_job(job, cfg), job.title)

    def test_new_grad_is_off_by_default(self):
        self.assertFalse(keep_job(self._job("Software Engineer, New Grad"), BoardConfig()))
        self.assertNotIn("spring-2028", BoardConfig().cycles)

    def test_new_grad_roles_are_admitted_when_switched_on(self):
        cfg = BoardConfig(cycles={"summer-2027", "fall-2027", "spring-2028", "unspecified"},
                          kinds={"intern", "coop", "fulltime"})
        self.assertTrue(keep_job(self._job("Software Engineer, New Grad"), cfg))
        self.assertTrue(keep_job(self._job("Software Engineer I", category="Software"), cfg))
        self.assertTrue(keep_job(self._job("Software Engineer", source="simplify_newgrad"), cfg))
        self.assertEqual(classify(self._job("New Grad Software Engineer - 2028 Start"))[1], ["spring-2028"])
        self.assertEqual(classify(self._job("Software Engineer New Grad (December 2027 grads)"))[1],
                         ["spring-2028"])
        # "2027 Start" might mean late 2027 or early 2028: unclear, so kept, not guessed.
        self.assertEqual(classify(self._job("Backend Engineer Graduate - 2027 Start"))[1], ["unspecified"])

    def test_new_grad_dates_before_graduation_are_rejected(self):
        cfg = BoardConfig(kinds={"intern", "coop", "fulltime"})
        self.assertFalse(keep_job(self._job("Software Engineer New Grad - Summer 2027"), cfg))
        self.assertFalse(keep_job(self._job("Software Engineer New Grad - December 2026"), cfg))

    def test_experienced_full_time_roles_stay_out(self):
        cfg = BoardConfig()
        self.assertFalse(keep_job(self._job("Software Engineer", category="Software"), cfg))
        self.assertFalse(keep_job(self._job("Software Engineer II", source="simplify_newgrad"), cfg))
        self.assertFalse(keep_job(self._job("Senior Software Engineer", source="simplify_newgrad"), cfg))
        self.assertFalse(keep_job(self._job("Staff Software Engineer, New Grad Hiring"), cfg))

    def test_ats_employment_type_marks_an_internship(self):
        job = self._job("Software Engineer", ["Intern"], source="ats", category="Engineering")
        self.assertEqual(classify(job), ("intern", ["unspecified"]))

    def test_cycles_config_narrows_without_changing_classification(self):
        cfg = BoardConfig(cycles={"fall-2027"})
        self.assertTrue(keep_job(self._job("Software Engineer Co-op", ["Fall 2027"]), cfg))
        self.assertFalse(keep_job(self._job("Software Engineer Intern", ["Summer 2027"]), cfg))
        self.assertTrue(keep_job(self._job("Software Engineer Intern", ["Summer 2026"]),
                                 BoardConfig(cycles=set())))

    def test_summer_fall_and_new_grad_rows_do_not_merge(self):
        summer = self._job("Software Engineer Intern", ["Summer 2027"])
        fall = self._job("Software Engineer Co-op", ["Fall 2027"])
        both = self._job("Software Engineer Intern", ["Summer 2027", "Fall 2027"])
        new_grad = self._job("Software Engineer, New Grad")
        undated = self._job("Software Engineer Internship")
        self.assertEqual(len({summer.key, fall.key, new_grad.key}), 3)
        # Summer, undated and multi-season internships keep the key they always had.
        legacy = dedupe_key("Example", "Software Engineer Intern", summer.url)
        self.assertEqual({summer.key, both.key, undated.key}, {legacy})

    def test_rows_stored_under_the_old_key_keep_it(self):
        from scripts.board.store import _title_slug, _slug
        fall = self._job("Software Engineer Co-op", ["Fall 2027"])
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [fall])
            # Simulate a row written before lanes existed, with the user's status on it.
            conn.execute("UPDATE jobs SET key=?, status='EVALUATING'", (fall.legacy_key,))
            conn.commit()
            self.assertEqual(upsert(conn, [fall]), (0, 1))
            rows = conn.execute("SELECT key, status FROM jobs").fetchall()
            self.assertEqual([(r["key"], r["status"]) for r in rows], [(fall.legacy_key, "EVALUATING")])

    def test_fuzzy_match_does_not_merge_a_fall_coop_into_a_summer_intern(self):
        summer = self._job("Software Engineer Intern", ["Summer 2027"], source="simplify")
        fall = Job(source="linkedin", company="Example", title="Software Engineer Co-op - Fall 2027",
                   url="https://www.linkedin.com/jobs/view/1", locations=["New York, NY"], tier=1)
        undated = Job(source="linkedin", company="Example", title="Software Engineer Intern",
                      url="https://www.linkedin.com/jobs/view/2", locations=["New York, NY"], tier=1)
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [summer])
            self.assertEqual(upsert(conn, [fall])[0], 1)      # its own row
            self.assertEqual(upsert(conn, [undated])[0], 0)   # an undated sighting still merges

    def test_board_payload_carries_the_same_classification(self):
        from scripts.board.render import _rows_payload
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [self._job("Software Engineer Co-op", ["Fall 2027"]),
                          self._job("Software Engineer, New Grad")])
            rows = {r["t"]: r for r in _rows_payload(conn)}
            self.assertEqual((rows["Software Engineer Co-op"]["kind"], rows["Software Engineer Co-op"]["cyc"]),
                             ("coop", ["fall-2027"]))
            self.assertEqual(rows["Software Engineer, New Grad"]["kind"], "fulltime")

    def test_retire_drops_stored_off_cycle_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [self._job("Software Engineer Intern", ["Fall 2026"]),
                          self._job("Data Engineer Intern", ["Summer 2027"])])
            retired = retire_filtered(conn, lambda j: keep_job(j, BoardConfig(max_tier=99)))
            self.assertEqual(retired, 1)


class NewGradFeedTests(unittest.TestCase):
    def test_degree_gate_and_source_names(self):
        from scripts.board.sources import DEFAULT_SOURCES, REGISTRY  # noqa: F401
        from scripts.board.sources.simplify import _to_job, bachelors_ok
        self.assertTrue(bachelors_ok({"degrees": ["Bachelor's", "Master's"]}))
        self.assertTrue(bachelors_ok({}))
        self.assertFalse(bachelors_ok({"degrees": ["PhD"]}))
        raw = {"active": True, "company_name": "Acme", "title": "Software Engineer",
               "url": "https://acme.example/1", "locations": ["New York, NY"], "degrees": ["Master's"]}
        self.assertIsNone(_to_job(raw, "simplify_newgrad"))
        for name in ("simplify_newgrad", "vansh_newgrad"):
            self.assertIn(name, REGISTRY)        # still available on demand
            self.assertNotIn(name, DEFAULT_SOURCES)

    def test_scheduled_refreshes_skip_new_grad_feeds_while_paused(self):
        root = Path(__file__).resolve().parents[1] / "scripts"
        for script in ("jobboard_hourly.sh", "jobboard_daily.sh"):
            self.assertNotIn("newgrad", (root / script).read_text(), script)


class SpeedyApplyTests(unittest.TestCase):
    README = (
        "| Company | Position | Location | Salary | Posting | Age |\n|---|---|---|---|---|---|\n"
        '| <a href="https://acme.example"><strong>Acme</strong></a> | Software Engineering Intern - Fall 2027 Co-op '
        '| New York, NY | $50/hr | <a href="https://jobs.acme.example/1"><img alt="Apply"/></a> | 3d |\n'
        "| Company | Position | Location | Posting | Age |\n|---|---|---|---|---|\n"
        '| <a href="https://b.example"><strong>B &amp; Co</strong></a> | Data Science Intern | Remote '
        '| <a href="https://b.example/jobs/2"><img alt="Apply"/></a> | 12d |\n'
    )

    def test_parses_both_table_shapes(self):
        from scripts.board.sources.speedyapply import parse
        jobs = parse(self.README, now=1_800_000_000)
        self.assertEqual([(j.company, j.url) for j in jobs],
                         [("Acme", "https://jobs.acme.example/1"), ("B & Co", "https://b.example/jobs/2")])
        self.assertEqual(jobs[0].date_posted, 1_800_000_000 - 3 * 86400)
        self.assertEqual(classify(jobs[0]), ("coop", ["fall-2027"]))

    def test_unparseable_readme_reports_failure(self):
        from scripts.board.sources import speedyapply
        with patch.object(speedyapply.urllib.request, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b"# moved"
            result = speedyapply.fetch(BoardConfig())
        self.assertFalse(result.ok)


class NotInterestedTests(unittest.TestCase):
    """No product/program management, business roles, or grad-degree-only roles, from any feed."""

    def _keep(self, title, source="linkedin", category=None):
        return keep_job(Job(source=source, company="Example", title=title,
                            url="https://example.com/1", locations=["New York, NY"],
                            category=category, tier=1), BoardConfig())

    def test_product_and_program_roles_are_dropped_even_from_simplify(self):
        for title in ("Product Manager Intern", "Technical Product Management Intern",
                      "Product Manager, Machine Learning Intern", "Technical Program Manager Intern"):
            self.assertFalse(self._keep(title, source="simplify"), title)
        self.assertFalse(self._keep("Associate Intern", source="simplify", category="Product"))

    def test_engineering_roles_that_mention_product_stay(self):
        self.assertTrue(self._keep("Product Engineer Intern", category="Software"))
        self.assertTrue(self._keep("Software Engineer Intern, Product"))

    def test_business_roles_drop_unless_clearly_software(self):
        self.assertFalse(self._keep("Business Analyst Intern", source="simplify"))
        self.assertFalse(self._keep("Strategy & Operations Intern", source="simplify"))
        self.assertTrue(self._keep("Financial Software Engineer Intern"))

    def test_grad_degree_roles_drop_unless_a_bachelors_is_named(self):
        for title in ("Research Intern - PhD", "Machine Learning Intern (MS/PhD)",
                      "Data Science Intern, Graduate Student", "Software Engineer Intern - Masters"):
            self.assertFalse(self._keep(title, source="simplify"), title)
        self.assertTrue(self._keep("Software Engineering Intern (BS/MS)"))


class WebAgentToolsTests(unittest.TestCase):
    def test_scan_merges_sources_dedupes_and_filters_by_age(self):
        import scripts.scan as scan_mod
        from scripts.board.sources import SourceResult

        now = 1_800_000_000

        def job(source, title, url, posted):
            return Job(source=source, company="Acme", title=title, url=url, locations=["New York, NY"],
                       terms=["Summer 2027"], date_posted=posted, tier=1, distance_mi=31,
                       place_label="New York, NY")

        fake = {
            "a": lambda cfg: SourceResult("a", True, [job("simplify", "Software Engineer Intern",
                                                          "https://x.example/1", now - 3600)], 1),
            "b": lambda cfg: SourceResult("b", True, [job("vansh", "Software Engineer Intern",
                                                          "https://x.example/1?utm_source=v", now - 3600),
                                                      job("vansh", "Data Engineer Intern",
                                                          "https://x.example/2", now - 30 * 86400)], 2),
        }
        with patch.dict(scan_mod.REGISTRY, fake, clear=True):
            report = scan_mod.scan(["a", "b"], BoardConfig(), since_hours=48, now=now)
        self.assertEqual(report["count"], 1)  # duplicate merged, 30-day-old row dropped
        self.assertEqual(report["jobs"][0]["sources"], ["a", "b"])
        self.assertEqual(report["jobs"][0]["cycle"], "Summer 2027")
        self.assertEqual([h["source"] for h in report["sources"]], ["a", "b"])

    def test_web_catalog_urls_and_committed_boards(self):
        from scripts.board import web_catalog
        from scripts.board.sources import ats

        self.assertEqual(web_catalog.board_urls("greenhouse", "global", "acme")["api"],
                         "https://boards-api.greenhouse.io/v1/boards/acme/jobs")
        self.assertNotIn("api", web_catalog.board_urls("workday", "us", "acme.wd5.myworkdayjobs.com|acme|Careers"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "boards.json"
            path.write_text('{"boards": [{"vendor": "lever", "region": "global", "board": "acme", "company": "Acme"}]}')
            self.assertEqual(ats.committed_boards(path), {("lever", "global", "acme"): "Acme"})
            self.assertEqual(ats.committed_boards(Path(directory) / "missing.json"), {})


class AppliedTrackingTests(unittest.TestCase):
    """Applied jobs stay reachable and carry their own timeline."""

    def _setup(self, directory):
        conn = connect(Path(directory) / "board.db")
        job = Job(source="simplify", company="Example", title="Software Engineer Intern",
                  url="https://jobs.lever.co/example/abc", locations=["New York, NY"],
                  tier=1, distance_mi=31, place_label="New York, NY")
        upsert(conn, [job])
        return conn, conn.execute("SELECT key FROM jobs").fetchone()["key"]

    def test_applied_at_comes_from_the_status_history(self):
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            self.assertEqual(applied_at_map(conn), {})
            set_status(conn, key, "APPLIED")
            self.assertIn(key, applied_at_map(conn))

    def test_applied_at_keeps_the_first_submission(self):
        """Re-marking, or moving on to OA, must not rewrite when you applied."""
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            set_status(conn, key, "APPLIED")
            first = applied_at_map(conn)[key]
            set_status(conn, key, "OA")
            set_status(conn, key, "APPLIED")
            self.assertEqual(applied_at_map(conn)[key], first)

    def test_applied_rows_reach_the_rendered_payload(self):
        from scripts.board.render import _rows_payload
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            set_status(conn, key, "APPLIED")
            row = _rows_payload(conn)[0]
            self.assertIsNotNone(row["appliedAt"])
            self.assertEqual(row["st"], "APPLIED")

    def test_skip_reason_reaches_the_board_and_is_highlighted(self):
        from scripts.board.render import _rows_payload
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            reason = "Requires current PhD enrollment."
            save_artifacts(conn, key, fit_score=20, decision_reason=reason)
            set_status(conn, key, "WITHDRAWN")
            self.assertEqual(_rows_payload(conn)[0]["decision"], reason)
            output = Path(directory) / "board.html"
            render(conn, output)
            html = output.read_text()
            self.assertIn("Do not apply", html)
            self.assertIn(reason, html)

    def test_applied_chip_is_not_vetoed_by_the_active_view(self):
        """The Applied chip returned nothing because View=Active filtered first."""
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            set_status(conn, key, "APPLIED")
            output = Path(directory) / "board.html"
            render(conn, output)
            html = output.read_text()
            self.assertIn('state.chip === "applied" || state.chip === "followup"', html)
            self.assertIn('if (!chipWantsApplied){', html)

    def test_board_exposes_follow_up_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            set_status(conn, key, "APPLIED")
            save_recruiter(conn, key, name="Jane", status="messaged")
            output = Path(directory) / "board.html"
            render(conn, output)
            html = output.read_text()
            self.assertIn("needsFollowUp", html)
            self.assertIn('["followup","Follow up"]', html)
            self.assertIn('"APPLIED":"Submitted.', html)
            self.assertIn("Jane", html)


class ResumeRequestTests(unittest.TestCase):
    """The Tailor button is a handoff: a human pick an agent can read back."""

    def _setup(self, directory):
        conn = connect(Path(directory) / "board.db")
        upsert(conn, [Job(source="simplify", company="Example",
                          title="Software Engineer Intern",
                          url="https://jobs.lever.co/example/abc",
                          locations=["New York, NY"], tier=1, distance_mi=31,
                          place_label="New York, NY")])
        return conn, conn.execute("SELECT key FROM jobs").fetchone()["key"]

    def test_request_is_recorded_and_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            self.assertEqual(resume_requests(conn), [])
            self.assertTrue(request_resume(conn, key))
            pending = resume_requests(conn)
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["key"], key)
            self.assertIsNotNone(pending[0]["resume_requested_at"])

    def test_request_can_be_withdrawn(self):
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            request_resume(conn, key)
            self.assertTrue(request_resume(conn, key, False))
            self.assertEqual(resume_requests(conn), [])

    def test_a_fulfilled_request_drops_off_the_pending_list(self):
        """The list is work outstanding, not history."""
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            request_resume(conn, key)
            conn.execute("UPDATE jobs SET resume_pdf_path=? WHERE key=?",
                         ("output/Example_Resume.pdf", key))
            conn.commit()
            self.assertEqual(resume_requests(conn), [])
            self.assertEqual(len(resume_requests(conn, pending_only=False)), 1)

    def test_requests_are_ordered_oldest_first(self):
        with tempfile.TemporaryDirectory() as directory:
            conn, first = self._setup(directory)
            upsert(conn, [Job(source="simplify", company="Second",
                              title="Software Engineer Intern",
                              url="https://jobs.lever.co/second/xyz",
                              locations=["New York, NY"], tier=1, distance_mi=31,
                              place_label="New York, NY")])
            second = conn.execute("SELECT key FROM jobs WHERE company='Second'").fetchone()["key"]
            request_resume(conn, second)
            conn.execute("UPDATE jobs SET resume_requested_at=? WHERE key=?", (1, first))
            conn.commit()
            self.assertEqual([r["key"] for r in resume_requests(conn)], [first, second])

    def test_unknown_job_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            conn, _ = self._setup(directory)
            self.assertFalse(request_resume(conn, "nosuchjob"))

    def test_board_renders_the_tailor_control(self):
        with tempfile.TemporaryDirectory() as directory:
            conn, key = self._setup(directory)
            request_resume(conn, key)
            output = Path(directory) / "board.html"
            render(conn, output)
            html = output.read_text()
            self.assertIn("data-tailor=", html)
            self.assertIn("/api/request-resume", html)
            self.assertIn('["tailor","Tailor queue"]', html)
            self.assertIn('"reqAt":', html)



class SameTitleTests(unittest.TestCase):
    """One feed listing one title at several links is several jobs."""

    def _job(self, url, title="Software Engineer Intern", source="simplify"):
        return Job(source=source, company="Parsons", title=title, url=url,
                   locations=["Huntsville, AL"], tier=3)

    def test_same_title_different_links_are_separate_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [self._job("https://p.example/a")])
            upsert(conn, [self._job("https://p.example/a"), self._job("https://p.example/b?src=x")])
            urls = sorted(r["url"] for r in conn.execute("SELECT url FROM jobs"))
            self.assertEqual(urls, ["https://p.example/a", "https://p.example/b?src=x"])
            # A rescan keeps both rows instead of swapping them.
            upsert(conn, [self._job("https://p.example/b?src=x"), self._job("https://p.example/a")])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 2)

    def test_near_identical_titles_in_one_feed_stay_apart(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [self._job("https://g.example/1", "AI Evaluation & Benchmarking Intern")])
            upsert(conn, [self._job("https://g.example/2", "AI Evaluation & Benchmarking Intern - AGI")])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 2)


    def test_relisting_at_a_new_link_gets_its_own_date(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            old = self._job("https://d.example/old")
            old.date_posted = 1_788_000_000
            upsert(conn, [old])
            new = self._job("https://d.example/new")
            new.date_posted = 1_792_000_000
            upsert(conn, [new])
            self.assertEqual(conn.execute("SELECT date_posted FROM jobs").fetchone()[0], 1_792_000_000)

    def test_one_requisition_on_two_sites_keeps_its_date(self):
        # Disney lists each job on two Workday sites; "Posted Today" must not re-stamp it as now.
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            site = lambda name, posted: Job(
                source="ats", company="Disney", title="Technology Intern", url=f"https://d.wd5.example/{name}/job/x_1",
                date_posted=posted, ats_vendor="workday", ats_board=name, ats_requisition_id="1", tier=3)
            upsert(conn, [site("careerdc", 1_788_000_000)])
            upsert(conn, [site("career", 1_792_000_000), site("careerdc", 1_792_000_000)])
            posted, first_seen = conn.execute("SELECT date_posted, first_seen FROM jobs").fetchone()
            self.assertLessEqual(posted, first_seen)


    def test_link_id_keeps_job_ids_in_the_query(self):
        from scripts.board.store import link_id
        self.assertNotEqual(link_id("https://d2l.com/jobs/?job_id=1"), link_id("https://d2l.com/jobs/?job_id=2"))
        self.assertEqual(link_id("https://x.com/j/1?utm_source=a"), link_id("https://x.com/j/1/"))


if __name__ == "__main__":
    unittest.main()



class BoardHealthTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path, self.report = self.dir / "h.json", self.dir / "h.md"
        self.sent = []

    def run_once(self, outcomes, now):
        return board_health.record("ats", outcomes, path=self.path, report_path=self.report, now=now,
                                   notify=lambda *a: self.sent.append(a))

    def o(self, rows, error=None, board="acme"):
        return board_health.Outcome("greenhouse", board, "Acme", "global", rows, error)

    def test_down_then_failing_alerts_once_then_recovers(self):
        import urllib.error
        err = urllib.error.HTTPError("u", 404, "nf", {}, None)
        self.assertEqual(self.run_once([self.o(5)], 1), {})
        self.assertEqual(self.run_once([self.o(None, err)], 2), {})
        state = json.loads(self.path.read_text())["greenhouse:acme"]
        self.assertEqual(state["state"], "down")
        self.assertIn("Acme", self.report.read_text())
        self.assertEqual(self.run_once([self.o(None, err)], 3), {"failing": ["greenhouse:acme"]})
        self.assertEqual(self.run_once([self.o(None, err)], 4), {})  # no repeat alert
        self.assertIn("not found (404)", json.loads(self.path.read_text())["greenhouse:acme"]["cause"])
        self.assertEqual(self.run_once([self.o(3)], 5), {"recovered": ["greenhouse:acme"]})
        self.assertEqual(len(self.sent), 2)

    def test_quiet_after_two_empty_runs(self):
        self.run_once([self.o(4)], 1)
        self.assertEqual(self.run_once([self.o(0)], 2), {})
        self.assertEqual(self.run_once([self.o(0)], 3), {"quiet": ["greenhouse:acme"]})

    def test_throttled_is_not_a_failure(self):
        from scripts.board.sources.ats import Throttled
        self.run_once([self.o(None, Throttled("429"))], 1)
        self.run_once([self.o(None, Throttled("429"))], 2)
        self.assertEqual(json.loads(self.path.read_text())["greenhouse:acme"]["state"], "throttled")
        self.assertEqual(self.sent, [])

    def test_local_outage_counts_nothing(self):
        import urllib.error
        outs = [self.o(None, urllib.error.URLError("no route"), board=f"b{i}") for i in range(12)]
        events = self.run_once(outs, 1)
        self.assertIn("outage", events)
        self.assertFalse(self.path.exists())

    def test_recheck_retries_only_down_boards(self):
        from scripts.board.sources import ats
        import urllib.error
        err = urllib.error.HTTPError("u", 500, "x", {}, None)
        self.run_once([self.o(None, err, board="dead"), self.o(2, board="fine")], 1)
        calls = []

        def fake(token, company, region):
            calls.append(token)
            raise err

        with patch.dict(ats.FETCHERS, {"greenhouse": fake}):
            checked, events = board_health.recheck(path=self.path, report_path=self.report,
                                                   notify=lambda *a: None, online=lambda: True)
        self.assertEqual((checked, calls), (1, ["dead"]))
        self.assertEqual(events, {"failing": ["greenhouse:dead"]})


class DiagnoseTests(unittest.TestCase):
    def test_names_workday_422_and_oracle_outage(self):
        import urllib.error
        from email.message import Message
        from scripts.board.sources.f500 import diagnose
        self.assertIn("site name", diagnose(urllib.error.HTTPError("u", 422, "x", Message(), None)))
        headers = Message()
        headers["x-oracle-rats-data"] = "unplanned-outage"
        self.assertIn("vendor outage", diagnose(urllib.error.HTTPError("u", 302, "x", headers, None)))
class DescribeSelectionTests(unittest.TestCase):
    def test_only_recent_unapplied_jobs_need_descriptions(self):
        from scripts.board.store import needing_description
        now = int(time.time())
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            job = lambda name, posted: Job(source="simplify", company=name, title="Software Engineer Intern",
                                           url=f"https://jobs.lever.co/{name}/1", locations=["New York, NY"],
                                           tier=1, distance_mi=31, place_label="New York, NY", date_posted=posted)
            upsert(conn, [job("Fresh", now - 86400), job("Old", now - 30 * 86400), job("Applied", now - 86400)])
            key = conn.execute("SELECT key FROM jobs WHERE company='Applied'").fetchone()["key"]
            set_status(conn, key, "APPLIED")
            self.assertEqual([r["company"] for r in needing_description(conn, 10)], ["Fresh"])
            self.assertEqual(len(needing_description(conn, 10, max_age_days=60)), 2)
class WorkerTests(unittest.TestCase):
    def test_wait_keeps_starts_apart_and_never_negative(self):
        from scripts.jobboard_worker import wait_after
        self.assertEqual(wait_after(900, 180), 720)
        self.assertEqual(wait_after(3600, 5400), 0)

    def test_lanes_run_independently_and_render_after_each(self):
        import threading as th
        from scripts import jobboard_worker as w
        calls, lock = [], th.Lock()

        def runner(lane, args):
            with lock:
                calls.append((lane, args[0]))

        lanes = [w.Lane("fast", ["ats"], every=0), w.Lane("slow", ["career_pages"], every=3600)]
        worker = w.Worker(lanes=lanes, runner=runner)
        worker.start()
        time.sleep(0.2)
        worker.stop.set()
        refreshes = [lane for lane, cmd in calls if cmd == "refresh"]
        self.assertGreater(refreshes.count("fast"), 1)  # fast lane keeps going
        self.assertEqual(refreshes.count("slow"), 1)    # slow lane waits its hour
        self.assertIn(("slow", "render"), calls)
        self.assertEqual(sum(1 for _, cmd in calls if cmd == "autoqueue"), 1)  # hourly, not per lane
