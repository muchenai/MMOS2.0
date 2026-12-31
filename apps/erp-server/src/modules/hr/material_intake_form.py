"""Applicant-supplied onboarding material only."""

import re
from collections import Counter
from datetime import datetime
from pathlib import PurePosixPath

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables

from modules.integration.services import validate_direct_contract_pdf


def choices(*values):
    return [(value, value) for value in values]


MATERIAL_UPLOAD_FIELDS = {
    "identity_file": frozenset({".pdf", ".png", ".jpg"}),
    "education_file": frozenset({".pdf", ".png", ".jpg"}),
    "bank_file": frozenset({".pdf"}),
}

IMAGE_OR_PDF_ACCEPT = ".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
PDF_ONLY_ACCEPT = ".pdf,application/pdf"

MAINLAND_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
INTERNATIONAL_PHONE_RE = re.compile(r"^\+[1-9]\d{6,14}$")
MAINLAND_ID_RE = re.compile(
    r"^[1-9]\d{5}(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{3}[\dX]$"
)
MAINLAND_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
MAINLAND_ID_CHECK_CHARS = "10X98765432"
NON_MAINLAND_ID_RE = re.compile(r"^[A-Z0-9()\-]{5,30}$")
BANK_ACCOUNT_RE = re.compile(r"^\d{12,30}$")


def normalize_and_validate_phone(value: str) -> str:
    compact = re.sub(r"[\s-]+", "", value.strip())
    if compact.startswith("+86"):
        valid = bool(MAINLAND_PHONE_RE.fullmatch(compact[3:]))
    else:
        valid = bool(
            MAINLAND_PHONE_RE.fullmatch(compact) or INTERNATIONAL_PHONE_RE.fullmatch(compact)
        )
    if not valid:
        raise ValidationError(
            "请输入有效的 11 位大陆手机号，或以 + 开头的国际号码（如 +85291234567）。"
        )
    return compact


def is_valid_mainland_id_number(value: str) -> bool:
    if not MAINLAND_ID_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value[6:14], "%Y%m%d")
    except ValueError:
        return False
    total = sum(
        int(ch) * weight for ch, weight in zip(value[:17], MAINLAND_ID_WEIGHTS, strict=True)
    )
    return value[17] == MAINLAND_ID_CHECK_CHARS[total % 11]


def normalize_and_validate_identity_number(value: str, identity_type: str | None) -> str:
    if value is None:
        value = ""
    normalized = re.sub(r"\s+", "", value.strip()).upper()
    if identity_type == "中国大陆居民":
        if not is_valid_mainland_id_number(normalized):
            raise ValidationError("请输入有效的 18 位中国大陆居民身份证号码。")
    elif identity_type and not (
        NON_MAINLAND_ID_RE.fullmatch(normalized) and any(ch.isdigit() for ch in normalized)
    ):
        raise ValidationError("请输入 5～30 位有效证件号码（仅支持字母、数字及连字符/括号）。")
    return normalized


def normalize_and_validate_bank_account(value: str) -> str:
    compact = re.sub(r"\s+", "", value.strip())
    if not BANK_ACCOUNT_RE.fullmatch(compact):
        raise ValidationError("请输入 12～30 位纯数字银行卡号。")
    return compact


class PhoneCharField(forms.CharField):
    def clean(self, value):
        cleaned = super().clean(value)
        if not cleaned:
            return cleaned
        return normalize_and_validate_phone(cleaned)


class BankAccountCharField(forms.CharField):
    def clean(self, value):
        cleaned = super().clean(value)
        if not cleaned:
            return cleaned
        return normalize_and_validate_bank_account(cleaned)


class MaterialIntakeForm(forms.Form):
    name = forms.CharField(
        label="姓名",
        max_length=128,
        widget=forms.TextInput(attrs={"placeholder": "请输入真实姓名（与证件一致）"}),
    )
    phone = PhoneCharField(
        label="当前联系电话",
        max_length=40,
        widget=forms.TextInput(
            attrs={"inputmode": "tel", "placeholder": "请输入 11 位手机号（港澳台/外籍可填 +区号）"}
        ),
    )
    identity_type = forms.ChoiceField(
        label="人员类别", choices=choices("中国大陆居民", "港澳居民", "台胞居民", "外籍人士")
    )
    gender = forms.ChoiceField(label="性别", choices=choices("男", "女"))
    political_status = forms.ChoiceField(
        label="政治面貌",
        required=False,
        choices=[("", "请选择"), *choices("群众", "共青团员", "预备党员", "正式党员")],
    )
    ethnicity = forms.ChoiceField(
        label="民族",
        required=False,
        choices=[
            ("", "请选择"),
            *choices(
                "其他（外籍人士及其他未包含民族）",
                "汉族",
                "蒙古族",
                "回族",
                "藏族",
                "维吾尔族",
                "苗族",
                "彝族",
                "壮族",
                "布依族",
                "朝鲜族",
                "满族",
                "侗族",
                "瑶族",
                "白族",
                "土家族",
                "哈尼族",
                "哈萨克族",
                "傣族",
                "黎族",
                "傈僳族",
                "佤族",
                "畲族",
                "高山族",
                "拉祜族",
                "水族",
                "东乡族",
                "纳西族",
                "景颇族",
                "柯尔克孜族",
                "土族",
                "达斡尔族",
                "仫佬族",
                "羌族",
                "布朗族",
                "撒拉族",
                "毛南族",
                "仡佬族",
                "锡伯族",
                "阿昌族",
                "普米族",
                "塔吉克族",
                "怒族",
                "乌孜别克族",
                "俄罗斯族",
                "鄂温克族",
                "德昂族",
                "保安族",
                "裕固族",
                "京族",
            ),
        ],
    )
    native_place = forms.CharField(
        label="籍贯",
        required=False,
        max_length=180,
        widget=forms.TextInput(attrs={"placeholder": "例如 重庆市渝北区（选填）"}),
    )
    has_previous_name = forms.TypedChoiceField(
        label="是否有曾用名",
        choices=[("0", "没有"), ("1", "有")],
        coerce=lambda value: value == "1",
    )
    previous_name = forms.CharField(
        label="曾用名",
        max_length=128,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "如有曾用名请填写"}),
    )
    identity_number = forms.CharField(
        label="证件号码",
        max_length=64,
        widget=forms.TextInput(attrs={"placeholder": "请输入 18 位身份证号或对应证件号码"}),
    )
    entered_on = forms.DateField(
        label="首次入境日期",
        required=False,
        input_formats=["%Y-%m-%d", "%Y/%m/%d"],
        widget=forms.TextInput(
            attrs={"type": "text", "inputmode": "numeric", "placeholder": "例如 2026-01-15"}
        ),
    )
    leaves_on = forms.DateField(
        label="预计离境日期",
        required=False,
        input_formats=["%Y-%m-%d", "%Y/%m/%d"],
        widget=forms.TextInput(
            attrs={"type": "text", "inputmode": "numeric", "placeholder": "例如 2026-06-30"}
        ),
    )
    identity_file = forms.FileField(
        label="证件附件",
        widget=forms.FileInput(attrs={"accept": IMAGE_OR_PDF_ACCEPT}),
    )
    address = forms.CharField(
        label="当前联系地址",
        max_length=300,
        widget=forms.TextInput(attrs={"placeholder": "请输入当前实际居住/通讯地址"}),
    )
    emergency_name = forms.CharField(
        label="紧急联系人",
        max_length=128,
        widget=forms.TextInput(attrs={"placeholder": "请输入紧急联系人姓名"}),
    )
    emergency_relationship = forms.CharField(
        label="紧急联系关系",
        max_length=80,
        widget=forms.TextInput(attrs={"placeholder": "例如 父母、配偶、兄弟姐妹"}),
    )
    emergency_phone = PhoneCharField(
        label="紧急联系人电话",
        max_length=40,
        widget=forms.TextInput(attrs={"inputmode": "tel", "placeholder": "请输入紧急联系人手机号"}),
    )
    education = forms.ChoiceField(
        label="学历", choices=choices("大专", "成人本科", "本科", "硕士研究生", "博士研究生")
    )
    school = forms.CharField(
        label="学校",
        max_length=180,
        widget=forms.TextInput(attrs={"placeholder": "请输入毕业或就读院校全称"}),
    )
    major = forms.CharField(
        label="专业",
        max_length=180,
        widget=forms.TextInput(attrs={"placeholder": "请输入所学专业名称"}),
    )
    graduation = forms.ChoiceField(
        label="毕业年月",
        choices=[
            ("", "请选择"),
            *choices(*(f"{year}年6月" for year in range(2029, 2019, -1)), "2019年及往届"),
        ],
    )
    english = forms.ChoiceField(
        label="英语水平",
        choices=choices(
            "无",
            "CET4",
            "CET6",
            "TEM4",
            "TEM8",
            "雅思6.5及以上",
            "托福100及以上",
            "俄语专业八级",
        ),
    )
    education_file = forms.FileField(
        label="学历证明附件",
        widget=forms.FileInput(attrs={"accept": IMAGE_OR_PDF_ACCEPT}),
    )
    bank = forms.ChoiceField(label="银行", choices=choices("招商银行", "浙商银行", "其他银行"))
    bank_account = BankAccountCharField(
        label="银行卡号",
        max_length=64,
        widget=forms.TextInput(
            attrs={"inputmode": "numeric", "placeholder": "请输入本人纯数字银行卡号（12～30位）"}
        ),
    )
    bank_branch = forms.CharField(
        label="开户行（其他银行请包含银行名称）",
        max_length=200,
        widget=forms.TextInput(
            attrs={"placeholder": "例如 招商银行重庆两江支行（其他银行含银行全称）"}
        ),
    )
    bank_file = forms.FileField(
        label="银行卡附件（正反面 PDF）",
        widget=forms.FileInput(attrs={"accept": PDF_ONLY_ACCEPT}),
    )

    def clean(self):
        data = super().clean()
        if data.get("has_previous_name") and not data.get("previous_name"):
            self.add_error("previous_name", "请填写曾用名。")
        identity_type = data.get("identity_type")
        identity_number = data.get("identity_number")
        if identity_number:
            try:
                data["identity_number"] = normalize_and_validate_identity_number(
                    identity_number, identity_type
                )
            except ValidationError as exc:
                self.add_error("identity_number", exc)
        if identity_type not in (None, "中国大陆居民"):
            for field in ("entered_on", "leaves_on"):
                if not data.get(field):
                    self.add_error(field, "当前证件类别需要填写此日期。")
        for field in MATERIAL_UPLOAD_FIELDS:
            file = data.get(field)
            if file is not None:
                self._check_upload(field, file)
        return data

    def _check_upload(self, field, file):
        maximum = getattr(settings, "HR_MATERIAL_UPLOAD_MAX_BYTES", 10 * 1024 * 1024)
        if file.size > maximum:
            self.add_error(field, "文件超过本环境允许的大小。")
            return
        if file.content_type == "application/pdf":
            valid = validate_direct_contract_pdf(file.read())
        else:
            prefix = file.read(16)
            valid = field != "bank_file" and (
                (
                    file.content_type == "image/png"
                    and prefix.startswith(bytes.fromhex("89504e470d0a1a0a"))
                )
                or (
                    file.content_type == "image/jpeg" and prefix.startswith(bytes.fromhex("ffd8ff"))
                )
            )
        file.seek(0)
        if not valid:
            self.add_error(
                field,
                "请上传有效 PDF。" if field == "bank_file" else "请上传有效 PDF、PNG 或 JPG。",
            )


CONTACT_FIELDS = ("phone", "address", "emergency_name", "emergency_relationship", "emergency_phone")
EDUCATION_FIELDS = ("education", "school", "major", "graduation", "english")
PERSONAL_FIELDS = (
    "name",
    "identity_type",
    "gender",
    "political_status",
    "ethnicity",
    "native_place",
    "has_previous_name",
    "previous_name",
    "identity_number",
    "entered_on",
    "leaves_on",
)
BANK_FIELDS = ("bank", "bank_account", "bank_branch")
OVERRIDE_FIELDS = {
    "contact": CONTACT_FIELDS,
    "education": EDUCATION_FIELDS,
    "personal": PERSONAL_FIELDS,
    "bank": BANK_FIELDS,
}


def material_attachment_path_valid(intake_id, field, path):
    extensions = MATERIAL_UPLOAD_FIELDS.get(field)
    if not extensions or not isinstance(path, str):
        return False
    suffixes = "|".join(re.escape(suffix) for suffix in sorted(extensions))
    return bool(
        re.fullmatch(
            rf"hr/onboarding-materials/{intake_id}/(?:corrections/{field}/)?[0-9a-f]{{32}}(?:{suffixes})",
            path,
        )
    )


def contact_text(value):
    if isinstance(value, str):
        return value
    # Old JSON submissions may hold a numeric telephone. Keep the original JSON as evidence.
    if type(value) is int:
        return str(value)
    return None


@sensitive_variables()
def effective_material_fields(intake):
    fields = dict(intake.materials) if isinstance(intake.materials, dict) else {}
    for category, allowed in OVERRIDE_FIELDS.items():
        overrides = getattr(intake, f"{category}_overrides", None)
        if isinstance(overrides, dict):
            fields.update({key: overrides[key] for key in allowed if key in overrides})
    for key in CONTACT_FIELDS:
        if key in fields:
            fields[key] = contact_text(fields[key])
    return fields


@sensitive_variables()
def saved_material_check(intake):
    """Recheck the confirmed applicant rules against the saved form and upload receipts."""
    fields = effective_material_fields(intake)
    previous_name = fields.get("has_previous_name")
    if isinstance(previous_name, bool):
        fields["has_previous_name"] = "1" if previous_name else "0"
    form = MaterialIntakeForm(data=fields)
    for field in MATERIAL_UPLOAD_FIELDS:
        form.fields[field].required = False
    missing = set(form.errors) - {"political_status", "ethnicity", "native_place"}
    attachments = intake.attachment_paths if isinstance(intake.attachment_paths, dict) else {}
    used_paths = Counter(path for path in attachments.values() if isinstance(path, str))
    for field, extensions in MATERIAL_UPLOAD_FIELDS.items():
        path = attachments.get(field)
        # Historical submissions used other filenames at the intake root.
        legacy = isinstance(path, str) and (
            PurePosixPath(path).parts[:-1] == ("hr", "onboarding-materials", str(intake.pk))
            and PurePosixPath(path).suffix.lower() in extensions
            and "\\" not in path
        )
        if (
            not (legacy or material_attachment_path_valid(intake.pk, field, path))
            or used_paths[path] != 1
        ):
            missing.add(field)
    return {
        "state": "INCOMPLETE" if missing else "COMPLETE",
        "missing_fields": [
            definition.label for field, definition in form.fields.items() if field in missing
        ],
    }
