from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.board import discover
from scripts.board.sources import jobspy_source as jobspy
from scripts.board.store import Job, connect, insights, set_status, upsert


def setUpModule():
    from scripts.board import geo
    geo.PRIMARY_STATE, geo.SECONDARY_STATE = "NJ", "NY"


def _ats_job(**overrides) -> Job:
    values = dict(source="ats", company="Acme Robotics", title="Software Engineer Intern",
                  url="https://boards.greenhouse.io/acme/jobs/1", locations=["New York, NY"],
                  tier=1, distance_mi=31, place_label="New York, NY",
                  ats_vendor="greenhouse", ats_board="acme", ats_requisition_id="1")
    values.update(overrides)
    return Job(**values)


class JobSpyTests(unittest.TestCase):
    def test_prefers_employer_link_and_marks_remote(self):
        job = jobspy.to_job({"company": "Siemens", "title": "Python Backend Developer Intern",
                             "location": "Princeton, NJ, USA", "url": "https://www.indeed.com/viewjob?jk=1",
                             "direct": "https://jobs.siemens.com/job/1", "posted": "2026-10-24",
                             "remote": True, "description": "Build things."})
        self.assertEqual(job.url, "https://jobs.siemens.com/job/1")
        self.assertEqual(job.tier, 0)
        self.assertIn("Remote in USA", job.locations)
        self.assertIsNotNone(job.date_posted)

    def test_rows_missing_identity_are_dropped(self):
        self.assertIsNone(jobspy.to_job({"company": "", "title": "Intern", "url": "x"}))

    def test_missing_interpreter_reports_blocked(self):
        with patch.object(jobspy, "PYTHON", Path("/nonexistent/python")):
            result = jobspy.fetch(None)
        self.assertFalse(result.ok)
        self.assertIn("interpreter missing", result.note)


class DiscoverBoardsTests(unittest.TestCase):
    def test_slugs_drop_generic_tail(self):
        self.assertEqual(discover.slugs("Palantir Technologies"),
                         ["palantirtechnologies", "palantir-technologies", "palantir"])
        self.assertEqual(discover.slugs("Stripe, Inc."), ["stripe"])

    def test_greenhouse_board_must_carry_the_company_name(self):
        def fake_get(url):
            if "greenhouse" in url:
                return {"name": "Apex Fintech Solutions"}
            return None
        with patch.object(discover, "_get", side_effect=fake_get):
            self.assertIsNone(discover.probe("Apex Clean Energy"))
            self.assertEqual(discover.probe("Apex Fintech Solutions"), ("greenhouse", "apexfintechsolutions"))

    def test_lever_board_must_mention_the_company(self):
        def fake_get(url):
            if "lever" in url:
                return [{"text": "Engineer", "descriptionPlain": "Join Palantir to build software."}]
            return None
        with patch.object(discover, "_get", side_effect=fake_get):
            self.assertEqual(discover.probe("Palantir Technologies"), ("lever", "palantirtechnologies"))
            self.assertIsNone(discover.probe("Anduril Industries"))

    def test_run_records_misses_and_skips_known_and_recent(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [_ats_job(source="simplify", company="Found Co", url="https://x.com/1",
                                   ats_vendor=None, ats_board=None, ats_requisition_id=None),
                          _ats_job(source="simplify", company="Missing Co", url="https://x.com/2",
                                   title="Data Science Intern", ats_vendor=None, ats_board=None,
                                   ats_requisition_id=None),
                          _ats_job(source="simplify", company="Known Co", url="https://x.com/3",
                                   title="ML Intern", ats_vendor=None, ats_board=None,
                                   ats_requisition_id=None)])
            hits = {"Found Co": ("ashby", "foundco")}
            with patch.object(discover, "probe", side_effect=lambda c: hits.get(c)) as probe:
                found = discover.run(conn, {"known"}, workers=1)
                self.assertEqual(found, [("Found Co", "ashby", "foundco")])
                self.assertEqual({call.args[0] for call in probe.call_args_list}, {"Found Co", "Missing Co"})
                probe.reset_mock()
                discover.run(conn, {"known"}, workers=1)
                probe.assert_not_called()  # both probed within RETRY_DAYS
            self.assertEqual(discover.found_boards(conn), {("ashby", "global", "foundco"): "Found Co"})


class RepostTests(unittest.TestCase):
    def test_closed_listing_that_returns_counts_as_reopened(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            upsert(conn, [_ats_job()])
            conn.execute("UPDATE jobs SET active=0")
            upsert(conn, [_ats_job()])
            self.assertEqual(conn.execute("SELECT reopened, active FROM jobs").fetchone()[:], (1, 1))

    def test_search_sample_returning_is_not_a_repost(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            sample = _ats_job(source="jobspy", url="https://www.indeed.com/viewjob?jk=9",
                              ats_vendor=None, ats_board=None, ats_requisition_id=None)
            upsert(conn, [sample])
            conn.execute("UPDATE jobs SET active=0")
            upsert(conn, [sample])
            self.assertEqual(conn.execute("SELECT reopened FROM jobs").fetchone()[0], 0)


class InsightsTests(unittest.TestCase):
    def test_groups_positive_rejected_and_silent(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = connect(Path(directory) / "board.db")
            jobs = [_ats_job(url=f"https://boards.greenhouse.io/acme/jobs/{i}", ats_requisition_id=str(i),
                             title=f"Software Engineer Intern {name}")
                    for i, name in enumerate(["Alpha", "Beta", "Gamma"])]
            upsert(conn, jobs)
            keys = [row[0] for row in conn.execute("SELECT key FROM jobs ORDER BY ats_requisition_id")]
            for key in keys:
                set_status(conn, key, "APPLIED")
            set_status(conn, keys[0], "INTERVIEW")
            set_status(conn, keys[1], "REJECTED")
            later = int(time.time()) + 30 * 86400
            data = insights(conn, now=later)
            ats = data["ats"][0]
            self.assertEqual((ats["group"], ats["applied"], ats["positive"], ats["rejected"], ats["silent"]),
                             ("greenhouse", 3, 1, 1, 1))
            self.assertEqual(ats["rate"], 33.3)


class McpServerTests(unittest.TestCase):
    def setUp(self):
        import scripts.board_mcp as mcp
        self.mcp = mcp
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = connect(Path(self.tmp.name) / "board.db")
        upsert(self.conn, [_ats_job()])
        self.key = self.conn.execute("SELECT key FROM jobs").fetchone()[0]

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, arguments=None):
        reply = self.mcp.handle(self.conn, {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                            "params": {"name": name, "arguments": arguments or {}}})
        return reply["result"]

    def test_initialize_and_list(self):
        init = self.mcp.handle(self.conn, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                           "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        tools = self.mcp.handle(self.conn, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertIn("search_jobs", {t["name"] for t in tools["result"]["tools"]})
        self.assertIsNone(self.mcp.handle(self.conn, {"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_search_get_and_set_status(self):
        found = json.loads(self.call("search_jobs", {"query": "acme intern", "max_tier": 1})["content"][0]["text"])
        self.assertEqual([j["key"] for j in found], [self.key])
        job = json.loads(self.call("get_job", {"key": self.key})["content"][0]["text"])
        self.assertEqual(job["company"], "Acme Robotics")
        self.call("set_status", {"key": self.key, "status": "applied"})
        applied = json.loads(self.call("search_jobs", {"status": "APPLIED"})["content"][0]["text"])
        self.assertEqual(len(applied), 1)

    def test_errors_are_reported_not_raised(self):
        self.assertTrue(self.call("get_job", {"key": "missing"})["isError"])
        self.assertTrue(self.call("set_status", {"key": self.key, "status": "HIRED?"})["isError"])
        unknown = self.mcp.handle(self.conn, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                              "params": {"name": "nope"}})
        self.assertEqual(unknown["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
