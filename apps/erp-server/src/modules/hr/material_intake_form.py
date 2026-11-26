"""Applicant-supplied onboarding material only."""

from collections import Counter
from pathlib import PurePosixPath

from django import forms
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from modules.integration.services import validate_direct_contract_pdf


def choices(*values):
    return [(value, value) for value in values]


MATERIAL_UPLOAD_FIELDS = {
    "identity_file": frozenset({".pdf", ".png", ".jpg"}),
    "education_file": frozenset({".pdf", ".png", ".jpg"}),
    "bank_file": frozenset({".pdf"}),
}


class MaterialIntakeForm(forms.Form):
    name = forms.CharField(label="姓名", max_length=128)
    phone = forms.CharField(label="当前联系电话", max_length=40)
    identity_type = forms.ChoiceField(
        label="人员类别", choices=choices("中国大陆居民", "港澳居民", "台胞居民", "外籍人士")
    )
    gender = forms.ChoiceField(label="性别", choices=choices("男", "女"))
    has_previous_name = forms.TypedChoiceField(
        label="是否有曾用名",
        choices=[("0", "没有"), ("1", "有")],
        coerce=lambda value: value == "1",
    )
    previous_name = forms.CharField(label="曾用名", max_length=128, required=False)
    identity_number = forms.CharField(label="证件号码", max_length=64)
    entered_on = forms.DateField(
        label="首次入境日期", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    leaves_on = forms.DateField(
        label="预计离境日期", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    identity_file = forms.FileField(label="证件附件")
    address = forms.CharField(label="当前联系地址", max_length=300)
    emergency_name = forms.CharField(label="紧急联系人", max_length=128)
    emergency_relationship = forms.CharField(label="紧急联系关系", max_length=80)
    emergency_phone = forms.CharField(label="紧急联系人电话", max_length=40)
    education = forms.ChoiceField(
        label="学历", choices=choices("大专", "成人本科", "本科", "研究生", "硕士研究生")
    )
    school = forms.CharField(label="学校", max_length=180)
    major = forms.CharField(label="专业", max_length=180)
    graduation = forms.ChoiceField(
        label="毕业年月",
        choices=choices(*(f"{year}年6月" for year in range(2029, 2019, -1)), "2019年及往届"),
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
            "英语四、六级 TOPIK5级 朝鲜语专四、专八",
        ),
    )
    education_file = forms.FileField(label="学历证明附件")
    bank = forms.ChoiceField(label="银行", choices=choices("招商银行", "浙商银行", "其他银行"))
    bank_account = forms.CharField(label="银行卡号", max_length=64)
    bank_branch = forms.CharField(label="开户行（其他银行请包含银行名称）", max_length=200)
    bank_file = forms.FileField(label="银行卡附件（正反面 PDF）")

    def clean(self):
        data = super().clean()
        if data.get("has_previous_name") and not data.get("previous_name"):
            self.add_error("previous_name", "请填写曾用名。")
        if data.get("identity_type") not in (None, "中国大陆居民"):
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
    overrides = intake.contact_overrides
    if isinstance(overrides, dict):
        fields.update({key: overrides[key] for key in CONTACT_FIELDS if key in overrides})
    overrides = intake.education_overrides
    if isinstance(overrides, dict):
        fields.update({key: overrides[key] for key in EDUCATION_FIELDS if key in overrides})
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
    missing = set(form.errors)
    attachments = intake.attachment_paths if isinstance(intake.attachment_paths, dict) else {}
    used_paths = Counter(path for path in attachments.values() if isinstance(path, str))
    prefix = ("hr", "onboarding-materials", str(intake.pk))
    for field, extensions in MATERIAL_UPLOAD_FIELDS.items():
        path = attachments.get(field)
        if (
            not isinstance(path, str)
            or not path
            or used_paths[path] != 1
            or PurePosixPath(path).parts[:-1] != prefix
            or PurePosixPath(path).suffix.lower() not in extensions
        ):
            missing.add(field)
    return {
        "state": "INCOMPLETE" if missing else "COMPLETE",
        "missing_fields": [
            definition.label for field, definition in form.fields.items() if field in missing
        ],
    }
