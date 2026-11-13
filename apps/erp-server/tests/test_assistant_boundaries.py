import ast
from pathlib import Path


def test_assistant_cannot_import_other_domain_models():
    """在出现真实用例前保持空能力集；将来操作只走目标 services。"""
    root = Path(__file__).parents[1] / "src/modules/assistant"
    for source in root.rglob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                assert not (module.startswith("modules.") and ".models" in module), source
            elif isinstance(node, ast.Import):
                assert not any(
                    name.name.startswith("modules.") and ".models" in name.name
                    for name in node.names
                ), source


def test_plans_use_only_public_domain_services():
    root = Path(__file__).parents[1] / "src/modules/assistant"
    for source in root.glob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("modules."):
                assert ".use_cases" not in node.module, source
                assert ".cli_sensitive" not in node.module, source
