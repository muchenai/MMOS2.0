"""Reuse the verified FASC transport with the renewal's own business reference."""

from copy import deepcopy

from django.conf import settings

from .fadada_provider import (
    _PLACEHOLDER,
    FadadaConfigurationError,
    FadadaOnboardingProvider,
    _lookup,
    _resolve,
)


class FadadaRenewalProvider(FadadaOnboardingProvider):
    def build_renewal_payload(self, context):
        templates = getattr(settings, "FADADA_RENEWAL_TEMPLATE_PAYLOADS", {})
        payload = (
            templates.get(context["renewal"]["renewal_type"])
            if isinstance(templates, dict)
            else None
        )
        if not isinstance(payload, dict):
            raise FadadaConfigurationError("renewal_template_unconfigured")
        if _missing_variables(payload, context):
            raise FadadaConfigurationError("renewal_signing_materials_missing")
        payload = _resolve(deepcopy(payload), context)
        payload["transReferenceId"] = context["renewal"]["reference"]
        payload["initiator"] = {"idType": "corp", "openId": self._open_corp_id}
        payload.setdefault("autoStart", True)
        payload.setdefault("autoFinish", True)
        payload.setdefault("autoFillFinalize", True)
        payload.setdefault("signTaskSubject", f"续签合同-{context['person']['employee_no']}")
        if not self._payload_is_ready(payload) or _contains_missing(payload):
            raise FadadaConfigurationError("renewal_signing_materials_missing")
        return payload

    @staticmethod
    def _person_id_for_task(task_id, reference):
        from modules.hr.models import RenewalSigningAttempt

        attempt = RenewalSigningAttempt.objects.filter(reference=reference).first()
        if attempt is None or attempt.task_id not in (None, task_id):
            return 0
        return attempt.person_id


def _contains_missing(value):
    if isinstance(value, dict):
        return any(_contains_missing(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_missing(item) for item in value)
    return value is None or value == ""


def _missing_variables(value, context):
    if isinstance(value, dict):
        return any(_missing_variables(item, context) for item in value.values())
    if isinstance(value, list):
        return any(_missing_variables(item, context) for item in value)
    if isinstance(value, str):
        return any(
            _lookup(context, match.group(1) or match.group(2)) in (None, "")
            for match in _PLACEHOLDER.finditer(value)
        )
    return False
