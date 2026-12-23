from functools import partial

from ninja.errors import HttpError

from . import (
    intern_rests,
    personnel_backfills,
    personnel_loans,
    personnel_releases,
    personnel_transfers,
)

COMMANDS = {
    "publish": personnel_releases.publish_personnel_releases,
    "release_date": personnel_releases.change_personnel_releases,
    "withdraw": personnel_releases.withdraw_personnel_releases,
    "transfer": personnel_transfers.request_personnel_transfers,
    "loan": personnel_loans.request_personnel_loans,
    "decide_transfer": personnel_transfers.decide_personnel_transfers,
    "decide_loan": personnel_loans.decide_personnel_loans,
    "edit_transfer": personnel_transfers.change_personnel_transfers,
    "cancel_transfer": personnel_transfers.cancel_personnel_transfers,
    "cancel_loan": personnel_loans.cancel_personnel_loans,
    "return": personnel_loans.return_personnel_loans,
    "rest": intern_rests.plan_intern_rests,
    "edit_rest": intern_rests.edit_intern_rests,
    "recall_rest": intern_rests.recall_intern_rests,
    "convert_rest_direct": intern_rests.convert_intern_rests_to_direct,
    "borrow_rest": personnel_loans.request_intern_rest_loans,
    "claim": intern_rests.claim_intern_rests,
    "cancel_rest": intern_rests.cancel_intern_rests,
    "cancel_claim": intern_rests.cancel_intern_rest_claims,
}
for suffix, kind in (("transfer", "TRANSFER"), ("loan", "SECONDMENT")):
    COMMANDS["backfill_" + suffix] = partial(
        personnel_backfills.request_personnel_backfills, kind=kind
    )
    COMMANDS["decide_backfill_" + suffix] = partial(
        personnel_backfills.decide_personnel_backfills, kind=kind
    )


def scheduling_command(actor, action, request_key, rows):
    service = COMMANDS.get(action)
    if service is None:
        raise HttpError(422, "未知办理方式")
    if action in {"transfer", "loan", "backfill_transfer", "backfill_loan"} and any(
        not row.get("original_project_id") for row in rows
    ):
        raise HttpError(422, "请指定原项目")
    if action not in {
        "publish",
        "transfer",
        "loan",
        "rest",
        "backfill_transfer",
        "backfill_loan",
    } and any(not row.get("arrangement_id") or row.get("version") is None for row in rows):
        raise HttpError(422, "缺少安排编号或业务版本")
    try:
        return service(actor, request_key=request_key, rows=rows)
    except ValueError as error:
        raise HttpError(422, "请求键或人员列表无效") from error
