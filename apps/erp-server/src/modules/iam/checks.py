from django.conf import settings
from django.core.checks import Error, register

READ_SCOPE = "erp_server.middleware.ReadRequestScopeMiddleware"
AUTHENTICATION = "django.contrib.auth.middleware.AuthenticationMiddleware"
QUERY_OBSERVATION = "erp_server.query_observation.QueryObservationMiddleware"


def read_scope_configured(chain):
    return (
        chain.count(READ_SCOPE) == 1
        and AUTHENTICATION in chain
        and chain.index(READ_SCOPE) > chain.index(AUTHENTICATION)
    )


@register("mmos_runtime", deploy=True)
def check_request_middlewares(app_configs, **kwargs):
    chain = settings.MIDDLEWARE
    errors = []
    if not read_scope_configured(chain):
        errors.append(
            Error(
                "请求内权限复用中间件必须在 Django 身份认证中间件之后注册一次。",
                hint="检查当前部署配置的 MIDDLEWARE；显式配置可用 prepare_read_scope_config 修正。",
                id="iam.E001",
            )
        )
    if getattr(settings, "QUERY_OBSERVATION_ENABLED", False) and QUERY_OBSERVATION not in chain:
        errors.append(Error("请求耗时观测已启用，但其观测中间件未装载。", id="iam.E002"))
    return errors
