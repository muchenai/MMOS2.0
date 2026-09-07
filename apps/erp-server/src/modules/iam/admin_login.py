from django.http import HttpResponseForbidden, HttpResponseRedirect
from django.views.decorators.cache import never_cache


@never_cache
def admin_login(request):
    if request.user.is_authenticated:
        if not request.user.is_staff:
            return HttpResponseForbidden("当前账号没有管理权限")
        return HttpResponseRedirect("/admin/")
    return HttpResponseRedirect("/api/v1/iam/feishu/login?return_to=/admin/")
