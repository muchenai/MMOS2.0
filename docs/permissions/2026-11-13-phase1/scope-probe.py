import ast
import json
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[3]
baseline = json.loads((Path(__file__).parent / "catalog.json").read_text(encoding="utf-8"))["baseline_commit"]
ns = {}
for relative, name in [
    ('apps/erp-server/src/modules/iam/use_cases/business_authorization.py', 'effective_scope'),
    ('apps/erp-server/src/modules/hr/use_cases/recruitment_requests.py', '_visible'),
]:
    source = subprocess.check_output(['git', 'show', baseline + ':' + relative], cwd=root).decode('utf-8')
    tree = ast.parse(source)
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[function], type_ignores=[]), relative, 'exec'), ns)

class Rows:
    def all(self):
        return self
    def none(self):
        return 'none'
    def filter(self, **kwargs):
        return 'applicant=current_actor' if 'applicant' in kwargs else str(kwargs)

class Model:
    objects = Rows()

scope = ns['effective_scope']({'all'}, {'self'})
ns.update(RecruitmentRequest=Model, _scope=lambda actor, action: scope,
          active_person_id=lambda actor: 1, recruitment_manager_eligible=lambda actor: True)
result = ns['_visible'](object())
evidence = {
    'baseline_commit': baseline,
    'kind': 'baseline source-extracted branch probe; no Django, ORM, database or HTTP execution',
    'allow': ['all'], 'deny': ['self'], 'iam_effective_scope': scope,
    'actual_query_branch': result,
    'finding': 'all_except_self falls through to applicant=current_actor',
    'production_exposure': 'not assessed; requires actual grants and isolated ORM/API reproduction',
}
assert scope == 'all_except_self' and result == 'applicant=current_actor'
Path(__file__).with_suffix('.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
print(json.dumps(evidence, ensure_ascii=False))
