import os
from datetime import date, datetime, timezone
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from icalendar import Calendar
from test_reptile import ROOT, page, subject


def api_episode(record_id, number, kind=0, airdate="2026-12-29", name="Episode"):
    return {"id": record_id, "ep": number, "type": kind, "airdate": airdate,
            "name": name, "name_cn": name}


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        (self.path / "BEGIN:VCALENDAR.ics").write_bytes((ROOT / "BEGIN:VCALENDAR.ics").read_bytes())
        self.cwd = Path.cwd()
        os.chdir(self.path)
        self.addCleanup(os.chdir, self.cwd)
        self.target = self.path / "target.ics"
        self.t1 = datetime(2026, 12, 29, 1, 2, 3, tzinfo=timezone.utc)
        self.t2 = datetime(2027, 1, 1, 2, 3, 4, tzinfo=timezone.utc)
        self.t3 = datetime(2027, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

    def generate(self, records, stamp):
        with patch("reptile.requests.get", side_effect=[page([subject()]), page(records)]):
            with patch.dict(os.environ, {"USERID": "fixture"}), patch("iCal._utc_now", return_value=stamp):
                runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
        return Calendar.from_ical(self.target.read_bytes())

    def events(self, cal):
        return {str(e["UID"]): e for e in cal.walk("VEVENT")}

    def test_zero_and_special_records_keep_unique_ids_even_if_order_dates_change(self):
        original = [
            api_episode(10, 1),
            api_episode(11, 0, 4, "2026-12-27", "PV 1"),
            api_episode(12, 0, 4, "2026-12-28", "PV 2"),
            api_episode(13, 1, 1, "2026-12-29", "SP 1"),
        ]
        events = self.events(self.generate(original, self.t1))
        self.assertEqual(set(events), {
            "123-1-fixture", "123-episode-11-fixture", "123-episode-12-fixture",
            "123-episode-13-fixture",
        })
        changed = [original[2], dict(original[1], airdate="2027-01-03"), original[0]]
        updated = self.events(self.generate(changed, self.t2))
        self.assertEqual(set(updated), {
            "123-1-fixture", "123-episode-11-fixture", "123-episode-12-fixture",
        })
        self.assertEqual(updated["123-episode-11-fixture"].decoded("DTSTART"), date(2027, 1, 3))
        self.assertEqual(updated["123-episode-11-fixture"].decoded("DTSTAMP"), self.t2)
        self.assertEqual(updated["123-episode-12-fixture"].decoded("DTSTAMP"), self.t1)

    def test_duplicate_main_numbers_have_distinct_stable_record_ids(self):
        cal = self.generate([api_episode(20, 1), api_episode(21, 1), api_episode(22, 2)], self.t1)
        self.assertEqual(set(self.events(cal)), {"123-episode-20-fixture", "123-episode-21-fixture", "123-2-fixture"})

    def test_duplicate_record_refused_before_overwriting_calendar(self):
        self.generate([api_episode(10, 1)], self.t1)
        old = self.target.read_bytes()
        with self.assertRaises(ValueError):
            self.generate([api_episode(20, 0, 4), api_episode(20, 0, 4)], self.t2)
        self.assertEqual(self.target.read_bytes(), old)

    def test_no_change_keeps_file_byte_identical_and_uses_utc_datetime(self):
        records = [api_episode(10, 1), api_episode(11, 2)]
        events = self.events(self.generate(records, self.t1))
        self.assertEqual(events["123-1-fixture"].decoded("DTSTAMP"), self.t1)
        self.assertEqual(events["123-1-fixture"].decoded("DTSTART"), date(2026, 12, 29))
        self.assertIn(b"DTSTAMP:20261229T010203Z", self.target.read_bytes())
        old = self.target.read_bytes()
        self.generate(list(reversed(records)), self.t2)
        self.assertEqual(self.target.read_bytes(), old)
        self.generate(records, self.t3)
        self.assertEqual(self.target.read_bytes(), old)

    def test_changed_event_updates_only_its_stamp_and_deleted_event_is_removed(self):
        initial = [api_episode(10, 1), api_episode(11, 2), api_episode(12, 3)]
        self.generate(initial, self.t1)
        changed = [initial[0], dict(initial[1], name="Updated", name_cn="Updated")]
        updated = self.events(self.generate(changed, self.t2))
        self.assertEqual(updated["123-1-fixture"].decoded("DTSTAMP"), self.t1)
        self.assertEqual(updated["123-2-fixture"].decoded("DTSTAMP"), self.t2)
        self.assertNotIn("123-3-fixture", updated)
        self.assertIn("Updated", str(updated["123-2-fixture"]["DESCRIPTION"]))
        old = self.target.read_bytes()
        self.generate(changed, self.t3)
        self.assertEqual(self.target.read_bytes(), old)

    def test_legacy_date_only_stamp_migrates_once(self):
        records = [api_episode(10, 1)]
        cal = self.generate(records, self.t1)
        event = cal.walk("VEVENT")[0]
        event.pop("DTSTAMP")
        event.add("DTSTAMP", date(2026, 12, 29), parameters={"VALUE": "DATE"})
        self.target.write_bytes(cal.to_ical())
        updated = self.events(self.generate(records, self.t2))
        self.assertEqual(updated["123-1-fixture"].decoded("DTSTAMP"), self.t2)
        old = self.target.read_bytes()
        self.generate(records, self.t3)
        self.assertEqual(self.target.read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
