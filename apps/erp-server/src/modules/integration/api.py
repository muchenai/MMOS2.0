from ninja import Router, Schema, Status

router = Router(tags=["integration"])


class CallbackUnavailable(Schema):
    code: str
    message: str


@router.post("feishu/approval/events", auth=None, response={503: CallbackUnavailable})
def feishu_approval_event(request):
    # 未完成验签、租户校验及重放防护前，禁止接收事件或回显 challenge。
    # 不提供可绕过安全实现的配置开关；恢复入口须经实现与测试评审。
    return Status(
        503,
        {
            "code": "approval_callback_unavailable",
            "message": "审批事件接收暂未开放",
        },
    )
