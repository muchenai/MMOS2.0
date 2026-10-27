"""The auxiliary feed must be complete and bounded before it can seed a year."""

import copy
import json

import httpx
import pytest

from modules.integration import services

REAL_CLIENT = httpx.Client


def annual_feed(year=2026):
    return {
        "year": year,
        "papers": ["https://www.gov.cn/zhengce/zhengceku/202511/content_7047091.htm"],
        "days": [
            {"name": name, "date": f"{year}-{day}", "isOffDay": off}
            for name, day, off in [
                ("元旦", "01-01", True),
                ("元旦", "01-04", False),
                ("春节", "02-17", True),
                ("清明节", "04-05", True),
                ("劳动节", "05-01", True),
                ("端午节", "06-19", True),
                ("中秋节", "09-25", True),
                ("国庆节", "10-01", True),
                ("国庆节", "10-10", False),
            ]
        ],
    }


def install_transport(monkeypatch, payload=None, *, status=200, raw=None, error=None):
    def respond(request):
        assert (
            str(request.url)
            == "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/2026.json"
        )
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        if error:
            raise error
        return httpx.Response(
            status, content=raw if raw is not None else json.dumps(payload).encode()
        )

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: REAL_CLIENT(**kwargs, transport=httpx.MockTransport(respond)),
    )


def test_fetch_normalizes_real_schema_and_makeup_days(monkeypatch):
    install_transport(monkeypatch, annual_feed())
    data = services.fetch_holiday_calendar(2026)
    days = {row["date"]: row for row in data["days"]}
    assert days["2026-01-04"]["is_working_day"] is True
    assert days["2026-10-10"]["is_working_day"] is True
    assert days["2026-10-01"] == {"date": "2026-10-01", "name": "国庆节", "is_working_day": False}
    assert len(data["digest"]) == 64
    assert data["papers"][0].startswith("https://www.gov.cn/")


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d["days"].append(copy.deepcopy(d["days"][0])),
        lambda d: d["days"][0].update(isOffDay="true"),
        lambda d: d.update(year=2027),
        lambda d: d.update(papers=[]),
        lambda d: d.update(papers=["https://www.gov.cn.evil.test/paper"]),
        lambda d: d.update(papers=["http://www.gov.cn/paper"]),
        lambda d: d.update(papers=["https://user:password@www.gov.cn/paper"]),
        lambda d: d.update(days=d["days"][:2]),
        lambda d: d.update(days=[]),
        lambda d: d["days"][0].update(date="2027-01-01"),
        lambda d: d["days"][0].update(date="2026-02-30"),
    ],
)
def test_rejects_invalid_or_incomplete_feed(monkeypatch, mutation):
    payload = annual_feed()
    mutation(payload)
    install_transport(monkeypatch, payload)
    with pytest.raises(services.HolidayCalendarError):
        services.fetch_holiday_calendar(2026)


@pytest.mark.parametrize("year", [True, "2026", 2026.0, 2003, 2101])
def test_year_is_strict_integer_before_network(monkeypatch, year):
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: pytest.fail("network before validation"))
    with pytest.raises(services.HolidayCalendarError):
        services.fetch_holiday_calendar(year)


@pytest.mark.parametrize(
    "status,raw,error",
    [
        (404, b"missing", None),
        (302, b"redirect", None),
        (200, b"not json", None),
        (200, b" " * (1024 * 1024 + 1), None),
        (200, None, httpx.ReadTimeout("private transport details")),
    ],
    ids=["unpublished", "redirect", "invalid-json", "oversize", "timeout"],
)
def test_bounded_safe_download_failure(monkeypatch, status, raw, error):
    install_transport(monkeypatch, status=status, raw=raw, error=error)
    with pytest.raises(services.HolidayCalendarError) as failure:
        services.fetch_holiday_calendar(2026)
    assert "private transport details" not in str(failure.value)


def test_stream_has_total_download_deadline(monkeypatch):
    from modules.integration.use_cases import holiday_calendar

    install_transport(monkeypatch, annual_feed())
    ticks = iter([0, 21, 22])
    monkeypatch.setattr(holiday_calendar, "monotonic", lambda: next(ticks), raising=False)
    with pytest.raises(services.HolidayCalendarError):
        services.fetch_holiday_calendar(2026)


def test_matching_year_empty_placeholder_is_unavailable(monkeypatch):
    install_transport(monkeypatch, {"year": 2026, "papers": [], "days": []})
    with pytest.raises(services.HolidayCalendarError) as failure:
        services.fetch_holiday_calendar(2026)
    assert failure.value.code == "UNAVAILABLE_YEAR"
