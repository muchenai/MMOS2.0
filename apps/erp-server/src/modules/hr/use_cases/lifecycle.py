"""无可信来源的生命周期 dict 不能写主库或任职。"""

from ninja.errors import HttpError


def apply_lifecycle_approval(payload: dict):
    raise HttpError(503, "人事审批需可信来源、受限主体及生效时间核验")
