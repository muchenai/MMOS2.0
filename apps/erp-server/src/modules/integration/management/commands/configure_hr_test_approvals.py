"""Inspect Feishu HR test approval definitions, emit .env overrides, and optionally subscribe."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from django.core.management.base import BaseCommand, CommandError

from modules.integration.feishu.approval_field_mapping import default_display_mappings
from modules.integration.feishu.apps import approval_app, business_app, login_app
from modules.integration.feishu.oauth_client import TENANT_TOKEN_URL

APPROVAL_V4_BASE = "https://open.feishu.cn/open-apis/approval/v4/approvals"
ALREADY_SUBSCRIBED_CODE = 1390007


def _collect_widgets(nodes, *, parent_id: str | None = None, out: dict | None = None):
    if out is None:
        out = {}
    if not isinstance(nodes, list):
        return out
    for node in nodes:
        if not isinstance(node, dict):
            continue
        widget_id = node.get("id")
        if isinstance(widget_id, str) and widget_id:
            out[widget_id] = {
                "id": widget_id,
                "name": str(node.get("name") or "").strip(),
                "type": str(node.get("type") or "").strip(),
                "parent_id": parent_id,
            }
        for child_key in ("children", "widgetList"):
            children = node.get(child_key)
            if isinstance(children, list):
                _collect_widgets(
                    children,
                    parent_id=widget_id if isinstance(widget_id, str) and widget_id else parent_id,
                    out=out,
                )
    return out


def _parse_form_widgets(definition_data: dict) -> dict[str, dict]:
    raw_form = definition_data.get("form")
    if isinstance(raw_form, str):
        try:
            raw_form = json.loads(raw_form)
        except ValueError:
            return {}
    if isinstance(raw_form, dict):
        raw_form = raw_form.get("form") or raw_form.get("widgetList") or []
    return _collect_widgets(raw_form)


_WIDGET_NAME_ALIASES = {
    "申请人": ("转正人", "调岗人"),
    "工作号": ("申请人", "转正人", "调岗人"),
    "入职时间": ("入职日期",),
}


def _match_widget(
    prod_widget: dict | None,
    test_widgets: dict[str, dict],
    prod_widgets: dict[str, dict] | None = None,
) -> str | None:
    if not prod_widget:
        return None
    prod_name = prod_widget.get("name") or ""
    prod_type = prod_widget.get("type") or ""
    candidate_names = [prod_name, *_WIDGET_NAME_ALIASES.get(prod_name, ())]
    for name in candidate_names:
        if not name:
            continue
        exact = [
            wid
            for wid, info in test_widgets.items()
            if info["name"] == name and (not prod_type or info["type"] == prod_type)
        ]
        if len(exact) == 1:
            return exact[0]
        by_name = [wid for wid, info in test_widgets.items() if info["name"] == name]
        if len(by_name) == 1:
            return by_name[0]
    # Fallback for singleton contact widgets (e.g., 申请人 -> 转正人).
    if prod_type == "contact" and prod_widgets:
        prod_contacts = [wid for wid, info in prod_widgets.items() if info.get("type") == "contact"]
        test_contacts = [wid for wid, info in test_widgets.items() if info.get("type") == "contact"]
        if len(prod_contacts) == 1 and len(test_contacts) == 1:
            return test_contacts[0]
    return None


GROUP_WIDGET_PREFIXES = {
    "leaveGroupV2": ("widgetLeave",),
    "workGroup": ("widgetWorkGroup",),
    "outGroup": ("widgetOutGroup",),
    "tripGroup": ("widget1792762032", "widgetTripGroup"),
}


def _group_prefix_present(widget_id: str, test_widgets: dict[str, dict]) -> bool:
    test_types = {info.get("type") for info in test_widgets.values()}
    for group_type, prefixes in GROUP_WIDGET_PREFIXES.items():
        if group_type in test_types and any(widget_id.startswith(p) for p in prefixes):
            return True
    return False


def _build_override_entry(
    baseline,
    test_code: str,
    test_widgets: dict[str, dict],
    prod_widgets: dict[str, dict] | None = None,
) -> tuple[dict, list[str], list[str]]:
    changed_fields: dict[str, str] = {}
    missing_fields: list[str] = []
    remapped_notes: list[str] = []
    for logical_key, widget_id in baseline.fields.items():
        if widget_id in test_widgets or _group_prefix_present(widget_id, test_widgets):
            continue
        # Skip legacy mapped keys that are already absent from the live production template.
        if prod_widgets is not None and widget_id not in prod_widgets:
            continue
        matched = _match_widget((prod_widgets or {}).get(widget_id), test_widgets, prod_widgets)
        if matched:
            changed_fields[logical_key] = matched
            remapped_notes.append(f"{logical_key}: {widget_id} -> {matched}")
        else:
            missing_fields.append(f"{logical_key}({widget_id})")

    entry: dict = {"approval_code": test_code}
    if changed_fields:
        entry["fields"] = changed_fields

    if (
        baseline.subject_widget_id
        and baseline.subject_widget_id not in test_widgets
        and not _group_prefix_present(baseline.subject_widget_id, test_widgets)
        and (prod_widgets is None or baseline.subject_widget_id in prod_widgets)
    ):
        mapped_subject = None
        for logical_key, original_widget in baseline.fields.items():
            if original_widget == baseline.subject_widget_id and logical_key in changed_fields:
                mapped_subject = changed_fields[logical_key]
                break
        if not mapped_subject:
            mapped_subject = _match_widget(
                (prod_widgets or {}).get(baseline.subject_widget_id), test_widgets, prod_widgets
            )
        if mapped_subject:
            entry["subject_widget_id"] = mapped_subject
            remapped_notes.append(
                f"subject_widget_id: {baseline.subject_widget_id} -> {mapped_subject}"
            )
        else:
            missing_fields.append(f"subject_widget_id({baseline.subject_widget_id})")

    if baseline.container_widget_ids:
        containers = []
        container_changed = False
        for cid in baseline.container_widget_ids:
            if (
                cid in test_widgets
                or _group_prefix_present(cid, test_widgets)
                or (prod_widgets is not None and cid not in prod_widgets)
            ):
                containers.append(cid)
            else:
                matched = _match_widget((prod_widgets or {}).get(cid), test_widgets, prod_widgets)
                if matched:
                    containers.append(matched)
                    container_changed = True
                    remapped_notes.append(f"container: {cid} -> {matched}")
                else:
                    missing_fields.append(f"container({cid})")
        if container_changed and containers:
            entry["container_widget_ids"] = containers

    return entry, remapped_notes, missing_fields


class Command(BaseCommand):
    help = (
        "校验复制出来的飞书人事测试审批模板（widget_id、发布状态），"
        "输出可直接粘贴进 .env 的 FEISHU_HR_APPROVAL_OVERRIDES，并可一键订阅事件。"
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--codes-json",
            help=(
                "JSON 字符串或 JSON 文件路径，"
                "键为审批类型（如 PROBATION_CONVERSION），值为 definitionCode"
            ),
        )
        parser.add_argument(
            "--app-profile",
            choices=("auto", "hr", "directory"),
            default="auto",
            help="用于读取和订阅的飞书应用配置（默认 auto，跟随当前审批应用）",
        )
        parser.add_argument(
            "--subscribe",
            action="store_true",
            help="同时调用飞书 approval/v4/approvals/{code}/subscribe 为测试模板订阅事件",
        )
        for approval_type in default_display_mappings():
            flag = "--" + approval_type.lower().replace("_", "-")
            parser.add_argument(flag, dest=approval_type, default="")

    def _resolve_codes(self, options) -> dict[str, str]:
        valid_types = set(default_display_mappings())
        codes: dict[str, str] = {}
        raw_json = options.get("codes_json")
        if raw_json:
            candidate = Path(raw_json)
            payload = (
                candidate.read_text(encoding="utf-8") if candidate.is_file() else raw_json
            )
            try:
                parsed = json.loads(payload)
            except ValueError as exc:
                raise CommandError(f"--codes-json 不是合法 JSON：{exc}") from None
            if not isinstance(parsed, dict):
                raise CommandError("--codes-json 必须是 JSON 对象")
            for key, value in parsed.items():
                if key not in valid_types:
                    raise CommandError(f"未知审批类型：{key}")
                if isinstance(value, str) and value.strip():
                    codes[key] = value.strip()
        for approval_type in valid_types:
            value = (options.get(approval_type) or "").strip()
            if value:
                codes[approval_type] = value
        if not codes:
            raise CommandError(
                "请通过 --codes-json 或各类型参数（如 --probation-conversion=...）"
                "至少提供一个测试模板 definitionCode"
            )
        return codes

    def _select_app(self, profile: str):
        if profile == "hr":
            return business_app("hr").require_credentials()
        if profile == "directory":
            return login_app().require_credentials()
        return approval_app().require_credentials()

    def handle(self, *args, **options):
        codes = self._resolve_codes(options)
        baselines = default_display_mappings()
        app = self._select_app(options["app_profile"])
        subscribe = bool(options["subscribe"])

        with httpx.Client(timeout=15, follow_redirects=False) as client:
            token_resp = client.post(
                TENANT_TOKEN_URL,
                json={"app_id": app.app_id, "app_secret": app.app_secret},
            )
            token_body = token_resp.json()
            if token_resp.status_code != 200 or token_body.get("code") != 0:
                raise CommandError(f"获取飞书 tenant_access_token 失败：{token_body}")
            token = token_body["tenant_access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            def fetch_definition(approval_code: str) -> tuple[dict | None, str | None]:
                resp = client.get(f"{APPROVAL_V4_BASE}/{approval_code}", headers=headers)
                body = resp.json()
                if resp.status_code != 200 or body.get("code") != 0:
                    return None, f"code={body.get('code')} msg={body.get('msg')}"
                return body.get("data") or {}, None

            overrides: dict[str, dict] = {}
            warnings: list[str] = []

            for approval_type, test_code in codes.items():
                baseline = baselines[approval_type]
                if test_code == baseline.approval_code:
                    warnings.append(f"{approval_type}: 传入的 code 与正式模板相同，已跳过覆写")
                    continue

                test_data, err = fetch_definition(test_code)
                if err or test_data is None:
                    self.stdout.write(
                        self.style.ERROR(f"[读取失败] {approval_type} ({test_code}): {err}")
                    )
                    warnings.append(f"{approval_type}: 无法读取模板定义（{err}）")
                    continue

                test_name = test_data.get("approval_name") or "未命名"
                test_status = test_data.get("status") or "UNKNOWN"
                test_widgets = _parse_form_widgets(test_data)

                # First check if all baseline widgets exist directly without fetching prod.
                all_baseline_ids = set(baseline.fields.values())
                if baseline.subject_widget_id:
                    all_baseline_ids.add(baseline.subject_widget_id)
                all_baseline_ids.update(baseline.container_widget_ids)

                prod_widgets = None
                if not all_baseline_ids.issubset(test_widgets):
                    prod_data, _ = fetch_definition(baseline.approval_code)
                    if prod_data:
                        prod_widgets = _parse_form_widgets(prod_data)

                entry, remapped, missing = _build_override_entry(
                    baseline, test_code, test_widgets, prod_widgets
                )
                overrides[approval_type] = entry

                sub_status = "未订阅（未传 --subscribe）"
                if subscribe:
                    sub_resp = client.post(
                        f"{APPROVAL_V4_BASE}/{test_code}/subscribe", headers=headers
                    )
                    sub_body = sub_resp.json()
                    sub_code = sub_body.get("code")
                    if sub_resp.status_code == 200 and sub_code == 0:
                        sub_status = "订阅成功"
                    elif sub_code == ALREADY_SUBSCRIBED_CODE:
                        sub_status = "已订阅（幂等跳过）"
                    else:
                        sub_status = f"订阅失败(code={sub_code}, msg={sub_body.get('msg')})"
                        warnings.append(f"{approval_type}: {sub_status}")

                status_note = (
                    f"{test_status}"
                    if test_status == "ACTIVE"
                    else f"{test_status} [警告：尚未发布启用！]"
                )
                if test_status != "ACTIVE":
                    warnings.append(
                        f"{approval_type} ({test_name}) 状态为 {test_status}，请先在飞书后台点发布"
                    )
                if missing:
                    warnings.append(f"{approval_type} 存在未匹配控件：{', '.join(missing)}")

                self.stdout.write(
                    f"[OK] {approval_type} | {test_name} | {test_code} | "
                    f"状态={status_note} | 控件={len(test_widgets)} | "
                    f"重映射={len(remapped)} | 缺失={len(missing)} | {sub_status}"
                )
                for note in remapped:
                    self.stdout.write(f"     重映射: {note}")
                for item in missing:
                    self.stdout.write(self.style.WARNING(f"     未匹配: {item}"))

            self.stdout.write("")
            self.stdout.write("=== 可直接贴入测试机 .env 的配置 ===")
            encoded = json.dumps(overrides, ensure_ascii=False, separators=(",", ":"))
            self.stdout.write(f"FEISHU_HR_APPROVAL_OVERRIDES={encoded}")
            if warnings:
                self.stdout.write("")
                self.stdout.write(self.style.WARNING("=== 需人工确认事项 ==="))
                for warning in warnings:
                    self.stdout.write(self.style.WARNING(f"- {warning}"))
