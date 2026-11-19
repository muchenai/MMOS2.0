import json

from django.core.management.base import BaseCommand
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.utils import timezone

from modules.annotation.models import (
    ProjectMember,
    TrialRecommendationRequest,
    TrialResourceCandidate,
    TrialSecondmentRequest,
)


class Command(BaseCommand):
    help = "逐行输出项目成员、试标推荐和借调的只读来源预检（JSON Lines）。"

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
            self.emit({"record_count": count, "finished_at": timezone.now()})

    def emit(self, row):
        self.stdout.write(json.dumps(row, ensure_ascii=False, cls=DjangoJSONEncoder))
