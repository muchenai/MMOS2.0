from django.conf import settings
from ninja.errors import HttpError


def guard_legacy_attendance_write():
    if getattr(settings, "ATTENDANCE_MONTH_ENABLED", False):
        raise HttpError(409, "已切换 PM 月度出勤，请从新版月表提交；历史记录仅供查看")
