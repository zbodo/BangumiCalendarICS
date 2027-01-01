import time
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

from pojo import project, ep


class BangumiAPIError(RuntimeError):
    """The calendar must not be published with an incomplete API response."""


class data:
    attempts = 4
    timeout = (5, 25)
    page_size = 100
    max_retry_delay = 60

    def __init__(self, userid) -> None:
        self.userid = userid
        self.preUrl = "https://api.bgm.tv"
        self.epsUrl = self.preUrl + "/v0/episodes"
        self.projectUrl = self.preUrl + "/v0/users/" + quote(userid, safe="") + "/collections"
        self.headers = {
            "User-Agent": "zbodo/BangumiCalendarICS (https://github.com/zbodo/BangumiCalendarICS)",
            "Accept": "application/json",
        }
        self.subjects = []
        self.epdict = {}

    def _retry_delay(self, response, attempt):
        delay = 2 ** (attempt + 1)
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    requested = float(retry_after)
                except ValueError:
                    try:
                        requested = parsedate_to_datetime(retry_after).timestamp() - time.time()
                    except (TypeError, ValueError, OverflowError):
                        requested = 0
                delay = max(delay, requested)
        return delay

    def _fetch_page(self, url, params, context):
        for attempt in range(self.attempts):
            response = None
            try:
                response = requests.get(url, headers=self.headers, params=params, timeout=self.timeout)
                status = response.status_code
                if status == 429 or 500 <= status < 600:
                    reason = f"HTTP {status}"
                elif status != 200:
                    raise BangumiAPIError(f"{context}: HTTP {status}")
                else:
                    try:
                        payload = response.json()
                    except ValueError:
                        reason = "invalid JSON response"
                    else:
                        if (
                            isinstance(payload, dict)
                            and isinstance(payload.get("data"), list)
                            and type(payload.get("total")) is int
                            and payload["total"] >= 0
                            and payload.get("offset") == params["offset"]
                        ):
                            return payload
                        reason = "invalid paginated response"
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
                reason = type(exc).__name__
            if attempt + 1 == self.attempts:
                raise BangumiAPIError(f"{context}: {reason} after {self.attempts} attempts")
            delay = self._retry_delay(response, attempt)
            if delay > self.max_retry_delay:
                raise BangumiAPIError(f"{context}: {reason}; server retry interval exceeds {self.max_retry_delay}s")
            print(f"{context}: {reason}; retry {attempt + 1}/{self.attempts - 1} in {delay:g}s", flush=True)
            time.sleep(delay)

    def _fetch_all(self, url, params, context):
        items = []
        expected_total = None
        while True:
            offset = len(items)
            page = self._fetch_page(
                url, {**params, "limit": self.page_size, "offset": offset},
                f"{context} (offset {offset})",
            )
            if expected_total is None:
                expected_total = page["total"]
            if page["total"] != expected_total or offset + len(page["data"]) > expected_total:
                raise BangumiAPIError(f"{context}: inconsistent page total; calendar not updated")
            items.extend(page["data"])
            if len(items) == expected_total:
                return items
            if not page["data"]:
                raise BangumiAPIError(f"{context}: incomplete page; calendar not updated")

    def getsubjects(self):
        params = {"type": 3, "subject_type": 2}
        projects = self._fetch_all(self.projectUrl, params, "Bangumi collections")
        self.subjects = [
            project(i["subject"]["name"], i["subject"]["name_cn"], i["subject"]["short_summary"], i["subject_id"])
            for i in projects
        ]

    def geteps(self):
        episode_dict = {}
        for i in self.subjects:
            eps = self._fetch_all(self.epsUrl, {"subject_id": i.id}, f"Bangumi episodes for subject {i.id}")
            episode_dict[i.id] = [ep(j["airdate"] or "", j["name"], j["name_cn"], j["ep"], j["id"], j["type"]) for j in eps]
        self.epdict = episode_dict
