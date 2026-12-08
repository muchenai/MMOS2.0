"""Trusted inputs for the direct contract workflow."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class DirectContractPreparation:
    person_id: int
    account_activated: bool
    materials_ready: bool
    configuration_verified: bool
    existing_task: bool
    template_payload: dict
    missing_fields: tuple[dict[str, str], ...] = ()
    block_reason: str = ""
    contract_type: str = ""


@dataclass(frozen=True)
class DirectContractResult:
    task_id: str
    person_id: int
    reference: str
    raw_status: str
    completed_at: datetime | None = None
    contract_number: str | None = None
    # A provider may explicitly normalize its verified task-level completion flag.
    task_completed: bool | None = None
    signing_company: str | None = None


@dataclass(frozen=True)
class DirectContractNonCreationEvidence:
    """Evidence from a terminal vendor rejection tied to this exact request.

    Empty lookups, timeouts or a temporary not-found response cannot create this evidence.
    """

    reference: str
    person_id: int
    evidence_id: str
    confirmed_at: datetime


class DirectContractProvider(Protocol):
    def prepare(self, onboarding_id: int) -> DirectContractPreparation | None: ...

    def launch(self, payload: dict) -> str: ...

    def read_result(self, task_id: str) -> DirectContractResult: ...

    def read_signed_pdf(self, task_id: str) -> bytes | None: ...


class DirectContractNonCreationVerifier(Protocol):
    def confirm_non_creation(self, reference: str) -> DirectContractNonCreationEvidence | None: ...
