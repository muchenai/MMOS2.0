"""需求计价的固定选项；不包含价格或结算计算规则。"""

from enum import StrEnum


class PricingMethod(StrEnum):
    HOURLY = "包时"
    DAILY = "包天"
    MONTHLY = "包月"
    PIECEWORK = "计件"
