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
from modules.iam.permission_catalog import catalog_items

snapshot = json.loads((folder / 'catalog.json').read_text(encoding='utf-8'))
entries = snapshot['entries']
current = catalog_items()
errors = []
check = lambda condition, message: errors.append(message) if not condition else None
check(len(entries) == snapshot['count'] == len(current), 'catalog count mismatch')
codes = {r['code'] for r in entries}
check(len(codes) == len(entries), 'duplicate permission codes')
check(codes == {r['code'] for r in current}, 'catalog codes drift')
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
for name in ('README.md', 'system-matrix.md', 'catalog.md', 'recruitment-pilot.md'):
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
pilot = (folder / 'recruitment-pilot.md').read_text(encoding='utf-8')
check(all(f'REC-{i:02}' in pilot for i in range(1,25)), 'missing acceptance scenario')
result = dict(
    baseline_commit=snapshot['baseline_commit'],
    workspace_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
    catalog_count=len(entries), resource_count=len({r['object'] for r in entries}),
    finance_field_count=sum(r['object']=='finance_field' for r in entries),
    integration_status_counts=dict(Counter(r['integration_status'] for r in entries)),
    deprecated_count=sum(bool(r['deprecated']) for r in entries),
    source_reference_count=references, local_link_count=links,
    acceptance_scenarios=24, scope_probe=probe,
    runtime_database_inspected=False, orm_http_tests_run=False,
    browser_acceptance_run=False, business_code_modified=False,
    errors=errors, passed=not errors,
)
(folder / 'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
raise SystemExit(bool(errors))
