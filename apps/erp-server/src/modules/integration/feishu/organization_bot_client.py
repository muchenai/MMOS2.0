"""组织机器人只回复汇总，不在群卡片发送人员敏感字段。"""

import json
from urllib.parse import quote

from .organization_client import FeishuOrganizationClient


class FeishuOrganizationBotClient(FeishuOrganizationClient):
    def reply(self, message_id: str, action: str, result: dict) -> None:
        batch_id = result.get("batch_id")
        if action == "preview":
            counts = result.get("counts", {})
            content = {
                "config": {"wide_screen_mode": True},
                "header": {"title": {"tag": "plain_text", "content": "ERP 组织同步预览"}},
                "elements": [
                    {
                        "tag": "div",
                        "text": {
                            "tag": "plain_text",
                            "content": (
                                f"批次 {batch_id}；部门 {counts.get('departments', 0)} 条，"
                                f"人员 {counts.get('people', 0)} 条；状态 {result['status']}。"
                            ),
                        },
                    },
                    {
                        "tag": "action",
                        "actions": [
                            {
                                "tag": "button",
                                "type": "primary",
                                "text": {"tag": "plain_text", "content": "确认同步"},
                                "value": {
                                    "action": "confirm_push",
                                    "batch_id": batch_id,
                                    "version": result["version"],
                                },
                            }
                        ],
                    },
                ],
            }
            msg_type = "interactive"
        else:
            content = {
                "text": (
                    f"组织同步操作已受理。批次 {batch_id or '—'}；"
                    f"状态 {result.get('status', '已记录')}。"
                    "详情请到 ERP 同步中心查看。"
                )
            }
            msg_type = "text"
        self._call(
            "POST",
            "https://open.feishu.cn/open-apis/im/v1/messages/"
            + quote(message_id, safe="")
            + "/reply",
            params={"reply_in_thread": "false"},
            payload={"content": json.dumps(content, ensure_ascii=False), "msg_type": msg_type},
        )
