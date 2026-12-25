"""Confirmed candidate source keys, display groups and protected field sets."""

GROUPS = (
    ("basic", "基础信息"),
    ("application", "应聘与项目"),
    ("education", "教育履历"),
    ("ability", "能力资料"),
    ("recruitment", "招聘跟进"),
    ("training", "培训记录"),
    ("onboarding", "入职摘要"),
)

# Key, source label, detail group. Source-only facts never drive local workflow.
SOURCE_FIELDS = (
    ("name", "姓名", "basic"),
    ("recruitment_number", "招聘编号", "basic"),
    ("email", "邮箱", "basic"),
    ("phone", "联系方式", "basic"),
    ("remark", "备注", "basic"),
    ("personal_feishu_account", "个人飞书账号", "basic"),
    ("source_phone_check", "手机号判断", "basic"),
    ("role", "应聘岗位", "application"),
    ("work_location", "工作地点", "application"),
    ("project", "需求项目", "application"),
    ("training_plan", "培养计划", "application"),
    ("personnel_type", "人员类型", "application"),
    ("project_owner", "项目负责人", "application"),
    ("group_link", "群链接补充", "application"),
    ("department", "部门", "application"),
    ("arrival_date", "人员到岗日期", "application"),
    ("actual_arrival", "实际到岗情况", "application"),
    ("project_rank", "项目段位", "application"),
    ("demand_reference", "需求提报ID", "application"),
    ("key_position", "是否关键岗位", "application"),
    ("source_project_joined", "是否已入项", "application"),
    ("source_security_level", "密级", "application"),
    ("delivery_line", "交付线归属", "application"),
    ("school", "学校", "education"),
    ("major", "专业", "education"),
    ("institution_level", "院校等级", "education"),
    ("graduation_year", "毕业年限", "education"),
    ("education", "学历", "education"),
    ("resume_attachment", "简历附件", "education"),
    ("english", "英语能力", "ability"),
    ("minor_language_levels", "小语种等级水平（多选）", "ability"),
    ("minor_certificate", "小语种等级水平证书", "ability"),
    ("written_test", "笔试结果", "ability"),
    ("capability_direction", "能力方向", "ability"),
    ("source", "来源", "recruitment"),
    ("recruiter", "招聘联络人", "recruitment"),
    ("recruiter_work_no", "联络人工作号", "recruitment"),
    ("recruiter_backup", "招聘联络人-备用", "recruitment"),
    ("recruitment_date", "招聘日期", "recruitment"),
    ("source_status", "状态", "recruitment"),
    ("interview_registration", "面试登记", "recruitment"),
    ("recruitment_month", "招聘月份", "recruitment"),
    ("source_offer_action", "进入offer审批", "recruitment"),
    ("internal_referral", "是否内推", "recruitment"),
    ("source_message_status", "消息推送", "recruitment"),
    ("source_created_date", "创建记录日期", "recruitment"),
    ("source_created_at", "创建时间", "recruitment"),
    ("first_day_status", "第一天状态", "training"),
    ("training_result", "培训结果评定", "training"),
    ("training_location", "培训地点", "training"),
    ("source_subsidy_days", "培训补贴发放天数（项目经理填写）", "training"),
    ("source_checkout_status", "第一天签退情况", "training"),
    ("training_mentor", "带教PM", "training"),
    ("source_checkin_account", "个人账号-签到", "training"),
    ("source_employment_status", "在职状态", "onboarding"),
    ("source_salary", "薪资", "onboarding"),
    ("source_onboarding_score", "成功入职分数", "onboarding"),
    ("source_hire_date", "入职日期", "onboarding"),
    ("source_ad_account", "AD账号", "onboarding"),
    ("source_account_deleted", "账号是否删除", "onboarding"),
    ("source_intern_salary_check", "在校实习生薪资验证", "onboarding"),
    ("source_workstation", "工位", "onboarding"),
    ("source_account_reminder", "账号工位提醒", "onboarding"),
    ("source_onboarding_status", "进入入职清单", "onboarding"),
    ("source_person_link", "人员", "onboarding"),
)

# 飞书多维表格中的非业务交互按钮列，保留在同步白名单以兼容既有配置，但不在候选人详情中展示。
NON_DISPLAY_SOURCE_KEYS = frozenset({"source_reminder"})
SOURCE_KEYS = frozenset(key for key, _, _ in SOURCE_FIELDS) | NON_DISPLAY_SOURCE_KEYS
ATTACHMENT_KEYS = frozenset({"resume_attachment", "minor_certificate", "written_test"})
SALARY_KEYS = frozenset({"source_salary", "source_intern_salary_check"})


def canonical_snapshot(snapshot):
    result = dict(snapshot or {})
    if "training_result" not in result and "second_day_status" in result:
        result["training_result"] = result["second_day_status"]
    result.pop("second_day_status", None)
    return result
