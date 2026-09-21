"""试标资源外部接口能力声明。

P5 只建立本地边界。P6 完成协议、鉴权和真实联调前，任何环境变量都不能
把占位实现伪装成可调用适配器。
"""


def trial_resource_capabilities():
    unavailable = {
        "configured": False,
        "code": "ADAPTER_NOT_CONFIGURED",
        "message": "外部试标资源接口尚未完成真实配置与联调",
    }
    return {
        "recommendation": dict(unavailable),
        "secondment": dict(unavailable),
        "recruitment": dict(unavailable),
    }


class TrialResourceDispatchError(Exception):
    def __init__(self, code, *, retryable):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def send_trial_resource(kind, payload):
    del kind, payload
    raise TrialResourceDispatchError("ADAPTER_NOT_CONFIGURED", retryable=False)
