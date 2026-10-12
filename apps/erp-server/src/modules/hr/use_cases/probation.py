"""转正编号不变；无可信来源的 dict 不能改变人员状态。"""

from ninja.errors import HttpError


def apply_probation_approval(payload: dict):
    raise HttpError(503, "转正审批需可信来源、受限主体及明确员工字段")
