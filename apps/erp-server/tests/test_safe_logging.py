import logging

from erp_server.logging import SafeRequestLog


def test_development_access_log_removes_oauth_query_string():
    record = logging.LogRecord(
        "django.server",
        logging.INFO,
        "",
        0,
        '"%s" %s',
        ("GET /api/v1/iam/feishu/callback?code=secret-code&state=secret-state HTTP/1.1", 302),
        None,
    )
    assert SafeRequestLog().filter(record)
    assert "secret-code" not in record.getMessage()
    assert "secret-state" not in record.getMessage()
    assert "/api/v1/iam/feishu/callback" in record.getMessage()
