"""归档的身份密文与绑定指纹。分用途密钥不能退回 Django SECRET_KEY。"""

import hashlib
import json

from cryptography.fernet import Fernet
from django.conf import settings
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


@sensitive_variables()
def identity_fingerprint(account_id, bank, document, phone):
    # 证件、卡号和电话均不得作为普通摘要落盘。人员变更后须重新送审。
    from django.utils.crypto import salted_hmac

    return salted_hmac(
        "payroll:close:identity:v1",
        json.dumps([account_id, bank, document, phone], separators=(",", ":")),
        algorithm="sha256",
    ).hexdigest()


@sensitive_variables()
def identity_cipher(version):
    try:
        return Fernet(settings.PAYROLL_CLOSE_ENCRYPTION_KEYS[version])
    except (KeyError, TypeError, ValueError):
        raise HttpError(503, "工资归档专用密钥未配置或不可读") from None


@sensitive_variables()
def freeze_identity(bank, document, phone):
    version = settings.PAYROLL_CLOSE_ACTIVE_KEY
    data = {"bank_number": bank, "document_number": document, "phone": phone or ""}
    return version, identity_cipher(version).encrypt(
        json.dumps(data, separators=(",", ":")).encode()
    ).decode()


@sensitive_variables()
def thaw_identity(row):
    cipher = identity_cipher(row.key_version)
    try:
        return json.loads(cipher.decrypt(row.identity_ciphertext.encode()))
    except Exception:
        raise HttpError(503, "归档身份快照无法核验，拒绝明文导出") from None
