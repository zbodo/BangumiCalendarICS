from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import tempfile

from icalendar import Calendar, Event


def _event_content(event):
    """Canonical event content, excluding only its revision timestamp."""
    component = deepcopy(event)
    component.pop("DTSTAMP", None)
    return component.to_ical()


def _calendar_content(calendar):
    """Ignore event order and revision timestamps, not actual event data."""
    component = deepcopy(calendar)
    component.subcomponents = []
    return (
        component.to_ical(),
        sorted(_event_content(item) if item.name == "VEVENT" else item.to_ical()
               for item in calendar.subcomponents),
    )


def _utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def _valid_stamp(event):
    stamp = event.get("DTSTAMP")
    value = getattr(stamp, "dt", None)
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


class iCal:
    def __init__(self):
        self.cal = Calendar.from_ical(Path("BEGIN:VCALENDAR.ics").read_bytes())

    def display(self):
        print(self.cal.to_ical().decode("utf-8").replace("\r\n", "\n").strip())
        return self

    def setEvent(self, summary, time, uuid, descripion):
        event = Event()
        event.add("dtstamp", _utc_now())
        event.add("uid", uuid)
        event.add("dtstart", time, parameters={"VALUE": "DATE"})
        event.add("class", "PUBLIC")
        event.add("summary", summary)
        event.add("TRANSP", "TRANSPARENT")
        event.add("description", descripion)
        event.add("X-APPLE-UNIVERSAL-ID", "42902458-1dd4-5105-04d0-2dccc0194c5f")
        self.cal.add_component(event)
        return self

    def write(self):
        path = Path("target.ics")
        if path.exists():
            try:
                previous = Calendar.from_ical(path.read_bytes())
            except ValueError:
                previous = None
            if previous is not None:
                old_events = previous.walk("VEVENT")
                counts = Counter(str(event.get("UID")) for event in old_events)
                old_by_uid = {
                    str(event["UID"]): event for event in old_events
                    if event.get("UID") is not None and counts[str(event["UID"])] == 1
                }
                # Unchanged events keep their last valid UTC revision timestamp.
                for event in self.cal.walk("VEVENT"):
                    old = old_by_uid.get(str(event["UID"]))
                    if old is not None and _valid_stamp(old) and _event_content(old) == _event_content(event):
                        event["DTSTAMP"] = deepcopy(old["DTSTAMP"])
                # A legacy DATE-only DTSTAMP must be migrated once; on later
                # runs with unchanged data, preserve the existing file exactly.
                if (all(_valid_stamp(event) for event in old_events)
                        and len(old_by_uid) == len(old_events)
                        and _calendar_content(previous) == _calendar_content(self.cal)):
                    return self

        # Write only after the entire new calendar has been built successfully.
        fd, temporary = tempfile.mkstemp(prefix=".target-", suffix=".ics", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(self.cal.to_ical())
            if path.exists():
                os.chmod(temporary, path.stat().st_mode & 0o777)
            else:
                os.chmod(temporary, 0o644)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return self


if __name__ == "__main__":
    iCal().display().write()
