"""Bounded, anonymous reads of the third-party holiday-cn annual feed."""

import hashlib
import json
from datetime import date
from time import monotonic
from urllib.parse import urlsplit

import httpx

MAX_BYTES = 1024 * 1024
HOLIDAYS = {"元旦", "春节", "清明节", "劳动节", "端午节", "中秋节", "国庆节"}


class HolidayCalendarError(ValueError):
    def __init__(self, code, message, *, retryable=False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def validate_holiday_year(year):
    if type(year) is not int or not 2004 <= year <= 2100:
        raise HolidayCalendarError("INVALID_YEAR", "年份必须是 2004 至 2100 之间的整数")


def _invalid():
    return HolidayCalendarError("INVALID_FEED", "节假日来源格式无效或年度安排不完整，保留现有日历")


def _parse_feed(raw, year, source_url):
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or type(data.get("year")) is not int or data["year"] != year:
            raise _invalid()
        if data.get("papers") == [] and data.get("days") == []:
            raise HolidayCalendarError(
                "UNAVAILABLE_YEAR", "该年度尚未发布完整节假日安排，保留现有日历"
            )
        papers = data.get("papers")
        if not isinstance(papers, list) or not 1 <= len(papers) <= 20:
            raise _invalid()
        for paper in papers:
            if not isinstance(paper, str) or len(paper) > 2048:
                raise _invalid()
            url = urlsplit(paper)
            host = url.hostname or ""
            if (
                url.scheme != "https"
                or not (host == "gov.cn" or host.endswith(".gov.cn"))
                or url.username
                or url.password
                or url.port not in (None, 443)
                or not url.path
                or url.fragment
                or any(ord(c) < 33 for c in paper)
            ):
                raise _invalid()
        items = data.get("days")
        if not isinstance(items, list) or not 7 <= len(items) <= 100:
            raise _invalid()
        days, seen, names = [], set(), set()
        for item in items:
            if not isinstance(item, dict):
                raise _invalid()
            name, text, off = item.get("name"), item.get("date"), item.get("isOffDay")
            if name not in HOLIDAYS or type(off) is not bool or not isinstance(text, str):
                raise _invalid()
            day = date.fromisoformat(text)
            if day.isoformat() != text or day.year != year or text in seen:
                raise _invalid()
            seen.add(text)
            if off:
                names.add(name)
            days.append({"date": text, "name": name, "is_working_day": not off})
        if names != HOLIDAYS:
            raise _invalid()
    except HolidayCalendarError:
        raise
    except (ValueError, TypeError, KeyError) as error:
        raise _invalid() from error
    return {
        "year": year,
        "papers": papers,
        "days": sorted(days, key=lambda item: item["date"]),
        "source_url": source_url,
        "digest": hashlib.sha256(raw).hexdigest(),
    }


def fetch_holiday_calendar(year: int) -> dict:
    validate_holiday_year(year)
    url = f"https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/{year}.json"
    started_at = monotonic()
    try:
        with (
            httpx.Client(
                timeout=httpx.Timeout(10.0, connect=3.0),
                follow_redirects=False,
                trust_env=False,
            ) as client,
            client.stream("GET", url, headers={"Accept": "application/json"}) as response,
        ):
            if response.status_code == 404:
                raise HolidayCalendarError(
                    "UNAVAILABLE_YEAR", "该年度节假日安排尚未发布，保留现有日历"
                )
            if response.status_code != 200:
                raise HolidayCalendarError(
                    "DOWNLOAD_FAILED",
                    "节假日来源暂不可用，保留现有日历",
                    retryable=response.status_code >= 500 or response.status_code == 429,
                )
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                if monotonic() - started_at > 20:
                    raise HolidayCalendarError(
                        "DOWNLOAD_FAILED",
                        "节假日来源下载超时，保留现有日历",
                        retryable=True,
                    )
                size += len(chunk)
                if size > MAX_BYTES:
                    raise _invalid()
                chunks.append(chunk)
        return _parse_feed(b"".join(chunks), year, url)
    except httpx.HTTPError as error:
        raise HolidayCalendarError(
            "DOWNLOAD_FAILED",
            "节假日来源下载失败，保留现有日历",
            retryable=True,
        ) from error
