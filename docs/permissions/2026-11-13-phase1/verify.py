"""Validate the phase-one documentation snapshot without a database."""
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

folder = Path(__file__).resolve().parent
root = folder.parents[2]
sys.path.insert(0, str(root / 'apps/erp-server/src'))
from modules.iam.permission_catalog import business_permission_dependencies, catalog_items

snapshot = json.loads((folder / 'catalog.json').read_text(encoding='utf-8'))
entries = snapshot['entries']
current = catalog_items()
errors = []
check = lambda condition, message: errors.append(message) if not condition else None
check(len(entries) == snapshot['count'] == len(current), 'catalog count mismatch')
codes = {r['code'] for r in entries}
check(len(codes) == len(entries), 'duplicate permission codes')
check(codes == {r['code'] for r in current}, 'catalog codes drift')
saved_by_code = {row['code']: row for row in entries}
for row in current:
    for key, value in row.items():
        check(saved_by_code.get(row['code'], {}).get(key) == value, f"catalog field drift: {row['code']}.{key}")
for row in entries:
    check(row['declared_dependency_function'] == list(business_permission_dependencies(row['code'])), f"dependency function drift: {row['code']}")
for rel, digest in snapshot['metadata_sha256'].items():
    check(hashlib.sha256((root / rel).read_bytes()).hexdigest() == digest, f'source hash drift: {rel}')
missing_dependencies = sorted({d for r in entries for d in r['dependencies'] if d not in codes})
check(not missing_dependencies, f'unknown dependencies: {missing_dependencies}')
references = 0
for row in entries:
    for key in ('runtime_reference_candidates', 'test_reference_candidates'):
        for ref in row.get(key, []):
            path = root / ref['path']
            check(path.is_file(), f'missing source: {ref["path"]}')
            if path.is_file():
                check(0 < ref['line'] <= len(path.read_text(encoding='utf-8').splitlines()), f'invalid line: {ref}')
            references += 1
links = 0
for name in ('README.md', 'system-matrix.md', 'catalog.md', 'recruitment-pilot.md', 'completion-repairs.md'):
    doc = folder / name
    for link in re.findall(r'\]\(([^)]+)\)', doc.read_text(encoding='utf-8')):
        if '://' in link or link.startswith('#'): continue
        links += 1
        target = link.split('#')[0]
        # verification.json is written by this command below.
        check(target == 'verification.json' or (folder / target).exists(), f'broken link: {name}: {target}')
probe_run = subprocess.run([sys.executable, str(folder / 'scope-probe.py')], capture_output=True, text=True)
check(probe_run.returncode == 0, 'scope probe failed')
probe = json.loads((folder / 'scope-probe.json').read_text(encoding='utf-8'))
check(probe.get('baseline_commit') == snapshot['baseline_commit'], 'probe baseline mismatch')
pilot = (folder / 'recruitment-pilot.md').read_text(encoding='utf-8')
scenarios = re.findall(r'^\| (REC-\d{2}) \|', pilot, re.M)
check(len(scenarios) == 24 and set(scenarios) == {f'REC-{i:02}' for i in range(1,25)}, 'missing or duplicate acceptance scenario')
repair_path = folder / 'repair-verification.json'
repair = json.loads(repair_path.read_text(encoding='utf-8')) if repair_path.exists() else None
if repair:
    check(repair['failures'] == 0 and repair['tests'] > 0, 'repair tests not passed')
    for rel, digest in repair['source_sha256'].items():
        check(hashlib.sha256((root / rel).read_bytes()).hexdigest() == digest, f'repair evidence stale: {rel}')
domain = 'apps/erp-server/src/modules/hr/use_cases/recruitment_requests.py'
baseline_source = subprocess.check_output(['git','show',snapshot['baseline_commit']+':'+domain],cwd=root)
code_changed = baseline_source.replace(b'\r\n', b'\n') != (root/domain).read_bytes().replace(b'\r\n', b'\n')
result = dict(
    baseline_commit=snapshot['baseline_commit'],
    workspace_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
    catalog_count=len(entries), resource_count=len({r['object'] for r in entries}),
    finance_field_count=sum(r['object']=='finance_field' for r in entries),
    integration_status_counts=dict(Counter(r['integration_status'] for r in entries)),
    deprecated_count=sum(bool(r['deprecated']) for r in entries),
    source_reference_count=references, local_link_count=links,
    acceptance_scenarios=24, scope_probe=probe,
    runtime_database_inspected=False, orm_http_tests_run=bool(repair),
    repair_tests=repair["tests"] if repair else 0,
    browser_acceptance_run=False, business_code_modified=code_changed,
    errors=errors, passed=not errors,
)
(folder / 'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
raise SystemExit(bool(errors))
