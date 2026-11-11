from dataclasses import dataclass


@dataclass(frozen=True)
class ActionDecision:
    """Read-only qualification; pending checks still belong to the write path."""

    allowed: bool
    reason_codes: tuple[str, ...] = ()
    pending_checks: tuple[str, ...] = ()
