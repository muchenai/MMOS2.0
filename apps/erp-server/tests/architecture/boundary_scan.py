"""有明确覆盖边界的 AST 检查：导入、ORM 调用链和局部变量别名。

不声称解决动态导入、任意反射或跨函数数据流；这些仍需代码审查。
"""

import ast
from importlib.util import resolve_name

WRITES = {
    "save",
    "asave",
    "delete",
    "adelete",
    "create",
    "acreate",
    "update",
    "aupdate",
    "get_or_create",
    "aget_or_create",
    "update_or_create",
    "aupdate_or_create",
    "bulk_create",
    "abulk_create",
    "bulk_update",
    "abulk_update",
    "add",
    "aadd",
    "remove",
    "aremove",
    "set",
    "aset",
    "clear",
    "aclear",
}
PUBLIC = {"models", "services", "types"}


class BoundaryVisitor(ast.NodeVisitor):
    def __init__(self, module, filename, package):
        self.module = module
        self.filename = filename
        self.package = package
        self.bindings = {}
        self.errors = []

    def report(self, node, message):
        self.errors.append(f"{node.lineno}: {message}")

    def check_import(self, node, qualified):
        parts = qualified.split(".")
        if len(parts) < 3 or parts[0] != "modules":
            return
        foreign = parts[1] != self.module
        if foreign and parts[2] not in PUBLIC:
            self.report(node, f"禁止依赖其他模块内部实现 {qualified}")
        if foreign and self.filename in {"api.py", "tasks.py"} and parts[2] != "types":
            self.report(node, "路由和任务必须经本模块 services 调用")

    def visit_ImportFrom(self, node):
        module = node.module or ""
        if node.level:
            module = resolve_name("." * node.level + module, self.package)
        for name in node.names:
            qualified = f"{module}.{name.name}"
            self.bindings[name.asname or name.name] = qualified
            self.check_import(node, qualified)

    def visit_Import(self, node):
        for name in node.names:
            self.bindings[name.asname or name.name.split(".")[0]] = (
                name.name if name.asname else name.name.split(".")[0]
            )
            self.check_import(node, name.name)

    def origin(self, node):
        if isinstance(node, ast.Name):
            return self.bindings.get(node.id, "")
        if isinstance(node, ast.Attribute):
            root = self.origin(node.value)
            return f"{root}.{node.attr}" if root else ""
        if isinstance(node, ast.Call):
            return self.origin(node.func)
        if isinstance(node, ast.Subscript):
            return self.origin(node.value)
        return ""

    def bind(self, target, origin):
        if isinstance(target, ast.Name):
            self.bindings[target.id] = origin
        elif isinstance(target, (ast.Tuple, ast.List)):
            for part in target.elts:
                self.bind(part, origin)

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            self.bind(target, self.origin(node.value))

    def visit_AnnAssign(self, node):
        if node.value:
            self.visit(node.value)
            self.bind(node.target, self.origin(node.value))

    def visit_For(self, node):
        self.visit(node.iter)
        self.bind(node.target, self.origin(node.iter))
        for statement in node.body + node.orelse:
            self.visit(statement)

    def visit_FunctionDef(self, node):
        outer = self.bindings.copy()
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            self.bindings.pop(arg.arg, None)
        self.generic_visit(node)
        self.bindings = outer

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        if isinstance(node.func, ast.Attribute) and node.func.attr in WRITES:
            origin = self.origin(node.func.value).split(".")
            if len(origin) >= 3 and origin[0] == "modules" and origin[2] == "models":
                if origin[1] != self.module:
                    self.report(node, f"禁止直接写入 {origin[1]} 模型")
                elif self.filename in {"api.py", "tasks.py"}:
                    self.report(node, "路由和任务禁止直接写入模型")
        self.generic_visit(node)


def violations(source, *, module, filename, package=None):
    visitor = BoundaryVisitor(module, filename, package or f"modules.{module}")
    visitor.visit(ast.parse(source))
    return visitor.errors
