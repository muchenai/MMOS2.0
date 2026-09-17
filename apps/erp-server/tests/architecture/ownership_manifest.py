"""实施前冻结的模型字段、物理表和历史迁移摘要。"""

import json
from pathlib import Path

BASELINE = json.loads(
    Path(__file__).with_name("ownership_baseline.json").read_text(encoding="utf-8")
)
OWNERSHIP = BASELINE["models"]
MOVED = {name: item for name, item in OWNERSHIP.items() if item["app"] != "annotation"}
