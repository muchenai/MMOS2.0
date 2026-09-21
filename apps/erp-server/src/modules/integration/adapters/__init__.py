"""外部系统适配器；未完成真实联调的能力必须默认关闭。"""

from .trial_resources import (
    TrialResourceDispatchError,
    send_trial_resource,
    trial_resource_capabilities,
)

__all__ = [
    "TrialResourceDispatchError",
    "send_trial_resource",
    "trial_resource_capabilities",
]
