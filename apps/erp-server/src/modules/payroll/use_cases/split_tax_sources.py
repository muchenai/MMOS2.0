"""一份来源只声明一个税类；B 的固定模板是依据，A 不带税类时不猜。"""

from .statutory_import_workbooks import ImportProblem, read_template

B_CLASSES = {"TAX_B1": "工资薪金", "TAX_B2": "非连续劳务", "TAX_B3": "连续劳务"}


def source_class(template, declared):
    if template == "TAX_A":
        return declared
    fixed = B_CLASSES.get(template)
    return fixed if not declared or fixed == declared else None


def batch_class(sources, period):
    """仅对本主体确有多税类的人员调用；不同税类需分别预检，保持每行候选工资唯一。"""
    types = set()
    for fp, source in sources:
        if isinstance(source, str):
            template = source
        else:
            try:
                template = read_template(source.filename, source.content).template
            except ImportProblem:
                return None
        if template.startswith("FUND_"):
            continue
        t = source_class(template, period.tax_types.get(fp))
        if fp not in period.sources or not t:
            return None
        types.add(t)
    return next(iter(types)) if len(types) == 1 else None
