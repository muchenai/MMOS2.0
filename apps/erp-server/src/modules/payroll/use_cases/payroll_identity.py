"""员工身份证号 Fernet 密文存储、查重摘要与脱敏展示。

与 `part_time_settlement_identity.py` / `person_bank_accounts.py` 同构：
- 密钥通过 `PAYROLL_IDENTITY_ENCRYPTION_KEYS` / `ACTIVE_KEY` / `LOOKUP_KEY` 配置；
- 所有加密/解密路径均标记 `@sensitive_variables()`；
- 默认展示严格隐藏出生日期段（18 位身份证格式为 `前6位 + ******** + 后4位`）。
"""

from __future__ import annotations

import hashlib
import hmac
import re

from cryptography.fernet import Fernet
from django.conf import settings
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import PayrollPersonIdentity

ID_CARD_MAINLAND_18_PATTERN = re.compile(r"^\d{17}[\dX]$")
ID_CARD_MAINLAND_15_PATTERN = re.compile(r"^\d{15}$")
ID_CARD_GENERAL_PATTERN = re.compile(r"^[0-9A-Z()]{6,20}$")
ID_CARD_PATTERN = ID_CARD_GENERAL_PATTERN
ID_CARD_PARENS_PATTERN = re.compile(r"^[0-9A-Z]+\([0-9A-Z]\)$")


def validate_id_number(value: str) -> str:
    """校验身份证件号格式，拦截空格、乱码与纯字母，兼容 18/15 位大陆身份证及港澳台/护照号。"""
    if not isinstance(value, str):
        raise HttpError(422, "身份证件号格式无效，请重新输入")
    raw = value.strip()
    if not raw:
        raise HttpError(422, "请输入身份证件号")
    if re.search(r"\s", raw):
        raise HttpError(422, "身份证件号不可包含空格，请检查后重新输入")
    canonical = raw.replace("（", "(").replace("）", ")").upper()
    if ID_CARD_MAINLAND_18_PATTERN.fullmatch(canonical) or ID_CARD_MAINLAND_15_PATTERN.fullmatch(
        canonical
    ):
        return canonical
    if not ID_CARD_GENERAL_PATTERN.fullmatch(canonical) or not re.search(r"\d", canonical):
        raise HttpError(
            422,
            "身份证件号格式无效：请输入 18 位中国大陆身份证号，或 6~20 位含数字的"
            "有效通行证/护照号（不可包含空格或纯字母）",
        )
    if ("(" in canonical or ")" in canonical) and not ID_CARD_PARENS_PATTERN.fullmatch(canonical):
        raise HttpError(422, "身份证件号括号格式无效，请检查后重新输入")
    return canonical


def _identity_keys():
    ring = getattr(settings, "PAYROLL_IDENTITY_ENCRYPTION_KEYS", {})
    active = getattr(settings, "PAYROLL_IDENTITY_ACTIVE_KEY", "")
    lookup = getattr(settings, "PAYROLL_IDENTITY_LOOKUP_KEY", "")
    if (
        not isinstance(ring, dict)
        or active not in ring
        or not isinstance(lookup, str)
        or len(lookup) < 32
    ):
        raise ValueError("payroll_identity_keys_unavailable")
    try:
        ciphers = {
            version: Fernet(value.encode() if isinstance(value, str) else value)
            for version, value in ring.items()
        }
    except (TypeError, ValueError):
        raise ValueError("payroll_identity_keys_unavailable") from None
    return ciphers, active, lookup.encode()


def payroll_identity_storage_ready() -> bool:
    try:
        _identity_keys()
    except ValueError:
        return False
    return True


def canonical_id_number(value: str | None) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(value.split()).replace("（", "(").replace("）", ")").upper()


def mask_id_number(value: str | None) -> str:
    """隐藏身份证出生日期段：18 位保留前 6 后 4，15 位保留前 6 后 3，其余证件保留前 4 后 4。"""
    canonical = canonical_id_number(value)
    if not canonical:
        return ""
    length = len(canonical)
    if length == 18:
        return f"{canonical[:6]}********{canonical[-4:]}"
    if length == 15:
        return f"{canonical[:6]}******{canonical[-3:]}"
    if length <= 8:
        return canonical[:2] + "*" * max(0, length - 4) + canonical[-2:]
    return canonical[:4] + "*" * (length - 8) + canonical[-4:]


@sensitive_variables()
def encrypt_id_number(value: str) -> tuple[str, str, str, str]:
    canonical = validate_id_number(value)
    try:
        ring, active, lookup = _identity_keys()
    except ValueError:
        raise HttpError(503, "员工证件加密密钥尚未配置，无法保存身份证号") from None
    ciphertext = ring[active].encrypt(canonical.encode()).decode()
    digest = hmac.new(lookup, canonical.encode(), hashlib.sha256).hexdigest()
    masked = mask_id_number(canonical)
    return ciphertext, active, digest, masked


@sensitive_variables()
def decrypt_id_number(identity: PayrollPersonIdentity) -> str:
    try:
        ring, _, _ = _identity_keys()
        cipher = ring.get(identity.id_number_key_version)
        if cipher is None:
            raise ValueError("key_version_missing")
        return cipher.decrypt(identity.id_number_ciphertext.encode()).decode()
    except Exception:
        raise HttpError(503, "员工证件解密密钥不可用，请检查密钥配置") from None


@sensitive_variables()
def id_number_digest_for_lookup(value: str) -> str | None:
    """计算证件号的查重摘要（仅用于零明文核验比对，未配置密钥时返回 None）。"""
    canonical = canonical_id_number(value)
    if not canonical:
        return None
    try:
        _, _, lookup = _identity_keys()
    except ValueError:
        return None
    return hmac.new(lookup, canonical.encode(), hashlib.sha256).hexdigest()


@sensitive_variables()
def save_person_identity(*, person_id: int, id_number: str, actor) -> PayrollPersonIdentity:
    from .monthly_adjustments import withdraw_person_calculated_drafts

    ciphertext, key_version, digest, masked = encrypt_id_number(id_number)
    previous_digest = (
        PayrollPersonIdentity.objects.filter(person_id=person_id)
        .values_list("id_number_digest", flat=True)
        .first()
    )
    identity, _ = PayrollPersonIdentity.objects.update_or_create(
        person_id=person_id,
        defaults={
            "id_number_ciphertext": ciphertext,
            "id_number_key_version": key_version,
            "id_number_digest": digest,
            "id_number_masked": masked,
            "updated_by": actor if getattr(actor, "pk", None) else None,
        },
    )
    if previous_digest != digest:
        withdraw_person_calculated_drafts(person_id)
    return identity
