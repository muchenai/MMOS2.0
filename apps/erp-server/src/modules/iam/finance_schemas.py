"""Shared finance disclosure metadata (business values stay in domain DTOs)."""

from typing import Literal

from ninja import Schema


class FinanceFieldAccess(Schema):
    read: Literal["hidden", "masked", "full"]
    editable: bool
    exportable: bool


FinanceFieldAccessMap = dict[str, FinanceFieldAccess]
