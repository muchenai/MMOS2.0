"""已确认的人事时间语义；计算边界本身不构成撤权授权。"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ninja.errors import HttpError


def resignation_effective_at(last_working_date: date) -> datetime:
    """最后工作日次日北京时间零点；不使用审批到达日或服务器时区。"""
    if type(last_working_date) is not date or last_working_date == date.max:
        raise HttpError(422, "离职最后工作日必须是有效日期")
    return datetime.combine(
        last_working_date + timedelta(days=1), time.min, tzinfo=ZoneInfo("Asia/Shanghai")
    )
