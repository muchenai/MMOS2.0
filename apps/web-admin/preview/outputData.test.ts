// @vitest-environment node
import { it, expect } from 'vitest';
import type { components } from '@mmos/api-client';
import { DemoStore } from './demoStore';
import { previewProjects } from '../../../tests/e2e/fixtures/preview/project-catalog';
type Schemas = components['schemas'];
const base = 'http://localhost/api/v1/';
it('grants the local identity the catalog and composed web actions', () => {
  const store = new DemoStore(),
    read = (path: string) => store.dispatch('GET', new URL(path, base)).body;
  const session = read('iam/session') as Schemas['SessionInfo'];
  const caps = read('annotation-projects/capabilities') as Schemas['Capabilities'];
  const administration = read('iam/authorization/state') as Schemas['AuthorizationState'];
  const expected = administration.catalog
    .filter((p) => !p.deprecated && p.integration_status === 'integrated')
    .map((p) => p.code);
  expect(expected.length).toBeGreaterThan(500);
  for (const code of [
    ...expected,
    'annotation.manage_banks',
    'annotation.import_bank_statements',
    'organization.delete_position',
  ]) {
    expect(session.user?.permissions).toContain(code);
    expect(caps.operations?.[code]).toBe(true);
  }
  expect(caps.manage_person_links).toBe(true);
  expect(caps.position_costs?.create_position_costs).toBe(true);
});
it('reconciles monthly output, person scopes, attendance and workspace for every example project', () => {
  const store = new DemoStore(),
    read = (path: string) => store.dispatch('GET', new URL('annotation-projects/' + path, base)).body;
  const workspace = read(
    'output-workspace?date_from=2026-11-01&date_to=2026-11-30',
  ) as Schemas['OutputWorkspacePage'];
  for (const project of previewProjects) {
    const id = project.project_id;
    const metrics = (scope: string, month = '2026-11') =>
      read(
        'projects/' + id + '/metrics?month=' + month + '&person_scope=' + scope,
      ) as Schemas['ProjectMetricsOut'];
    const all = metrics('all');
    const records = read(
        'projects/' + id + '/output-records?date_from=2026-11-01&date_to=2026-11-30',
      ) as Schemas['OutputFactPage'];
    const detail = read('output-projects/' + id) as Schemas['OutputProjectDetail'];
    expect(detail.recent_date_from).toBe('2026-11-09');
    expect(records.count).toBeGreaterThan(0);
    for (let i = 1; i < records.items.length; i++) {
      expect(records.items[i - 1].work_date >= records.items[i].work_date).toBe(true);
    }
    expect(all.output?.detail_count).toBe(records.count);
    const total = records.items.reduce((s, r) => s + Number(r.normalized_fields['产出量']), 0);
    expect(Number(all.output?.metrics.total_output.value)).toBe(total);
    expect(
      Number(metrics('internal').output?.metrics.total_output.value) +
        Number(metrics('external').output?.metrics.total_output.value),
    ).toBe(total);
    const row = workspace.items.find((r) => r.project_id === id);
    expect(row?.can_view_output).toBe(true);
    expect(Number(row?.summary?.totals.output_quantity)).toBe(total);
    const attendance = read(
      'attendance/projects/' + id + '/effective?month=2026-11',
    ) as Schemas['AttendanceEffectivePage'];
    expect(Number(all.attendance?.total_days.value)).toBe(
      attendance.items.reduce((s, r) => s + Number(r.values.attendance_days), 0),
    );
    const key = records.items[0].person_key,
      person = read('projects/' + id + '/output-people/' + key + '/records') as Schemas['OutputFactPage'];
    expect(person.items.length).toBeGreaterThan(0);
    expect(person.items.every((r) => r.person_key === key)).toBe(true);
    expect(metrics('all', '2025-11').output?.detail_count).toBe(0);
    store.dispatch(
      'PATCH',
      new URL('annotation-projects/projects/' + id + '/output-config/metric-basis', base),
      { version: 1, quantity_basis: 'EFFECTIVE' },
    );
    expect(Number(metrics('all').output?.metrics.total_output.value)).toBe(
      records.items.reduce((s, r) => s + Number(r.effective_quantity), 0),
    );
  }
});

it.each([
  [15, '包时', 63.6, 1.06],
  [104, '包天', 508.8, 8 * 1.06],
  [16, '包月', 10560, 8 * 22],
] as const)('reconciles project %i settlement hours to its approved %s price', (id, method, price, divisor) => {
  const store = new DemoStore();
  const read = (path: string) => store.dispatch('GET', new URL('annotation-projects/' + path, base)).body;
  const date = '2026-11-10';
  const range = 'date_from=' + date + '&date_to=' + date;
  expect(read('operating-sources/' + id)).toMatchObject({ approved_quote: { pricing_method: method, unit_price: price.toFixed(2) } });
  const records = read('projects/' + id + '/output-records?' + range) as Schemas['OutputFactPage'];
  expect(records.count).toBe(3);
  const hours = records.items.reduce((sum, row) => sum + Number(row.normalized_fields['项目结算工时']), 0);
  expect(hours).toBe(18.5);
  const expected = (hours * price / divisor).toFixed(2);
  expect(read('projects/' + id + '/cost-profit?' + range)).toMatchObject({ totals: { value: { value: expected } } });
  expect(read('operations/summary?kind=day&selected_date=' + date + '&project_ids=' + id)).toMatchObject({ totals: { value: { value: expected } } });
});
