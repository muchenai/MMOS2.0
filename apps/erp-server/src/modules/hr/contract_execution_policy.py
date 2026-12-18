"""Compute contract execution from verified facts and the Beijing business date."""

from datetime import date, timedelta


def _read_date(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def contract_execution(signing_status, terms, *, today):
    terms = terms if isinstance(terms, dict) else {}
    term_type = terms.get("term_type")
    starts_on = _read_date(terms.get("starts_on"))
    contractual_ends_on = _read_date(terms.get("ends_on"))
    termination = _read_date(terms.get("termination_effective_on"))
    replacement = _read_date(terms.get("replacement_effective_on"))
    ends_on = contractual_ends_on
    if (
        starts_on
        and replacement
        and contractual_ends_on
        and starts_on < replacement <= contractual_ends_on
    ):
        ends_on = replacement - timedelta(days=1)
    projection = {
        "term_type": term_type if term_type in ("fixed", "open_ended") else None,
        "starts_on": starts_on,
        "ends_on": ends_on,
        "termination_effective_on": termination,
        "replacement_effective_on": replacement,
        "revision": terms.get("revision", 0),
    }
    state, issue = "needs_review", None
    if signing_status == "unsigned":
        state = "awaiting_signature"
    elif signing_status != "signed":
        issue = "signature_unknown"
    elif projection["term_type"] is None:
        issue = "term_type_missing"
    elif starts_on is None:
        issue = "start_date_missing"
    elif term_type == "fixed" and ends_on is None:
        issue = "end_date_missing"
    elif (
        (contractual_ends_on and contractual_ends_on < starts_on)
        or (term_type == "open_ended" and terms.get("ends_on"))
        or terms.get("replacement_effective_on")
        and (replacement is None or replacement <= starts_on)
        or terms.get("termination_effective_on")
        and (
            termination is None
            or termination < starts_on
            or (contractual_ends_on is not None and termination > contractual_ends_on)
        )
    ):
        issue = "term_conflict"
    elif today < starts_on:
        state = "not_effective"
    elif (
        termination is not None
        and today >= termination
        and (contractual_ends_on is None or termination <= contractual_ends_on)
    ):
        state = "terminated"
    elif (
        replacement is not None
        and today >= replacement
        and (contractual_ends_on is None or replacement <= contractual_ends_on)
    ):
        state = "superseded"
    elif contractual_ends_on is not None and today > contractual_ends_on:
        state = "expired"
    else:
        state = "in_effect"
    return {**projection, "state": state, "issue": issue}
