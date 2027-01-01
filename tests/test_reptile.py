import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

import requests
from icalendar import Calendar
from reptile import BangumiAPIError, data
from pojo import project

ROOT = Path(__file__).resolve().parents[1]


def response(status=200, payload=None, body=None, retry_after=None):
    result = requests.Response()
    result.status_code = status
    result._content = body if body is not None else json.dumps(payload).encode()
    if retry_after is not None:
        result.headers["Retry-After"] = retry_after
    return result


def page(records, total=None, offset=0):
    return response(payload={"data": records, "offset": offset, "limit": 100,
                             "total": len(records) if total is None else total})


def subject(id=123):
    return {"subject_id": id, "subject": {"name": "Title", "name_cn": "标题", "short_summary": "synopsis"}}


def episode(n=1):
    return {"airdate": "2026-12-29", "name": "Episode", "name_cn": "第1集", "ep": n, "id": 1000+n, "type": 0}


class ClientTests(unittest.TestCase):
    @patch("reptile.time.sleep")
    @patch("reptile.requests.get")
    def test_retries_non_json_http_503_and_timeout(self, get, sleep):
        get.side_effect = [response(body=b"<html>bad gateway</html>"), response(503),
                           requests.exceptions.Timeout(), page([episode()])]
        client = data("fixture")
        client.subjects = [project(id=123)]
        client.geteps()
        self.assertEqual(client.epdict[123][0].ep, 1)
        self.assertEqual(get.call_count, 4)
        self.assertEqual(sleep.call_count, 3)
        self.assertEqual(get.call_args.kwargs["timeout"], (5, 25))
        self.assertNotIn("Cookie", get.call_args.kwargs["headers"])

    @patch("reptile.time.sleep")
    @patch("reptile.requests.get")
    def test_429_respects_retry_after(self, get, sleep):
        get.side_effect = [response(429, retry_after="12"), page([subject()])]
        client = data("fixture")
        client.getsubjects()
        self.assertEqual(client.subjects[0].id, 123)
        sleep.assert_called_once_with(12)

    @patch("reptile.time.sleep")
    @patch("reptile.requests.get")
    def test_non_retryable_unauthorized(self, get, sleep):
        get.return_value = response(401)
        with self.assertRaisesRegex(BangumiAPIError, "HTTP 401"):
            data("fixture").getsubjects()
        self.assertEqual(get.call_count, 1)
        sleep.assert_not_called()

    @patch("reptile.time.sleep")
    @patch("reptile.requests.get")
    def test_retry_after_above_limit_stops(self, get, sleep):
        get.return_value = response(429, retry_after="120")
        with self.assertRaisesRegex(BangumiAPIError, "retry interval"):
            data("fixture").getsubjects()
        self.assertEqual(get.call_count, 1)
        sleep.assert_not_called()

    @patch("reptile.requests.get")
    def test_paginated_collections_and_episodes(self, get):
        get.side_effect = [page([subject(123)], total=2), page([subject(456)], total=2, offset=1),
                           page([episode(1)], total=2), page([episode(2)], total=2, offset=1),
                           page([episode(3)])]
        client = data("fixture")
        client.getsubjects()
        client.geteps()
        self.assertEqual([p.id for p in client.subjects], [123, 456])
        self.assertEqual([e.ep for e in client.epdict[123]], [1, 2])
        self.assertEqual(client.epdict[456][0].ep, 3)
        self.assertEqual([call.kwargs["params"]["offset"] for call in get.call_args_list], [0, 1, 0, 1, 0])

    @patch("reptile.requests.get")
    def test_incomplete_pagination_rejected(self, get):
        get.side_effect = [page([subject()], total=2), page([], total=2, offset=1)]
        client = data("fixture")
        with self.assertRaisesRegex(BangumiAPIError, "incomplete page"):
            client.getsubjects()
        self.assertEqual(client.subjects, [])

    @patch("reptile.time.sleep")
    @patch("reptile.requests.get")
    def test_invalid_data_shape_retries_then_errors(self, get, sleep):
        get.return_value = response(payload={"data": {"unexpected": True}, "total": 1, "offset": 0})
        with self.assertRaisesRegex(BangumiAPIError, "invalid paginated response after 4 attempts"):
            data("fixture").getsubjects()
        self.assertEqual(get.call_count, 4)

    @patch("reptile.time.sleep")
    @patch("reptile.requests.get")
    def test_main_keeps_published_calendar_when_later_subject_fails(self, get, sleep):
        get.side_effect = [page([subject(123), subject(456)]), page([episode()])] + [response(body=b"bad")] * 4
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            old = b"previous published calendar"
            (path / "target.ics").write_bytes(old)
            (path / "BEGIN:VCALENDAR.ics").write_bytes((ROOT / "BEGIN:VCALENDAR.ics").read_bytes())
            cwd = Path.cwd()
            try:
                os.chdir(path)
                with patch.dict(os.environ, {"USERID": "fixture"}), self.assertRaises(BangumiAPIError):
                    runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
                self.assertEqual((path / "target.ics").read_bytes(), old)
            finally:
                os.chdir(cwd)

    @patch("reptile.requests.get")
    def test_main_writes_valid_calendar_with_stable_uid(self, get):
        get.side_effect = [page([subject()]), page([episode()])]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "BEGIN:VCALENDAR.ics").write_bytes((ROOT / "BEGIN:VCALENDAR.ics").read_bytes())
            cwd = Path.cwd()
            try:
                os.chdir(path)
                with patch.dict(os.environ, {"USERID": "fixture"}):
                    runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
                cal = Calendar.from_ical((path / "target.ics").read_bytes())
                events = cal.walk("vevent")
                self.assertEqual(len(events), 1)
                self.assertEqual(str(events[0]["uid"]), "123-1-fixture")
                self.assertEqual(str(events[0]["summary"]), "标题 1")
            finally:
                os.chdir(cwd)
