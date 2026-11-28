import json

from django.core.management.base import BaseCommand
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from modules.annotation.models import (
    PersonnelArrangement,
    ProjectMember,
    TrialRecommendationRequest,
    TrialResourceCandidate,
    TrialSecondmentRequest,
)
from modules.annotation.use_cases.personnel_scheduling_state import (
    LIVE_SECONDMENT,
    UNRETURNED_SECONDMENT_STATUSES,
)

FOLLOWING_PLAN_FIELDS = (
    "person_id",
    "kind",
    "status",
    "project_id",
    "manager_id",
    "starts_on",
    "ends_on",
    "version",
)


def booked_before_return():
    """归还前禁止预订上线前已存在的后续安排：未归还借调之后的待确认/已确认借调或长期使用。"""
    held = PersonnelArrangement.objects.filter(
        LIVE_SECONDMENT,
        kind="SECONDMENT",
        status__in=UNRETURNED_SECONDMENT_STATUSES,
    )
    following = (
        PersonnelArrangement.objects.filter(
            LIVE_SECONDMENT,
            kind__in=["SECONDMENT", "TRANSFER"],
            status__in=["PENDING", "CONFIRMED"],
        )
        .filter(
            Exists(
                held.filter(
                    person_id=OuterRef("person_id"), starts_on__lte=OuterRef("starts_on")
                ).exclude(pk=OuterRef("pk"))
            )
        )
        .order_by("person_id", "starts_on", "pk")
    )
    for row in following.values("id", *FOLLOWING_PLAN_FIELDS).iterator(chunk_size=1000):
        blocking = held.filter(person_id=row["person_id"], starts_on__lte=row["starts_on"]).exclude(
            pk=row["id"]
        )
        yield {
            **row,
            "blocking_loan_ids": list(blocking.order_by("pk").values_list("pk", flat=True)),
        }


class Command(BaseCommand):
    help = (
        "逐行输出项目成员、试标推荐和借调的只读来源预检，以及归还前已被再次预订的人员调配"
        "（JSON Lines）。"
    )

    def handle(self, *args, **options):
        sources = (
            (
                ProjectMember,
                "MEMBERSHIP_FACT",
                (
                    "person_id",
                    "project_id",
                    "external_subject_id",
                    "member_type",
                    "status",
                    "joined_at",
                    "exited_at",
                    "updated_at",
                ),
            ),
            (
                TrialRecommendationRequest,
                "TRIAL_RECOMMENDATION_ONLY",
                (
                    "trial_id",
                    "pool",
                    "status",
                    "version",
                    "updated_at",
                ),
            ),
            (
                TrialResourceCandidate,
                "TRIAL_CANDIDATE_ONLY",
                (
                    "recommendation_request_id",
                    "person_id",
                    "source_project_id",
                    "source_pool",
                    "status",
                    "created_at",
                ),
            ),
            (
                TrialSecondmentRequest,
                "RETAIN_TRIAL_RESULT",
                (
                    "trial_id",
                    "person_id",
                    "source_project_id",
                    "candidate_id",
                    "recruitment_person_id",
                    "project_member_id",
                    "status",
                    "resolved_at",
                    "version",
                    "updated_at",
                ),
            ),
        )
        count = 0
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            for model, classification, fields in sources:
                rows = model.objects.order_by("pk").values("id", *fields)
                for row in rows.iterator(chunk_size=1000):
                    self.emit(
                        {"source": model._meta.label, "classification": classification, **row}
                    )
                    count += 1
            # 短期使用改为须主动归还后，这些后续安排会停在待归还，需上线前人工处理。
            for row in booked_before_return():
                self.emit(
                    {
                        "source": PersonnelArrangement._meta.label,
                        "classification": "BOOKED_BEFORE_RETURN",
                        **row,
                    }
                )
                count += 1
            self.emit({"record_count": count, "finished_at": timezone.now()})

    def emit(self, row):
        self.stdout.write(json.dumps(row, ensure_ascii=False, cls=DjangoJSONEncoder))
