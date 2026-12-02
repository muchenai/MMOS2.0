"""仅记录未预期的看板读取失败，不保存自由文本筛选值、名单或异常正文。"""

import logging
from functools import wraps

from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.audit import services as audit

logger = logging.getLogger(__name__)
_QUERY_FIELDS = {"preset", "date_from", "date_to", "dimension", "event_type", "offset", "limit"}


def audit_read_failures(endpoint):
    def decorate(read):
        @wraps(read)
        def wrapped(actor, query):
            try:
                return read(actor, query)
            except (HttpError, PermissionDenied):
                raise
            except Exception as error:
                try:
                    audit.record_business_operation(
                        actor=actor,
                        action="people_dashboard.read_failed",
                        object_type="people_dashboard_read",
                        object_id=0,
                        after={
                            "endpoint": endpoint,
                            **query.model_dump(
                                mode="json", include=_QUERY_FIELDS, exclude_none=True
                            ),
                        },
                        reason=type(error).__name__,
                    )
                except Exception as audit_error:
                    logger.error("人事看板读取失败审计未写入：%s", type(audit_error).__name__)
                raise

        return wrapped

    return decorate
