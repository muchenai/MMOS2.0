"""只投影明确控件 ID；引用组中的未知值与私密兄弟字段不被保留。"""


def project_approval_controls(controls, mapping):
    selected, seen = [], set()
    wanted = set(mapping.fields.values())
    if mapping.subject_widget_id:
        wanted.add(mapping.subject_widget_id)
    visited = 0

    def visit(node, depth=0):
        nonlocal visited
        visited += 1
        if visited > 5000 or depth > 16:
            raise ValueError("approval_controls_invalid")
        if isinstance(node, list):
            for value in node:
                visit(value, depth + 1)
        elif isinstance(node, dict):
            widget_id = node.get("id")
            if isinstance(widget_id, str) and widget_id in wanted:
                if widget_id in seen:
                    raise ValueError("approval_controls_ambiguous")
                seen.add(widget_id)
                selected.append(
                    {k: node[k] for k in ("id", "type", "value", "open_ids", "option") if k in node}
                )
            else:
                for value in node.values():
                    if isinstance(value, (dict, list)):
                        visit(value, depth + 1)

    for control in controls:
        if control["id"] in wanted:
            visit(control)
        elif control["id"] in mapping.container_widget_ids:
            if control.get("type") not in {"mutableGroup", "workGroup"}:
                raise ValueError("approval_controls_invalid")
            visit(control.get("value"))
        elif control.get("type") in {"mutableGroup", "workGroup"}:
            # 复制模板或未列举的引用多维表格/加班组容器也只投影白名单控件，不泄露兄弟字段。
            visit(control.get("value"))
    return tuple(selected)
