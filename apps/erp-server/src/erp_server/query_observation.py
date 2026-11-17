"""Opt-in request/SQL metrics: never retain SQL, parameters or request identities."""

import hashlib
import hmac
import json
import logging
import math
import random
import re
from contextlib import ExitStack, suppress
from time import perf_counter

from django.conf import settings
from django.db import connections

logger = logging.getLogger("erp_server.query_observation")


def query_fingerprint(sql):
    # A keyed digest also protects literals in handwritten SQL from dictionary attacks.
    # Parameter values are never supplied to this function or stored by the observer.
    return hmac.new(settings.SECRET_KEY.encode(), str(sql).encode(), hashlib.sha256).hexdigest()


def _number(name, default):
    try:
        value = float(getattr(settings, name, default))
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


class QueryObservationMiddleware:
    """Observe synchronous DB views in the thread where wrappers are installed.

    Streaming response iteration and work dispatched to other threads/processes are
    outside the measured request phase. Async views/ORM may run on other threads
    and are not promised complete SQL coverage. execute_wrapper opens no connection.
    """

    sync_capable = True
    async_capable = False

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, "QUERY_OBSERVATION_ENABLED", False):
            return self.get_response(request)
        rate = min(1.0, max(0.0, _number("QUERY_OBSERVATION_SAMPLE_RATE", 0.01)))
        if random.random() >= rate:
            return self.get_response(request)
        count = errors = 0
        sql_seconds = longest_seconds = 0.0
        fingerprint = None

        def measure(execute, sql, params, many, context):
            nonlocal count, errors, sql_seconds, longest_seconds, fingerprint
            count += 1
            started = perf_counter()
            try:
                return execute(sql, params, many, context)
            except Exception:
                errors += 1
                raise
            finally:
                duration = perf_counter() - started
                sql_seconds += duration
                if duration > longest_seconds:
                    longest_seconds = duration
                    # Observability must not turn a successful query into an error.
                    with suppress(Exception):
                        fingerprint = query_fingerprint(sql)

        started = perf_counter()
        response = None
        try:
            with ExitStack() as stack:
                for connection in connections.all():
                    stack.enter_context(connection.execute_wrapper(measure))
                response = self.get_response(request)
                return response
        finally:
            duration_ms = (perf_counter() - started) * 1000
            threshold = max(0.0, _number("QUERY_OBSERVATION_SLOW_MS", 500))
            if duration_ms >= threshold:
                # Use only the developer-defined URL name, never path/query/header values.
                name = getattr(getattr(request, "resolver_match", None), "url_name", None)
                route = (
                    name
                    if isinstance(name, str) and re.fullmatch(r"[\w.:-]{1,160}", name, re.ASCII)
                    else "unresolved"
                )
                row = {
                    "event": "request_query_metrics",
                    "route": route,
                    "method": request.method
                    if request.method
                    in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
                    else "OTHER",
                    "status": response.status_code if response is not None else 500,
                    "request_ms": round(duration_ms, 3),
                    "sql_count": count,
                    "sql_errors": errors,
                    "sql_ms": round(sql_seconds * 1000, 3),
                    "sql_max_ms": round(longest_seconds * 1000, 3),
                    "slowest_query_fingerprint": fingerprint,
                    "measurement_scope": "response_start"
                    if getattr(response, "streaming", False)
                    else "response",
                }
                with suppress(Exception):
                    logger.info(json.dumps(row, separators=(",", ":")))
