// @vitest-environment node
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { expect, it } from 'vitest';
import { DemoStore } from './demoStore';
import type { Row } from './contractSamples';

const project = 'projects/15';
const config = project + '/output-config';
const url = (path: string) => new URL('/api/v1/annotation-projects/' + path, 'http://localhost');
const base = 'https://demo.feishu.cn/base/DemoOutput';
const mapping = { 产出量: '实际产量', 有效产出量: '有效产量', 项目结算工时: '结算工时' };

it('discovers a view, previews and confirms its mapping, and reopens the same project binding from disk', () => {
  const temp = mkdtempSync(join(tmpdir(), 'mmos-output-source-'));
  const file = join(temp, 'preview.json');
  try {
    const store = new DemoStore(file);
    const get = (path: string) => store.dispatch('GET', url(path)).body as Row;
    const before = get(config);
    const other = get('projects/13/output-config');
    const options = store.dispatch('POST', url(config + '/source-options'), { url: base }).body as {options: {canonical_url: string; label: string}[]};
    const trial = options.options.find(option => option.label.includes('试标'))!;
    expect(trial).toBeDefined();
    const command = { version: before.version, kind: 'FEISHU', table_url: trial.canonical_url, file_id: null, sheet_name: '' };
    expect(store.dispatch('POST', url(config + '/preview'), command)).toMatchObject({
      status: 200, body: { actual_columns: expect.arrayContaining(['日期', '试标成本', '实际产量']), missing_required_columns: [], suggested_mapping: mapping },
    });
    expect(store.dispatch('PUT', url(config), { ...command, field_mapping: mapping, mapping_confirmed: false }).status).toBe(422);
    expect(store.dispatch('PUT', url(config), { ...command, field_mapping: { 产出量: '不存在的列' }, mapping_confirmed: true }).status).toBe(422);
    expect(existsSync(file)).toBe(false);
    expect(get(config)).toEqual(before);
    const save = { ...command, field_mapping: mapping, mapping_confirmed: true };
    const reply = store.dispatch('PUT', url(config), save);
    expect(reply).toMatchObject({status: 200, body: { status: 'CONFIGURED', version: 2, sync_ready: true, collection_status: 'NOT_CONNECTED', field_mapping: mapping }});
    const saved = new DemoStore(file).dispatch('GET', url(config)).body as Row;
    expect(saved).toMatchObject({ table_url: command.table_url, field_mapping: mapping, version: 2, file_id: null, kind: 'FEISHU' });
    expect(saved.logical_source_id).not.toBe(before.logical_source_id);
    expect(get('projects/13/output-config')).toEqual(other);
    expect(get(project + '/startup')).toMatchObject({ links: { OUTPUT: { source_version: 2, url: command.table_url, validated: true } } });
    expect(get('output-sources?search=MC2026100015')).toMatchObject({ items: [expect.objectContaining({ table_url: command.table_url, version: 2 })] });
    expect(get(project + '/metrics')).toMatchObject({ output: { logical_source_id: saved.logical_source_id, detail_count: 0, last_sync_at: null } });
    expect(store.dispatch('PUT', url(config), save).status).toBe(409);
    expect(store.dispatch('PUT', url(config), { ...save, version: 2 })).toMatchObject({ status: 200, body: { version: 3, logical_source_id: saved.logical_source_id } });
    expect(store.dispatch('POST', url(project + '/output-sync-requests'), { version: 3, date_from: '2026-11-10', date_to: '2026-11-10' })).toMatchObject({status: 200, body: { logical_source_id: saved.logical_source_id }});
    expect(get(project + '/metrics')).toMatchObject({ output: { detail_count: 3, last_sync_status: 'SUCCEEDED' } });
    expect(get(project + '/output-records?logical_source_id=' + saved.logical_source_id)).toMatchObject({count: 3});
  } finally { rmSync(temp, { recursive: true, force: true }); }
});

it('recognizes the saved file source, validates project file ownership, and retains the file on disable', () => {
  const store = new DemoStore();
  const seed = store.dispatch('GET', url(config)).body as Row;
  const file = { version: 1, kind: 'FILE', file_id: seed.file_id, sheet_name: '每日产出', field_mapping: { 项目结算工时: '结算时长' }, mapping_confirmed: true };
  expect(store.dispatch('POST', url(config + '/preview'), file)).toMatchObject({ status: 200, body: { missing_required_columns: [], mapped_columns: expect.arrayContaining(['项目结算工时']) } });
  expect(store.dispatch('PUT', url(config), file)).toMatchObject({status: 200, body: {logical_source_id: 'DEMO-OUTPUT-15', version: 2}});
  expect(store.dispatch('POST', url(config + '/preview'), {...file, file_id: 654321, version: 2}).status).toBe(422);
  expect(store.dispatch('PUT', url(config), {version: 2, kind: 'FEISHU', table_url: ''})).toMatchObject({status: 200, body: {status: 'DISABLED', sync_ready: false, file_id: file.file_id}});
});
