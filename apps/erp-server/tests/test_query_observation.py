import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory

from erp_server import query_observation as observation


class FakeConnection:
    wrapper = None

    @contextmanager
    def execute_wrapper(self, wrapper):
        self.wrapper = wrapper
        try:
            yield
        finally:
            self.wrapper = None


@pytest.fixture
def capture(settings, monkeypatch):
    settings.QUERY_OBSERVATION_ENABLED = True
    settings.QUERY_OBSERVATION_SAMPLE_RATE = 1.0
    settings.QUERY_OBSERVATION_SLOW_MS = 0
    connection = FakeConnection()
    monkeypatch.setattr(observation, "connections", SimpleNamespace(all=lambda: [connection]))
    logger = Mock()
    monkeypatch.setattr(observation, "logger", logger)
    return connection, logger


def test_disabled_and_unsampled_do_not_wrap_or_log(capture, settings):
    connection, logger = capture

    def view(request):
        assert connection.wrapper is None
        return HttpResponse()

    settings.QUERY_OBSERVATION_ENABLED = False
    observation.QueryObservationMiddleware(view)(RequestFactory().get("/api/private"))
    settings.QUERY_OBSERVATION_ENABLED = True
    settings.QUERY_OBSERVATION_SAMPLE_RATE = 0
    observation.QueryObservationMiddleware(view)(RequestFactory().get("/api/private"))
    logger.info.assert_not_called()


def test_counts_query_failure_without_exposing_any_request_or_sql_data(capture):
    connection, logger = capture

    def view(request):
        connection.wrapper(lambda *args: 1, "SELECT %s", ["secret-password"], False, {})
        with pytest.raises(ValueError):
            connection.wrapper(
                Mock(side_effect=ValueError("secret-exception")),
                "SELECT 'private-literal'",
                [],
                False,
                {},
            )
        return HttpResponse(status=201)

    request = RequestFactory().get("/api/employee/private-name?token=secret-token")
    request.resolver_match = SimpleNamespace(url_name="contract-list")
    observation.QueryObservationMiddleware(view)(request)
    encoded = logger.info.call_args.args[0]
    row = json.loads(encoded)
    assert row["sql_count"] == 2 and row["sql_errors"] == 1
    assert row["status"] == 201 and row["route"] == "contract-list"
    assert row["sql_ms"] >= row["sql_max_ms"] >= 0
    assert len(row["slowest_query_fingerprint"]) == 64
    for value in [
        "private-name",
        "secret-token",
        "secret-password",
        "private-literal",
        "secret-exception",
        "SELECT",
    ]:
        assert value not in encoded
    assert connection.wrapper is None


def test_unhandled_exception_cleanup_and_logger_failure_preserve_behavior(capture):
    connection, logger = capture
    logger.info.side_effect = OSError("logging unavailable")
    error = RuntimeError("original")

    def view(request):
        raise error

    with pytest.raises(RuntimeError) as caught:
        observation.QueryObservationMiddleware(view)(RequestFactory().get("/api/test"))
    assert caught.value is error and connection.wrapper is None


def test_streaming_reports_header_phase_and_does_not_consume_stream(capture):
    _, logger = capture
    stream = Mock(return_value=iter([b"content"]))

    def body():
        yield from stream()

    response = observation.QueryObservationMiddleware(
        lambda request: StreamingHttpResponse(body())
    )(RequestFactory().get("/api/file"))
    stream.assert_not_called()
    assert json.loads(logger.info.call_args.args[0])["measurement_scope"] == "response_start"
    assert response.streaming


def test_fingerprint_ignores_parameters_and_is_keyed(settings):
    settings.SECRET_KEY = "one"
    first = observation.query_fingerprint("SELECT %s")
    assert first == observation.query_fingerprint("SELECT %s")
    settings.SECRET_KEY = "two"
    assert first != observation.query_fingerprint("SELECT %s")


def test_threshold_and_query_timings_are_independent(capture, settings, monkeypatch):
    connection, logger = capture
    # request start, query start/end, request end: 500ms SQL, 2000ms request.
    times = iter([0.0, 0.1, 0.6, 2.0])
    monkeypatch.setattr(observation, "perf_counter", lambda: next(times))

    def view(request):
        connection.wrapper(lambda *args: None, "SELECT %s", [1], False, {})
        return HttpResponse()

    observation.QueryObservationMiddleware(view)(RequestFactory().get("/api/test"))
    row = json.loads(logger.info.call_args.args[0])
    assert row["sql_ms"] == row["sql_max_ms"] == 500
    assert row["request_ms"] == 2000
    logger.reset_mock()
    settings.QUERY_OBSERVATION_SLOW_MS = 3000
    times = iter([0.0, 0.1, 0.6, 2.0])
    observation.QueryObservationMiddleware(view)(RequestFactory().get("/api/test"))
    logger.info.assert_not_called()


def test_request_counters_do_not_leak_across_requests(capture):
    connection, logger = capture

    def view(request):
        connection.wrapper(lambda *args: None, "SELECT %s", [1], False, {})
        return HttpResponse()

    middleware = observation.QueryObservationMiddleware(view)
    middleware(RequestFactory().get("/api/first"))
    middleware(RequestFactory().get("/api/second"))
    assert [json.loads(call.args[0])["sql_count"] for call in logger.info.call_args_list] == [1, 1]


@pytest.mark.django_db
def test_real_database_execute_wrapper_counts_without_debug_cursor(settings, monkeypatch):
    from django.db import connection

    settings.QUERY_OBSERVATION_ENABLED = True
    settings.QUERY_OBSERVATION_SAMPLE_RATE = 1
    settings.QUERY_OBSERVATION_SLOW_MS = 0
    settings.DEBUG = False
    logger = Mock()
    monkeypatch.setattr(observation, "logger", logger)

    def view(request):
        with connection.cursor() as cursor:
            cursor.execute("SELECT %s", ["private-value"])
            assert cursor.fetchone()[0] == "private-value"
            cursor.execute("SELECT 1")
        return HttpResponse()

    observation.QueryObservationMiddleware(view)(RequestFactory().get("/api/test"))
    assert json.loads(logger.info.call_args.args[0])["sql_count"] == 2
    assert "private-value" not in logger.info.call_args.args[0]
    assert not connection.execute_wrappers
