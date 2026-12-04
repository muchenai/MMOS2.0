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


def _valid_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


@register("mmos_runtime")
def check_session_lifetime_settings(app_configs, **kwargs):
    idle_age = getattr(settings, "SESSION_COOKIE_AGE", None)
    absolute_max_age = getattr(settings, "SESSION_ABSOLUTE_MAX_AGE", None)
    renew_interval = getattr(settings, "SESSION_RENEW_INTERVAL", None)
    if (
        not (_valid_int(idle_age) and _valid_int(absolute_max_age) and _valid_int(renew_interval))
        or idle_age <= 0
        or absolute_max_age < idle_age
        or renew_interval < 0
        or renew_interval >= idle_age
    ):
        return [
            Error(
                "会话有效期配置非法：需满足 "
                "0 <= SESSION_RENEW_INTERVAL < SESSION_COOKIE_AGE <= SESSION_ABSOLUTE_MAX_AGE。",
                hint=(
                    "检查 DJANGO_SESSION_COOKIE_AGE、"
                    "DJANGO_SESSION_ABSOLUTE_MAX_AGE 与 DJANGO_SESSION_RENEW_INTERVAL。"
                ),
                id="iam.E003",
            )
        ]
    return []
