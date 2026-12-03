"""Bounded, anonymous reads of the third-party holiday-cn annual feed."""

import hashlib
import json
import logging
from datetime import date
from time import monotonic
from urllib.parse import urlsplit

import httpx
from django.conf import settings

from ..types import HolidayCalendarError

logger = logging.getLogger(__name__)

MAX_BYTES = 1024 * 1024
MAX_SOURCE_URLS = 5
MAX_SOURCE_URL_LENGTH = 255
CONNECT_TIMEOUT_SECONDS = 5.0
READ_TIMEOUT_SECONDS = 10.0
TOTAL_TIMEOUT_SECONDS = 20.0
HOLIDAYS = {"元旦", "春节", "清明节", "劳动节", "端午节", "中秋节", "国庆节"}
DEFAULT_SOURCE_URLS = (
    "https://fastly.jsdelivr.net/gh/NateScarlet/holiday-cn@master/{year}.json",
    "https://cdn.jsdelivr.net/gh/NateScarlet/holiday-cn@master/{year}.json",
    "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/{year}.json",
)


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


def _build_source_url(template: object, year: int) -> str | None:
    if not isinstance(template, str):
        return None
    cleaned = template.strip()
    if "{year}" not in cleaned:
        return None
    url = cleaned.replace("{year}", str(year))
    if (
        not url
        or len(url) > MAX_SOURCE_URL_LENGTH
        or "{" in url
        or "}" in url
        or any(ord(char) < 33 for char in url)
    ):
        return None
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or not parts.path
        or parts.query
        or parts.fragment
    ):
        return None
    return url


def _resolve_source_urls(year: int) -> list[str]:
    configured = getattr(settings, "HOLIDAY_CALENDAR_SOURCE_URLS", None)
    templates = DEFAULT_SOURCE_URLS if configured is None else configured
    if isinstance(templates, str) or not isinstance(templates, (list, tuple)):
        logger.warning("Holiday calendar source configuration is invalid: year=%s", year)
        raise HolidayCalendarError(
            "DOWNLOAD_FAILED", "节假日来源配置无效，保留现有日历", retryable=False
        )
    if not 1 <= len(templates) <= MAX_SOURCE_URLS:
        logger.warning(
            "Holiday calendar source count out of bounds: year=%s count=%s",
            year,
            len(templates),
        )
        raise HolidayCalendarError(
            "DOWNLOAD_FAILED", "节假日来源配置无效，保留现有日历", retryable=False
        )
    urls, seen = [], set()
    for template in templates:
        url = _build_source_url(template, year)
        if url is None:
            logger.warning("Holiday calendar source URL template is invalid: year=%s", year)
            raise HolidayCalendarError(
                "DOWNLOAD_FAILED", "节假日来源配置无效，保留现有日历", retryable=False
            )
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def fetch_holiday_calendar(year: int) -> dict:
    validate_holiday_year(year)
    urls = _resolve_source_urls(year)
    started_at = monotonic()
    last_error: HolidayCalendarError | None = None
    last_cause: Exception | None = None
    any_retryable = False
    for index, url in enumerate(urls):
        host = urlsplit(url).hostname or "unknown"
        if index == 0:
            elapsed = 0.0
        else:
            elapsed = monotonic() - started_at
            if elapsed >= TOTAL_TIMEOUT_SECONDS:
                logger.warning(
                    "Holiday calendar total download deadline exceeded before fallback: "
                    "year=%s host=%s",
                    year,
                    host,
                )
                raise HolidayCalendarError(
                    "DOWNLOAD_FAILED",
                    "节假日来源下载超时，保留现有日历",
                    retryable=True,
                ) from last_cause
        remaining = max(0.1, TOTAL_TIMEOUT_SECONDS - elapsed)
        timeout = httpx.Timeout(
            min(READ_TIMEOUT_SECONDS, remaining),
            connect=min(CONNECT_TIMEOUT_SECONDS, remaining),
        )
        try:
            with (
                httpx.Client(
                    timeout=timeout,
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
                    retryable = response.status_code >= 500 or response.status_code == 429
                    any_retryable = any_retryable or retryable
                    logger.warning(
                        "Holiday calendar source returned unexpected status: "
                        "year=%s host=%s status=%s",
                        year,
                        host,
                        response.status_code,
                    )
                    last_error = HolidayCalendarError(
                        "DOWNLOAD_FAILED",
                        "节假日来源暂不可用，保留现有日历",
                        retryable=any_retryable,
                    )
                    last_cause = None
                    continue
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    if monotonic() - started_at > TOTAL_TIMEOUT_SECONDS:
                        logger.warning(
                            "Holiday calendar source stream timed out: year=%s host=%s",
                            year,
                            host,
                        )
                        raise HolidayCalendarError(
                            "DOWNLOAD_FAILED",
                            "节假日来源下载超时，保留现有日历",
                            retryable=True,
                        )
                    size += len(chunk)
                    if size > MAX_BYTES:
                        logger.warning(
                            "Holiday calendar source exceeded size limit: year=%s host=%s",
                            year,
                            host,
                        )
                        raise _invalid()
                    chunks.append(chunk)
            try:
                return _parse_feed(b"".join(chunks), year, url)
            except HolidayCalendarError as error:
                if error.code == "INVALID_FEED":
                    logger.warning(
                        "Holiday calendar source failed validation: year=%s host=%s",
                        year,
                        host,
                    )
                raise
        except httpx.HTTPError as error:
            any_retryable = True
            logger.warning(
                "Holiday calendar source request failed: year=%s host=%s error=%s",
                year,
                host,
                type(error).__name__,
            )
            last_error = HolidayCalendarError(
                "DOWNLOAD_FAILED",
                "节假日来源下载失败，保留现有日历",
                retryable=True,
            )
            last_cause = error
            continue
    if last_error is None:
        raise HolidayCalendarError(
            "DOWNLOAD_FAILED", "节假日来源下载失败，保留现有日历", retryable=True
        )
    if last_cause is not None:
        raise last_error from last_cause
    raise last_error
