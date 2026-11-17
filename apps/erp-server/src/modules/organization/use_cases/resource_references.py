"""集中说明引用检查；历史资料和未知新关系均不自动放行。"""

# 明确已知业务关联的说明；新增模块的引用仍由下方兜底检查覆盖。
REFERENCE_LABELS = {
    "organization.organization": "下级部门或公司关联",
    "organization.position": "岗位关联（含历史岗位）",
    "hr.person": "人员资料",
    "hr.employmentassignment": "任职记录（含历史）",
    "iam.authorizationbinding": "角色授权",
    "iam.permissionscope": "权限范围",
    "organization.feishudepartmentmapping": "飞书部门来源映射",
    "organization.feishupositionmapping": "飞书岗位来源映射",
}


def first_reference_label(row):
    """只查是否存在，不回显姓名；不修改或级联清理任何关联。"""
    for relation in row._meta.related_objects:
        model = relation.related_model
        if model._base_manager.filter(**{relation.field.name: row.pk}).exists():
            return REFERENCE_LABELS.get(model._meta.label_lower, "业务或来源记录")
    return None
