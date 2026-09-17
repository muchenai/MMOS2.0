"""仅增加模型状态；业务表已由 annotation 历史迁移建立。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0006_integrationinboxevent_event_id_and_more"),
        ("hr", "0001_initial"),
    ]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name="RecruitmentDemand",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "recruitment_demand"},
                ),
                migrations.CreateModel(
                    name="RecruitmentProfile",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "recruitment_profile"},
                ),
                migrations.CreateModel(
                    name="Candidate",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "candidate"},
                ),
                migrations.CreateModel(
                    name="PendingOnboarding",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "pending_onboarding"},
                ),
                migrations.CreateModel(
                    name="CandidateApplication",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "candidate_application"},
                ),
                migrations.CreateModel(
                    name="InterviewRecord",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "interview_record"},
                ),
                migrations.CreateModel(
                    name="CandidateSkillTag",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "candidate_skill_tag"},
                ),
                migrations.CreateModel(
                    name="RecruitmentDemandProfile",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "recruitment_demand_profile"},
                ),
                migrations.CreateModel(
                    name="PersonLifecycleHistory",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "person_lifecycle_history"},
                ),
                migrations.CreateModel(
                    name="EmploymentContract",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "employment_contract"},
                ),
                migrations.CreateModel(
                    name="PersonnelChange",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "personnel_change"},
                ),
                migrations.CreateModel(
                    name="ProbationConversion",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "probation_conversion"},
                ),
                migrations.CreateModel(
                    name="SalaryAdjustment",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "salary_adjustment"},
                ),
                migrations.CreateModel(
                    name="ContractRenewal",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "contract_renewal"},
                ),
                migrations.CreateModel(
                    name="PromotionTransfer",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "promotion_transfer"},
                ),
                migrations.CreateModel(
                    name="IdentityChange",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "identity_change"},
                ),
                migrations.CreateModel(
                    name="Resignation",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "resignation"},
                ),
                migrations.CreateModel(
                    name="AvailableTalent",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "available_talent"},
                ),
                migrations.CreateModel(
                    name="LeaveRecord",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "leave_record"},
                ),
                migrations.CreateModel(
                    name="TimeOffRecord",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "time_off_record"},
                ),
                migrations.CreateModel(
                    name="SocialInsuranceRecord",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "social_insurance_record"},
                ),
                migrations.CreateModel(
                    name="InternInsurance",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "intern_insurance"},
                ),
            ],
        ),
    ]
