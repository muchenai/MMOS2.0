"""历史原始实例写入口退役；纯解析器不代表核验或 HR 生效。"""

from ninja.errors import HttpError


def normalize_approval_instance(instance_payload: dict, fetch_contact=None):
    raise HttpError(503, "原始实例不能创建可信审批，需核验来源及明确员工字段")


def apply_feishu_approval_instance(instance_payload: dict, fetch_contact=None):
    raise HttpError(503, "原始审批不能直接生效，需受限主体及人员映射核验")
