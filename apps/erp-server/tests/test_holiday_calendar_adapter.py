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


def install_transport(monkeypatch, payload=None, *, status=200, raw=None, error=None, urls=None):
    allowed_urls = set(
        urls
        or (
            "https://fastly.jsdelivr.net/gh/NateScarlet/holiday-cn@master/2026.json",
            "https://cdn.jsdelivr.net/gh/NateScarlet/holiday-cn@master/2026.json",
            "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/2026.json",
        )
    )
    requested = []
    client_kwargs = []

    def respond(request):
        requested.append(str(request.url))
        assert str(request.url) in allowed_urls
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        if error:
            raise error
        return httpx.Response(
            status, content=raw if raw is not None else json.dumps(payload).encode()
        )

    def make_client(**kwargs):
        client_kwargs.append(kwargs)
        assert kwargs.get("follow_redirects") is False
        assert kwargs.get("trust_env") is False
        return REAL_CLIENT(**kwargs, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(httpx, "Client", make_client)
    return requested, client_kwargs


def test_fetch_normalizes_real_schema_and_makeup_days(monkeypatch):
    requested, client_kwargs = install_transport(monkeypatch, annual_feed())
    data = services.fetch_holiday_calendar(2026)
    days = {row["date"]: row for row in data["days"]}
    assert requested == ["https://fastly.jsdelivr.net/gh/NateScarlet/holiday-cn@master/2026.json"]
    assert data["source_url"] == requested[0]
    assert client_kwargs[0]["timeout"].connect == 5.0
    assert client_kwargs[0]["timeout"].read == 10.0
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
def test_bounded_safe_download_failure(monkeypatch, caplog, status, raw, error):
    install_transport(monkeypatch, status=status, raw=raw, error=error)
    with caplog.at_level("WARNING"), pytest.raises(services.HolidayCalendarError) as failure:
        services.fetch_holiday_calendar(2026)
    assert "private transport details" not in str(failure.value)
    assert "private transport details" not in caplog.text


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


def test_falls_back_across_default_sources_and_logs_sanitized_warnings(monkeypatch, caplog):
    requested = []
    outcomes = {
        "https://fastly.jsdelivr.net/gh/NateScarlet/holiday-cn@master/2026.json": (
            httpx.ConnectTimeout("secret proxy detail")
        ),
        "https://cdn.jsdelivr.net/gh/NateScarlet/holiday-cn@master/2026.json": httpx.Response(
            503, content=b"upstream unavailable"
        ),
        "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/2026.json": httpx.Response(
            200, content=json.dumps(annual_feed()).encode()
        ),
    }

    def respond(request):
        url = str(request.url)
        requested.append(url)
        outcome = outcomes[url]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: REAL_CLIENT(**kwargs, transport=httpx.MockTransport(respond)),
    )
    with caplog.at_level("WARNING"):
        data = services.fetch_holiday_calendar(2026)
    assert requested == list(outcomes.keys())
    assert (
        data["source_url"]
        == "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/2026.json"
    )
    assert "host=fastly.jsdelivr.net error=ConnectTimeout" in caplog.text
    assert "host=cdn.jsdelivr.net status=503" in caplog.text
    assert "secret proxy detail" not in caplog.text
    assert "upstream unavailable" not in caplog.text


def test_404_stops_immediately_without_falling_back(monkeypatch):
    requested, _ = install_transport(monkeypatch, status=404, raw=b"missing")
    with pytest.raises(services.HolidayCalendarError) as failure:
        services.fetch_holiday_calendar(2026)
    assert failure.value.code == "UNAVAILABLE_YEAR"
    assert requested == ["https://fastly.jsdelivr.net/gh/NateScarlet/holiday-cn@master/2026.json"]


def test_custom_source_urls_override_defaults(monkeypatch, settings):
    settings.HOLIDAY_CALENDAR_SOURCE_URLS = [
        "https://mirror.example.com/holiday-cn/{year}.json",
    ]
    requested, _ = install_transport(
        monkeypatch,
        annual_feed(),
        urls=["https://mirror.example.com/holiday-cn/2026.json"],
    )
    data = services.fetch_holiday_calendar(2026)
    assert requested == ["https://mirror.example.com/holiday-cn/2026.json"]
    assert data["source_url"] == "https://mirror.example.com/holiday-cn/2026.json"


def test_fallback_stops_when_total_deadline_exhausted(monkeypatch):
    from modules.integration.use_cases import holiday_calendar

    requested, _ = install_transport(monkeypatch, error=httpx.ConnectTimeout("slow"))
    ticks = iter([0.0, 20.5])
    monkeypatch.setattr(holiday_calendar, "monotonic", lambda: next(ticks), raising=False)
    with pytest.raises(services.HolidayCalendarError) as failure:
        services.fetch_holiday_calendar(2026)
    assert failure.value.code == "DOWNLOAD_FAILED"
    assert "下载超时" in str(failure.value)
    assert requested == ["https://fastly.jsdelivr.net/gh/NateScarlet/holiday-cn@master/2026.json"]


@pytest.mark.parametrize(
    "configured",
    [
        [],
        "https://mirror.example.com/{year}.json",
        ["http://mirror.example.com/{year}.json"],
        ["https://mirror.example.com/2026.json"],
        ["https://user:pass@mirror.example.com/{year}.json"],
        ["https://mirror.example.com/{year}.json?token=secret"],
        ["https://mirror.example.com/{year}.json#frag"],
        ["https://mirror.example.com/{year}/{extra}.json"],
        [f"https://mirror.example.com/{'a' * 230}/{{year}}.json"],
        [f"https://mirror{i}.example.com/{{year}}.json" for i in range(6)],
    ],
)
def test_rejects_invalid_configured_source_urls_before_network(monkeypatch, settings, configured):
    settings.HOLIDAY_CALENDAR_SOURCE_URLS = configured
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: pytest.fail("network before validation"))
    with pytest.raises(services.HolidayCalendarError) as failure:
        services.fetch_holiday_calendar(2026)
    assert failure.value.code == "DOWNLOAD_FAILED"
    assert failure.value.retryable is False
