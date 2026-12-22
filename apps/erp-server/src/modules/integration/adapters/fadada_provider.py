"""Real FASC v5.1 provider for the controlled HR onboarding contract flow."""

from __future__ import annotations

import logging
import re
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.utils.dateparse import parse_datetime

from modules.hr.models import (
    Candidate,
    ContractSigningEntityConfig,
    EmploymentContract,
    OnboardingMaterialIntake,
    PendingOnboarding,
    Person,
)
from modules.hr.services import (
    contract_template_blocker,
    resolve_contract_type,
)

from ..direct_contract_types import DirectContractPreparation, DirectContractResult
from .fadada import FadadaClient, FadadaError

logger = logging.getLogger("modules.integration.fadada")

_PLACEHOLDER = re.compile(r"\$\{([A-Za-z0-9_.-]+)\}|\{\{([A-Za-z0-9_.-]+)\}\}")
_TERMINAL_FAILURE_STATUSES = frozenset({"task_terminated", "expired", "revoked"})
_IDENTITY_KEYS = ("actorOpenId", "actorFDDId", "accountName", "identNameForMatch")
_RECOGNIZED_FADADA_SOURCES = ("fadada_direct", "fadada_word_pdf")
_WORD_PDF_RENDER_MODES = ("word_pdf", "external_claimed")
_WORD_PDF_TERMINAL_UNSIGNED_STATES = frozenset(
    {"failed", "terminated", "cancelled", "revoked", "expired", "abolished"}
)


class FadadaConfigurationError(FadadaError):
    """The private Fadada configuration cannot create a valid template request."""


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (datetime,)):
        return value.isoformat()
    return str(value)


def _lookup(context: dict[str, Any], path: str) -> Any:
    current: Any = context
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def _resolve(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {key: _resolve(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve(item, context) for item in value]
    if not isinstance(value, str):
        return value
    matches = list(_PLACEHOLDER.finditer(value))
    if not matches:
        return value
    if len(matches) == 1 and matches[0].span() == (0, len(value)):
        return _lookup(context, matches[0].group(1) or matches[0].group(2))

    def replace(match):
        return _text(_lookup(context, match.group(1) or match.group(2)))

    return _PLACEHOLDER.sub(replace, value)


def _drop_empty(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _drop_empty(item) for key, item in value.items() if item is not None and item != ""
        }
    if isinstance(value, list):
        return [_drop_empty(item) for item in value]
    return value


def _path_value(value: Any, path: str) -> Any:
    current = value
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _parse_provider_time(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if number > 100_000_000_000:
            number /= 1000
        return datetime.fromtimestamp(number, tz=UTC)
    if isinstance(value, str) and value.strip().isdigit():
        return _parse_provider_time(int(value.strip()))
    if isinstance(value, str):
        parsed = parse_datetime(value.strip())
        if parsed is None:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed
    return None


def _object_name(value: Any) -> str:
    return _text(getattr(value, "name", ""))


class FadadaOnboardingProvider:
    """Adapt the verified MMOS onboarding facts to FASC template APIs.

    The template payload is deliberately supplied as private JSON configuration. Fadada
    templates own their actor and control IDs, so the provider does not invent field
    mappings. It only resolves `${...}` values from the already verified onboarding
    snapshot and enforces the FASC request invariants. Both ``{{path}}`` and
    ``${path}`` placeholders are accepted; the former is convenient in Docker
    environment JSON because it does not trigger Compose interpolation.
    """

    def __init__(self, *, client: FadadaClient | None = None, http=None):
        service_url = getattr(settings, "FADADA_SERVICE_URL", "https://uat-api.fadada.com/api/v5")
        app_id = getattr(settings, "FADADA_APP_ID", "")
        app_secret = getattr(settings, "FADADA_APP_SECRET", "")
        if client is None:
            try:
                client = FadadaClient(
                    service_url=service_url,
                    app_id=app_id,
                    app_secret=app_secret,
                    http=http,
                    timeout=float(getattr(settings, "FADADA_REQUEST_TIMEOUT_SECONDS", 15)),
                    download_max_bytes=int(
                        getattr(settings, "FADADA_DOWNLOAD_MAX_BYTES", 50 * 1024 * 1024)
                    ),
                )
            except (TypeError, ValueError):
                raise FadadaConfigurationError("Invalid Fadada application configuration") from None
        self._client = client
        self._open_corp_id = _text(getattr(settings, "FADADA_OPEN_CORP_ID", ""))
        self._owner_open_id = (
            _text(getattr(settings, "FADADA_OWNER_OPEN_ID", "")) or self._open_corp_id
        )
        configured_payload = getattr(settings, "FADADA_ONBOARDING_TEMPLATE_PAYLOAD", {})
        self._template_payload = (
            deepcopy(configured_payload) if isinstance(configured_payload, dict) else {}
        )
        configured_payloads = getattr(settings, "FADADA_ONBOARDING_TEMPLATE_PAYLOADS", {})
        self._template_payloads = (
            {
                key.strip(): deepcopy(value)
                for key, value in configured_payloads.items()
                if isinstance(key, str) and key.strip() and isinstance(value, dict)
            }
            if isinstance(configured_payloads, dict)
            else {}
        )
        self._template_id = _text(getattr(settings, "FADADA_SIGN_TEMPLATE_ID", ""))
        self._contract_number_path = _text(
            getattr(settings, "FADADA_RESULT_CONTRACT_NUMBER_PATH", "")
        )
        self.supports_contract_number = bool(self._contract_number_path)
        self._signing_company_path = _text(
            getattr(settings, "FADADA_RESULT_SIGNING_COMPANY_PATH", "")
        )

    def prepare(self, onboarding_id: int) -> DirectContractPreparation | None:
        row = (
            PendingOnboarding.objects.select_related(
                "person",
                "person__company",
                "person__organization",
                "person__position",
                "person__manager",
                "person__work_location_ref",
            )
            .filter(pk=onboarding_id)
            .first()
        )
        if row is None or row.person_id is None or row.person is None:
            return None

        contract_type, selected_template, block_reason = self._select_template(row.person)
        open_corp_id, owner_open_id = "", ""
        if not block_reason:
            open_corp_id, owner_open_id, entity_block_reason = self._resolve_signing_entity(
                row.person
            )
            if entity_block_reason:
                block_reason = entity_block_reason
        details = row.details if isinstance(row.details, dict) else {}
        account = (
            details.get("feishu_account") if isinstance(details.get("feishu_account"), dict) else {}
        )
        local_account = (
            details.get("local_account") if isinstance(details.get("local_account"), dict) else {}
        )
        registration = (
            details.get("formal_registration")
            if isinstance(details.get("formal_registration"), dict)
            else {}
        )
        existing_task = self._has_existing_task(row)
        registered = bool(
            details.get("local_registered_at") or registration.get("state") == "registered"
        )
        if block_reason:
            return DirectContractPreparation(
                person_id=row.person_id,
                account_activated=(
                    account.get("activation_status") == "activated"
                    or local_account.get("status") == "activated"
                ),
                materials_ready=registered,
                configuration_verified=False,
                existing_task=existing_task,
                template_payload={},
                missing_fields=(),
                block_reason=block_reason,
                contract_type=contract_type,
            )

        context = self._context(
            row,
            open_corp_id=open_corp_id,
            owner_open_id=owner_open_id,
        )
        missing_fields = self._missing_template_fields(context, template_payload=selected_template)
        payload = self._build_payload(
            context,
            template_payload=selected_template,
            allow_legacy_template_id=not self._template_payloads,
            open_corp_id=open_corp_id,
        )
        return DirectContractPreparation(
            person_id=row.person_id,
            account_activated=(
                account.get("activation_status") == "activated"
                or local_account.get("status") == "activated"
            ),
            # Formal registration can only create Person after the saved material check;
            # template required business fields must also resolve to non-empty values.
            materials_ready=registered and not missing_fields,
            configuration_verified=bool(
                open_corp_id
                and owner_open_id
                and self._payload_is_ready(payload, missing_fields=missing_fields)
            ),
            existing_task=existing_task,
            template_payload=payload,
            missing_fields=missing_fields,
            block_reason="",
            contract_type=contract_type,
        )

    def _resolve_signing_entity(
        self,
        person,
        *,
        require_silent_sign: bool = True,
        require_enabled: bool = True,
    ) -> tuple[str, str, str]:
        company_id = getattr(person, "company_id", None)
        if not company_id:
            return "", "", "signing_entity_company_missing"
        entity_cfg = ContractSigningEntityConfig.objects.filter(company_id=company_id).first()
        if entity_cfg is not None:
            if require_enabled and not entity_cfg.is_enabled:
                return "", "", "signing_entity_disabled"
            if require_silent_sign and not entity_cfg.silent_sign_enabled:
                return "", "", "signing_entity_silent_sign_disabled"
            corp_open_id = _text(entity_cfg.fadada_corp_open_id)
            if not corp_open_id:
                return "", "", "signing_entity_unconfigured"
            return corp_open_id, corp_open_id, ""
        allowed_company_id = _text(getattr(settings, "FADADA_ONBOARDING_COMPANY_ID", ""))
        if allowed_company_id and str(company_id) == allowed_company_id and self._open_corp_id:
            return self._open_corp_id, self._owner_open_id, ""
        return "", "", "signing_entity_unconfigured"

    def _select_template(self, person) -> tuple[str, dict[str, Any], str]:
        raw_employment_type = getattr(person, "employment_type", "")
        blocker = contract_template_blocker(raw_employment_type)
        if blocker:
            return "", {}, blocker
        contract_type = resolve_contract_type(raw_employment_type)
        if self._template_payloads:
            selected = self._template_payloads.get(contract_type)
            if not isinstance(selected, dict):
                return contract_type, {}, "contract_template_unconfigured"
            return contract_type, deepcopy(selected), ""
        if not self._template_payload or contract_type != "劳动合同":
            return contract_type, {}, "contract_template_unconfigured"
        return contract_type, deepcopy(self._template_payload), ""

    def launch(self, payload: dict) -> str:
        result = self._client.create_from_template(self._client.get_access_token(), payload)
        task_id = result.get("signTaskId")
        if isinstance(task_id, int):
            task_id = str(task_id)
        if not isinstance(task_id, str) or not task_id.strip():
            raise FadadaError("Fadada task creation returned no task ID")
        return task_id.strip()

    def read_result(self, task_id: str) -> DirectContractResult:
        if not isinstance(task_id, str) or not task_id.strip():
            raise FadadaError("Fadada task ID is required")
        task_id = task_id.strip()
        data = self._client.get_task_detail(
            self._client.get_access_token(), {"signTaskId": task_id}
        )
        response_task_id = data.get("signTaskId")
        if isinstance(response_task_id, int):
            response_task_id = str(response_task_id)
        if response_task_id != task_id:
            raise FadadaError("Fadada task detail does not match the requested task")
        status = _text(data.get("signTaskStatus"))
        reference = _text(data.get("transReferenceId"))
        if not status or not reference:
            raise FadadaError("Fadada task detail is missing status or business reference")
        completed = status == "task_finished"
        terminal_failure = status in _TERMINAL_FAILURE_STATUSES
        finished_at = _parse_provider_time(data.get("finishTime")) if completed else None
        if completed and finished_at is None:
            raise FadadaError("Fadada completed task is missing finish time")
        contract_number = None
        if self._contract_number_path:
            candidate = _path_value(data, self._contract_number_path)
            if isinstance(candidate, (str, int)) and _text(candidate):
                contract_number = _text(candidate)
        return DirectContractResult(
            task_id=task_id,
            person_id=self._person_id_for_task(task_id, reference),
            reference=reference,
            raw_status=status,
            completed_at=finished_at,
            contract_number=contract_number,
            task_completed=True if completed else False if terminal_failure else None,
            signing_company=_text(_path_value(data, self._signing_company_path)) or None
            if self._signing_company_path
            else None,
        )

    def _owner_open_id_for_task(self, task_id: str) -> str:
        contract = (
            EmploymentContract.objects.filter(
                Q(details__source__in=_RECOGNIZED_FADADA_SOURCES)
                | Q(render_mode__in=_WORD_PDF_RENDER_MODES),
                status="ACTIVE",
                details__task_id=task_id,
            )
            .order_by("-pk")
            .first()
        )
        if contract is not None:
            details = contract.details if isinstance(contract.details, dict) else {}
            stored_corp_id = _text(
                details.get("signing_corp_open_id") or details.get("owner_open_id")
            )
            if stored_corp_id:
                return stored_corp_id
            cfg_id = details.get("signing_entity_config_id")
            if type(cfg_id) is int:
                cfg_corp_id = _text(
                    ContractSigningEntityConfig.objects.filter(pk=cfg_id)
                    .values_list("fadada_corp_open_id", flat=True)
                    .first()
                )
                if cfg_corp_id:
                    return cfg_corp_id
            company_id = details.get("company_id")
            if type(company_id) is int:
                company_corp_id = _text(
                    ContractSigningEntityConfig.objects.filter(company_id=company_id)
                    .values_list("fadada_corp_open_id", flat=True)
                    .first()
                )
                if company_corp_id:
                    return company_corp_id
            person_id = details.get("person_id")
            if type(person_id) is int:
                person = Person.objects.select_related("company").filter(pk=person_id).first()
                if person is not None:
                    _, owner_open_id, _ = self._resolve_signing_entity(
                        person, require_silent_sign=False, require_enabled=False
                    )
                    if owner_open_id:
                        return owner_open_id
            raise FadadaConfigurationError(
                "Fadada signing entity is not configured for this onboarding contract"
            )
        if type(self) is not FadadaOnboardingProvider and self._owner_open_id:
            return self._owner_open_id
        raise FadadaConfigurationError("Fadada owner open ID is not configured for this task")

    def read_signed_pdf(self, task_id: str) -> bytes | None:
        owner_open_id = self._owner_open_id_for_task(task_id)
        result = self._client.get_download_url(
            self._client.get_access_token(),
            {
                "ownerId": {"idType": "corp", "openId": owner_open_id},
                "signTaskId": task_id,
                "compression": False,
                "downloadMode": "download",
            },
        )
        download_url = result.get("downloadUrl")
        if not isinstance(download_url, str) or not download_url.strip():
            raise FadadaError("Fadada response is missing the document download URL")
        return self._client.download_file(download_url)

    def get_signing_url(self, task_id: str, actor_id: str, *, client_user_id: str = "") -> str:
        """Return a human signing URL for the UAT pilot when notification is unavailable."""

        payload = {"signTaskId": task_id, "actorId": actor_id}
        if client_user_id:
            payload["clientUserId"] = client_user_id
        result = self._client.get_signing_url(self._client.get_access_token(), payload)
        url = result.get("actorSignTaskUrl") or result.get("actorSignTaskEmbedUrl")
        if not isinstance(url, str) or not url.strip():
            raise FadadaError("Fadada response is missing the signing URL")
        return url

    def _context(
        self,
        row: PendingOnboarding,
        *,
        open_corp_id: str = "",
        owner_open_id: str = "",
    ) -> dict[str, Any]:
        person = row.person
        material = (
            OnboardingMaterialIntake.objects.filter(
                receipt__onboarding=row, submitted_at__isnull=False
            )
            .order_by("-pk")
            .first()
        )
        material_values: dict[str, Any] = {}
        if material is not None:
            for source in (
                material.materials,
                material.contact_overrides,
                material.education_overrides,
                material.personal_overrides,
                material.bank_overrides,
            ):
                if isinstance(source, dict):
                    material_values.update(source)
        candidate = None
        candidate_id = (
            row.details.get("local_training_candidate_id")
            if isinstance(row.details, dict)
            else None
        )
        if candidate_id is not None:
            candidate = Candidate.objects.filter(pk=candidate_id).first()
        details = row.details if isinstance(row.details, dict) else {}
        employee_no = _text(getattr(person, "employee_no", "")) or _text(details.get("employee_no"))
        context_person = {
            "id": person.pk,
            "name": _text(person.name),
            "employee_no": employee_no,
            "hire_date": _text(person.hire_date),
            "employment_type": _text(person.employment_type),
            "job_level": _text(person.job_level),
            "company_name": _object_name(person.company),
            "department_name": _object_name(person.organization),
            "position_name": _object_name(person.position),
            "manager_name": _object_name(person.manager),
            "work_location": _object_name(person.work_location_ref) or _text(person.work_location),
            **material_values,
        }
        return {
            "config": {"openCorpId": open_corp_id, "ownerOpenId": owner_open_id},
            "onboarding": {"id": row.pk, **details},
            "person": context_person,
            "materials": material_values,
            "candidate": candidate.details
            if candidate and isinstance(candidate.details, dict)
            else {},
        }

    def _build_payload(
        self,
        context: dict[str, Any],
        *,
        template_payload: dict[str, Any] | None = None,
        allow_legacy_template_id: bool = True,
        open_corp_id: str | None = None,
    ) -> dict:
        payload = deepcopy(
            template_payload if template_payload is not None else self._template_payload
        )
        if allow_legacy_template_id and self._template_id and not payload.get("signTemplateId"):
            payload["signTemplateId"] = self._template_id
        corp_open_id = (
            _text(open_corp_id)
            if open_corp_id is not None
            else _text(_path_value(context, "config.openCorpId"))
        )
        payload.setdefault("initiator", {"idType": "corp", "openId": corp_open_id})
        if isinstance(payload.get("initiator"), dict):
            payload["initiator"] = {
                **payload["initiator"],
                "idType": "corp",
                "openId": corp_open_id,
            }
        person = context.get("person", {})
        subject = _text(payload.get("signTaskSubject"))
        if not subject:
            employee_label = _text(person.get("employee_no")) or context["onboarding"]["id"]
            subject = f"MMOS入职合同-{_text(person.get('name'))}-{employee_label}"
        payload["signTaskSubject"] = subject[:200]
        payload.setdefault("autoStart", True)
        payload.setdefault("autoFinish", True)
        payload.setdefault("autoFillFinalize", True)
        return _drop_empty(_resolve(payload, context))

    def _missing_template_fields(
        self,
        context: dict[str, Any],
        *,
        template_payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, str], ...]:
        """Collect required template fillFields/actor fields that resolve to empty values."""
        missing: list[dict[str, str]] = []
        source_payload = (
            template_payload if template_payload is not None else self._template_payload
        )
        actors = source_payload.get("actors")
        if not isinstance(actors, list):
            return ()
        for actor_index, entry in enumerate(actors):
            if not isinstance(entry, dict):
                continue
            actor = entry.get("actor")
            actor_label = (
                _text(actor.get("actorId")) if isinstance(actor, dict) else f"actor[{actor_index}]"
            )
            fill_fields = entry.get("fillFields")
            if isinstance(fill_fields, list):
                for item in fill_fields:
                    if not isinstance(item, dict):
                        continue
                    field_key = _text(
                        item.get("fieldId")
                        or item.get("fieldName")
                        or item.get("controlId")
                        or "fillField"
                    )
                    value_key = (
                        "fieldValue"
                        if "fieldValue" in item
                        else ("controlValue" if "controlValue" in item else "value")
                    )
                    raw_val = item.get(value_key)
                    if raw_val is None:
                        missing.append({"field": field_key, "source": f"{actor_label}.fillFields"})
                        continue
                    resolved_val = _resolve(raw_val, context)
                    if not _text(resolved_val):
                        sources = (
                            [m.group(1) or m.group(2) for m in _PLACEHOLDER.finditer(raw_val)]
                            if isinstance(raw_val, str)
                            else []
                        )
                        missing.append(
                            {
                                "field": field_key,
                                "source": ",".join(sources) or f"{actor_label}.fillFields",
                            }
                        )
            elif isinstance(fill_fields, dict):
                for field_key, raw_val in fill_fields.items():
                    resolved_val = _resolve(raw_val, context)
                    if not _text(resolved_val):
                        sources = (
                            [m.group(1) or m.group(2) for m in _PLACEHOLDER.finditer(raw_val)]
                            if isinstance(raw_val, str)
                            else []
                        )
                        missing.append(
                            {
                                "field": str(field_key),
                                "source": ",".join(sources) or f"{actor_label}.fillFields",
                            }
                        )
        return tuple(missing)

    @staticmethod
    def _payload_is_ready(
        payload: dict, *, missing_fields: tuple[dict[str, str], ...] = ()
    ) -> bool:
        if not isinstance(payload, dict) or missing_fields:
            return False
        initiator = payload.get("initiator")
        actors = payload.get("actors")
        if (
            not isinstance(payload.get("signTemplateId"), str)
            or not payload["signTemplateId"].strip()
            or not isinstance(payload.get("signTaskSubject"), str)
            or not payload["signTaskSubject"].strip()
            or not isinstance(initiator, dict)
            or initiator.get("idType") != "corp"
            or not _text(initiator.get("openId"))
            or not isinstance(actors, list)
            or not actors
        ):
            return False
        for entry in actors:
            if not isinstance(entry, dict) or not isinstance(entry.get("actor"), dict):
                return False
            actor = entry["actor"]
            if not _text(actor.get("actorId")) or not _text(actor.get("actorName")):
                return False
            if not any(_text(actor.get(key)) for key in _IDENTITY_KEYS):
                return False
            for field_name in ("fillFields", "signFields"):
                fields = entry.get(field_name, [])
                if fields in (None, ""):
                    continue
                if not isinstance(fields, (list, dict)):
                    return False
            fill_fields = entry.get("fillFields")
            if isinstance(fill_fields, list):
                for item in fill_fields:
                    if not isinstance(item, dict):
                        return False
                    if "fieldValue" in item:
                        val = item.get("fieldValue")
                    elif "controlValue" in item:
                        val = item.get("controlValue")
                    else:
                        val = item.get("value")
                    if not _text(val):
                        return False
            elif isinstance(fill_fields, dict) and any(
                not _text(val) for val in fill_fields.values()
            ):
                return False
        return True

    @staticmethod
    def _has_existing_task(row: PendingOnboarding) -> bool:
        contract_id = (
            row.details.get("direct_contract_id") if isinstance(row.details, dict) else None
        )
        if type(contract_id) is int:
            contract = EmploymentContract.objects.filter(pk=contract_id, status="ACTIVE").first()
            if (
                contract
                and (
                    contract.details.get("source") in _RECOGNIZED_FADADA_SOURCES
                    or contract.render_mode in _WORD_PDF_RENDER_MODES
                )
                and contract.details.get("task_id")
            ):
                return True
        return (
            EmploymentContract.objects.annotate(
                case_ref=KeyTextTransform("onboarding_id", "details"),
            )
            .filter(
                Q(details__source="fadada_word_pdf") | Q(render_mode__in=_WORD_PDF_RENDER_MODES),
                status="ACTIVE",
                case_ref=str(row.pk),
            )
            .filter(
                ~Q(details__state__in=_WORD_PDF_TERMINAL_UNSIGNED_STATES)
                | Q(details__signed_at__gt="")
            )
            .exists()
        )

    @staticmethod
    def _person_id_for_task(task_id: str, reference: str) -> int:
        base = EmploymentContract.objects.filter(
            Q(details__source__in=_RECOGNIZED_FADADA_SOURCES)
            | Q(render_mode__in=_WORD_PDF_RENDER_MODES),
            status="ACTIVE",
        )
        contracts = list(base.filter(details__task_id=task_id)[:2])
        if not contracts and reference:
            contracts = list(
                base.filter(
                    Q(details__reference=reference) | Q(details__launch_reference=reference)
                )[:2]
            )
        if len(contracts) != 1:
            return 0
        person_id = contracts[0].details.get("person_id")
        return person_id if type(person_id) is int else 0
