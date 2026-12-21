"""Read existing contract evidence without changing contracts or employee identity."""

from datetime import date

from django.db.models import Q
from django.utils.dateparse import parse_datetime

from ..contract_execution_policy import contract_execution
from ..models import EmploymentContract, PendingOnboarding
from .contract_exit import _signed, is_main_contract
from .renewal_policy import positive_id, record_person_id

TERM_FIELDS = (
    "term_type",
    "starts_on",
    "ends_on",
    "termination_effective_on",
    "replacement_effective_on",
)


def _terms(details):
    nested = details.get("terms")
    nested = nested if isinstance(nested, dict) else {}
    terms = {key: nested.get(key, details.get(key)) for key in TERM_FIELDS}
    # The manual renewal result stores the predecessor link's effective date on
    # the new contract too. Only the old contract's execution boundary belongs
    # in terms. Later replacement boundaries are written into nested terms.
    if details.get("replaces_contract_id") and "replacement_effective_on" not in nested:
        terms["replacement_effective_on"] = None
    terms["revision"] = nested.get("revision", 0)
    conflicts = any(
        key in nested and details.get(key) not in (None, "", nested[key])
        for key in TERM_FIELDS
        if key != "replacement_effective_on" or not details.get("replaces_contract_id")
    )
    replacement = terms.get("replacement_effective_on")
    if replacement:
        try:
            date.fromisoformat(replacement)
        except (TypeError, ValueError):
            return terms, ["term_conflict"]
    return terms, ["contract_terms_conflict"] if conflicts else []


def _signature(contract, onboardings):
    facts = contract.details
    if facts.get("source") == "fadada_direct":
        from .local_onboarding_account import _direct_contract_view

        row = onboardings.get(positive_id(facts.get("onboarding_id")))
        if row is None:
            return False
        view = _direct_contract_view(row, {contract.pk: contract})
        return bool(view and view["contract_status"] == "signed")
    signed_at = facts.get("signed_at")
    if signed_at:
        try:
            if not isinstance(signed_at, str) or parse_datetime(signed_at) is None:
                return False
        except ValueError:
            return False
    return _signed(contract)


def _fact(contract, person_id, onboardings, today):
    from .historical_contracts import _ledger_facts

    details = _ledger_facts(contract)
    terms, issues = _terms(details)
    if record_person_id(details) != person_id:
        issues.append("contract_person_conflict")
    signed = _signature(contract, onboardings)
    execution = contract_execution("signed" if signed else "unknown", terms, today=today)
    if execution["issue"]:
        issues.append(execution["issue"])
    return {
        "contract": contract,
        "terms": terms,
        "execution": execution,
        "signed": signed,
        "issues": issues,
    }


def primary_contract_source(person_id, today, *, lock=True):
    contracts = EmploymentContract.objects.all()
    if lock:
        contracts = contracts.select_for_update()
    contracts = list(
        contracts.filter(status="ACTIVE")
        .filter(
            Q(details__person_id=person_id)
            | Q(details__person_id=str(person_id))
            | Q(details__personId=person_id)
            | Q(details__personId=str(person_id))
        )
        .order_by("pk")
    )
    onboarding_ids = {
        positive_id(contract.details.get("onboarding_id"))
        for contract in contracts
        if isinstance(contract.details, dict)
    } - {None}
    onboardings = PendingOnboarding.objects.in_bulk(onboarding_ids)
    from .historical_contracts import _ledger_facts

    facts = []
    uncertain = False
    for contract in contracts:
        if not isinstance(contract.details, dict):
            continue
        if contract.details.get("ledger_deleted") is True:
            continue
        if contract.details.get("source") == "local_onboarding_simulation":
            continue
        projected = _ledger_facts(contract)
        main = is_main_contract(projected)
        if main is False:
            continue
        fact = _fact(contract, person_id, onboardings, today)
        if main is None:
            uncertain |= fact["signed"]
            continue
        if fact["signed"]:
            facts.append(fact)

    replaced_ids = {
        positive_id(fact["contract"].details.get("replaces_contract_id"))
        for fact in facts
        if not fact["issues"] and fact["execution"]["state"] in {"in_effect", "not_effective"}
    }
    current = [
        fact
        for fact in facts
        if fact["contract"].pk not in replaced_ids
        and fact["execution"]["state"] not in {"terminated", "superseded", "not_effective"}
        and not (fact["terms"].get("replacement_effective_on") and not fact["issues"])
    ]
    live = [fact for fact in current if fact["execution"]["state"] != "expired"]
    candidates = live or current
    if not live and len(candidates) > 1:
        # Historical non-overlapping periods can identify the most recent
        # expired primary contract. Overlapping periods remain unresolved.
        latest = max(candidates, key=lambda fact: fact["execution"]["ends_on"] or date.min)
        starts_on = latest["execution"]["starts_on"]
        if starts_on and all(
            fact is latest or fact["execution"]["ends_on"] < starts_on for fact in candidates
        ):
            candidates = [latest]
    ids = [fact["contract"].pk for fact in candidates]
    if uncertain or len(candidates) > 1:
        return {"contract": None, "issues": ["main_contract_ambiguous"], "contract_ids": ids}
    if not candidates:
        if facts and not uncertain:
            return {"contract": None, "issues": [], "contract_ids": [], "skip": "not_current"}
        return {"contract": None, "issues": ["main_contract_missing"], "contract_ids": []}
    chosen = candidates[0]
    if "contract_person_conflict" in chosen["issues"]:
        return {"contract": None, "issues": ["contract_person_conflict"], "contract_ids": []}
    return {**chosen, "contract_ids": ids}
