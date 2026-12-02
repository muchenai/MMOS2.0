// @vitest-environment node
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { DemoStore } from './demoStore';
import { cashActivity } from './cashJournal';
import { routes, sampleParams, resolvePath, match } from './demoRoutes';
import { isRow } from './contractSamples';

const url = (path: string) => new URL(path, 'http://127.0.0.1');
const requireBase = '/api/v1/annotation-projects/requirements';
describe('offline preview API', () => {
  it('persists PA defaults and individual QA overrides for one demo project', () => {
    const store = new DemoStore();
    const path = url('/api/v1/annotation-projects/projects/13/member-permissions');
    const body = { version:1, defaults:{ PA:['weekly_read','acceptance'], QA:['weekly_read'] },
      members:[{person_id:11,overrides:{weekly_read:false,output_read:true}}] };
    expect(store.dispatch('PUT', path, body).status).toBe(200);
    expect(store.dispatch('GET', path).body).toMatchObject({version:2, members:[
      {name:'陈宁',effective:['project_read','weekly_read','acceptance']},
      {name:'许安',overrides:{weekly_read:false,output_read:true},effective:['project_read','output_read']},
    ]});
    expect(store.dispatch('PUT', path, body).status).toBe(409);
  });
  it('repairs numeric units in saved reports without replacing a manual zero', () => {
    const dir = mkdtempSync(join(tmpdir(), 'mmos-weekly-unit-'));
    try {
      const path = '/api/v1/annotation-projects/operations/reports';
      const row = { id: 1, project_id: 12, week_start: '2026-11-20', checked_quantity: '0', quantity_unit: '18600.00' };
      const filename = join(dir, 'state.json');
      writeFileSync(filename, JSON.stringify({ next: 1001, created: [], repeats: {}, events: [], pages: {
        [path]: { items: [row], total: 1 }, [path + '/1']: row,
      } }));
      const store = new DemoStore(filename);
      const expected = { checked_quantity: '0', quantity_unit: '件', reference_unit: '件' };
      expect(store.dispatch('GET', url(path + '/1')).body).toMatchObject(expected);
      expect(store.dispatch('GET', url(path)).body).toMatchObject({ items: [expected] });
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
  it('uses the same billing basis, quantities and prices in weekly lists and details', () => {
    const store = new DemoStore();
    const base = '/api/v1/annotation-projects/operations';
    for (const group of ['reports', 'unsubmitted']) {
      const list = store.dispatch('GET', url(base + '/' + group)).body as { items: Record<string, unknown>[] };
      for (const row of list.items) {
        const path = group === 'reports' ? 'reports/' + row.id : `projects/${row.project_id}/weeks/${row.week_start}`;
        const detail = store.dispatch('GET', url(base + '/' + path)).body;
        const lookup = row.lookups as Record<string, unknown>;
        const unit = lookup.pricing_method === '包月' ? '人月' : lookup.pricing_method === '包时' ? '小时' : '件';
        expect(row.quantity_unit).toBe(unit);
        expect(detail).toMatchObject({ quantity_unit: unit, automatic_quantity: row.automatic_quantity, lookups: lookup });
        const quantity = Number(row.automatic_quantity);
        const amount = quantity * Number(lookup.unit_price);
        const value = lookup.pricing_method === '包月' ? amount / 8 / 22 : lookup.pricing_method === '包时' ? amount / 1.06 : amount;
        expect(value.toFixed(2)).toBe(row.output_value);
      }
    }
  });
  it('dispatches every declared method and exact route on isolated state', () => {
    const errors: string[] = [];
    for (const r of routes) {
      const p = resolvePath(r.path, sampleParams(r));
      try {
        const actual = match(r.method, p);
        if (actual?.route.path !== r.path) throw Error('matched ' + actual?.route.path);
        const reply = new DemoStore().dispatch(r.method, url(p),
          r.method === 'PUT' && p.endsWith('/member-permissions') ? {version:1,defaults:{PA:[],QA:[]},members:[]} : {});
        const validatedCommand = r.method !== 'GET' && (/\/acceptances(?:\/|$)/.test(p) || /\/settlement\/invoices\/\d+\/receipts$/.test(p)
          || /\/output-config(?:\/(?:source-options|preview))?$/.test(p) || /\/projects\/\d+\/reassign$/.test(p));
        if (reply.status >= 400 && !(validatedCommand && [409, 422].includes(reply.status))) throw Error(JSON.stringify(reply));
        if (r.shape && r.status !== 204 && reply.body === undefined) throw Error('missing body');
      } catch (e) {
        errors.push(r.method + ' ' + p + ' ' + String(e));
      }
    }
    expect(errors).toEqual([]);
  });
  it('moves a submitted project-week from previews to reports exactly once', () => {
    const store = new DemoStore();
    const base = '/api/v1/annotation-projects/operations';
    const list = (group: string) => (store.dispatch('GET', url(base + '/' + group)).body as { items: Record<string, unknown>[] }).items;
    const pending = list('unsubmitted')[0];
    const sameWeek = (row: Record<string, unknown>) => row.project_id === pending.project_id && row.week_start === pending.week_start;
    expect(list('reports').some(sameWeek)).toBe(false);
    const input = { project_id: pending.project_id, week_start: pending.week_start, deviation: '无偏差', measures: '持续跟进', idempotency_key: 'weekly-preview-submit' };
    const created = store.dispatch('POST', url(base + '/reports'), input);
    expect(created.status).toBeLessThan(300);
    expect(store.dispatch('POST', url(base + '/reports'), input)).toEqual(created);
    expect(list('unsubmitted').some(sameWeek)).toBe(false);
    expect(list('reports').filter(sameWeek)).toHaveLength(1);
    expect(created.body).toMatchObject({ project_name: pending.project_name, confirmation_status: 'CONFIRMED', id: expect.any(Number) });
  });
  it('round-trips create, edit, submit and idempotent retry across a local restart', () => {
    const dir = mkdtempSync(join(tmpdir(), 'mmos-preview-'));
    try {
      const filename = join(dir, 'state.json'),
        a = new DemoStore(filename);
      const input = { name: '交付批次增补', customer_id: 1, idempotency_key: 'example' };
      const created = a.dispatch('POST', url(requireBase), input);
      const row = created.body as Record<string, unknown>;
      expect(row.name).toBe(input.name);
      expect(a.dispatch('POST', url(requireBase), input)).toEqual(created);
      const b = new DemoStore(filename);
      const detail = url(requireBase + '/' + row.id);
      expect(b.dispatch('GET', detail).body).toMatchObject({ name: input.name, status: 'DRAFT' });
      expect(b.dispatch('PATCH', detail, { name: '第二批', version: 1 }).body).toMatchObject({
        name: '第二批',
        version: 2,
      });
      expect(b.dispatch('PATCH', detail, { name: '过期', version: 1 }).status).toBe(409);
      expect(b.dispatch('POST', url(detail.pathname + '/submit'), { version: 2 }).body).toMatchObject({
        status: 'AVAILABLE',
      });
      expect(
        b.dispatch('GET', url(requireBase + '?search=' + encodeURIComponent('第二批'))).body,
      ).toMatchObject({ items: [{ id: row.id, name: '第二批', status: 'AVAILABLE' }] });
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
  it('updates the matching approval and pending counter without contacting Feishu', () => {
    const store = new DemoStore(),
      path = '/api/v1/approvals/todos/5';
    const result = store.dispatch('POST', url(path + '/review'), {
      decision: 'RETURN',
      reason: '补充演示明细',
    });
    expect(result.status).toBe(200);
    expect(store.dispatch('GET', url(path)).body).toMatchObject({ status: 'RETURNED', can_review: false });
    expect(store.dispatch('GET', url('/api/v1/approvals/todos/count')).body).toMatchObject({ count: 2 });
  });
  it('assigns a recruitment request and reflects it in both reads', () => {
    const store = new DemoStore(),
      base = '/api/v1/hr/recruitment-requests';
    const body = { hr_person_id: 10, idempotency_key: 'assignment-1', items: [{ id: 2, version: 1 }] };
    const result = store.dispatch('POST', url(base + '/assign'), body);
    expect(result.body).toMatchObject({
      results: [{ id: 2, success: true, request: { status: 'ACTIVE', hr_name: '顾禾' } }],
    });
    expect(store.dispatch('POST', url(base + '/assign'), body)).toEqual(result);
    expect(store.dispatch('GET', url(base + '/2')).body).toMatchObject({ version: 2, hr_person_id: 10 });
    expect(store.dispatch('GET', url(base + '?status=ACTIVE')).body).toMatchObject({
      items: expect.arrayContaining([expect.objectContaining({ id: 2 })]),
    });
  });
  it('applies scheduling decisions to the row and todo count', () => {
    const store = new DemoStore(),
      base = '/api/v1/annotation-projects/scheduling';
    const command = { request_key: 'transfer-1', rows: [{ person_id: 7, new_project_id: 15, version: 1 }] };
    expect(store.dispatch('POST', url(base + '/actions/transfer'), command).body).toMatchObject([
      { person_id: 7, status: 'SUCCEEDED', version: 2 },
    ]);
    expect(store.dispatch('GET', url(base + '/todo-counts')).body).toMatchObject({ confirm: 1 });
    expect(
      store.dispatch('POST', url(base + '/actions/decide_transfer'), {
        rows: [{ person_id: 7, approved: true, version: 2 }],
      }).body,
    ).toMatchObject([{ status: 'SUCCEEDED', version: 3 }]);
    expect(store.dispatch('GET', url(base + '/rows')).body).toMatchObject({
      items: expect.arrayContaining([expect.objectContaining({ person_id: 7, status: 'CONFIRMED' })]),
    });
    expect(store.dispatch('GET', url(base + '/todo-counts')).body).toMatchObject({ confirm: 0 });
  });
  it('changes a nested configuration without modifying project details', () => {
    const store = new DemoStore(),
      project = '/api/v1/annotation-projects/projects/12',
      config = project + '/output-config';
    const before = store.dispatch('GET', url(project));
    const current = store.dispatch('GET', url(config)).body as { version: number };
    expect(
      store.dispatch('PATCH', url(config + '/metric-basis'), {
        quantity_basis: 'EFFECTIVE',
        version: current.version,
      }).body,
    ).toMatchObject({ quantity_basis: 'EFFECTIVE' });
    expect(store.dispatch('GET', url(config)).body).toMatchObject({
      quantity_basis: 'EFFECTIVE',
      version: current.version + 1,
    });
    store.dispatch('POST', url(project + '/output-sync-requests'), { reason: '本地同步' });
    expect(store.dispatch('GET', url(project))).toEqual(before);
  });
  it('edits and removes a location that only exposes a list read', () => {
    const store = new DemoStore(),
      base = '/api/v1/organization/work-locations',
      row = url(base + '/1');
    store.dispatch('PUT', row, { name: '测试交付中心', version: 1 });
    expect(store.dispatch('GET', url(base)).body).toMatchObject({
      items: expect.arrayContaining([expect.objectContaining({ name: '测试交付中心' })]),
    });
    store.dispatch('DELETE', row, { version: 2 });
    expect(store.dispatch('GET', url(base)).body).toMatchObject({
      items: expect.not.arrayContaining([expect.objectContaining({ id: 1 })]),
    });
  });
  it('keeps cash journal entries and cash balance consistent after a local posting', () => {
    const store = new DemoStore(),
      base = '/api/v1/annotation-projects/';
    const balance = () => store.dispatch('GET', url(base + 'cash-balance')).body;
    const overview = () => store.dispatch('GET', url(base + 'cash-overview')).body;
    const incomeRows = () => store.dispatch('GET', url(base + 'cash-journal?effective_only=true&direction=income')).body;
    expect(balance()).toMatchObject({ current_balance: '134400.00' });
    const post = store.dispatch('POST', url(base + 'cash-journal'), {
      income: '1500.50',
      expense: '0.00',
      business_date: '2026-11-24',
      currency: 'CNY',
      summary: '交付尾款',
      bank_account_id: 1,
    });
    const id = (post.body as { id: number }).id;
    expect(store.dispatch('GET', url(base + 'cash-journal/' + id)).body).toMatchObject({
      summary: '交付尾款',
      balance: '135900.50',
    });
    expect(balance()).toMatchObject({ period_income: '20100.50', current_balance: '135900.50' });
    expect(overview()).toMatchObject({ income: '20100.50', expense: '9200.00', net: '10900.50', count: 4 });
    expect(incomeRows()).toMatchObject({ total: 2, items: expect.arrayContaining([expect.objectContaining({ id })]) });
    store.dispatch('POST', url(base + 'cash-journal/' + id + '/void'), { version: 1, reason: '撤销测试' });
    expect(balance()).toMatchObject({ current_balance: '134400.00' });
    expect(overview()).toMatchObject({ income: '18600.00', expense: '9200.00', net: '9400.00', count: 3,
      exclusions: [expect.objectContaining({ id, reason: 'voided' })] });
    expect(incomeRows()).toMatchObject({ total: 1, items: [{ id: 1 }] });
  });
  it('filters effective cash rows before pagination and uses the same scope for totals', () => {
    const store = new DemoStore();
    const read = (route: string) => store.dispatch('GET', url('/api/v1/annotation-projects/' + route)).body;
    const scope = 'date_from=2026-11-22&date_to=2026-11-23';
    expect(read('cash-overview?' + scope)).toMatchObject({ income: '0.00', expense: '9200.00', net: '-9200.00', count: 2 });
    expect(read('cash-journal?effective_only=true&direction=expense&limit=1&offset=1&' + scope))
      .toMatchObject({ total: 2, items: [{ id: 3, expense: '200.00' }] });
    expect(read('cash-overview?payer=演示银行')).toMatchObject({ income: '0.00', expense: '200.00', net: '-200.00', count: 1 });
    expect(read('cash-journal?effective_only=true&direction=net&payer=演示银行')).toMatchObject({ total: 1, items: [{ id: 3 }] });
    expect(read('cash-overview?date_to=2026-11-20')).toMatchObject({ income: '0.00', expense: '0.00', net: '0.00', count: 0 });
  });
  it('reconciles each expense category to the allocations on the matching effective entries', () => {
    const store = new DemoStore();
    const base = '/api/v1/annotation-projects/';
    const read = (path: string) => store.dispatch('GET', url(base + path)).body;
    expect(read('cash-overview')).toMatchObject({ expense: '9200.00', composition: [
      { category: '项目外协费', amount: '9000.00' }, { category: '银行手续费', amount: '200.00' },
    ] });
    const source = { business_date: '2026-11-24', income: '0.00', expense: '100.00', payer: '分摊测试',
      allocations: [{ category: '外协', amount: '40.20' }, { category: '外协', amount: '30.30' }] };
    store.dispatch('POST', url(base + 'cash-journal'), source);
    const scope = 'date_from=2026-11-24&payer=分摊测试';
    expect(read('cash-overview?' + scope)).toMatchObject({ expense: '100.00', composition: [
      { category: '外协', amount: '70.50' }, { category: '未关联支出', amount: '29.50' },
    ] });
    const drill = (category: string) => read('cash-journal?effective_only=true&direction=expense&' + scope + '&category=' + category);
    expect(drill('外协')).toMatchObject({ total: 1, items: [{ expense: '100.00', selected_category_amount: '70.50' }] });
    expect(drill('未关联支出')).toMatchObject({ total: 1, items: [{ selected_category_amount: '29.50' }] });
    expect(drill('银行手续费')).toMatchObject({ total: 0, items: [] });
    expect(read('cash-overview?date_to=2026-11-21')).toMatchObject({ expense: '0.00', composition: [] });
  });
  it('keeps excluded entries out of both cash totals and drill-down rows', () => {
    const base = { id: 1, income: '0.10', expense: '0.00', status: 'ACTIVE', inclusion_state: 'POSTED', business_date: '2026-11-22' };
    const invalid = [{ is_opening: true }, { status: 'VOIDED' }, { inclusion_state: 'PENDING_REVIEW' },
      { inclusion_state: 'EXCLUDED' }, { transfer_status: 'PAIRED' }, { business_date: '2026-02-30' },
      { income: '0' }, { income: '-5' }, { income: null }, { expense: '2' }];
    const entries = [base, { ...base, id: 2, income: '0.20' }, ...invalid.map((fields, i) => ({ ...base, id: i + 3, ...fields }))];
    const { totals, entries: detail } = cashActivity(entries, new URLSearchParams());
    expect(detail.map(row => row.id)).toEqual([1, 2]);
    expect(totals).toMatchObject({ income: '0.30', expense: '0.00', net: '0.30', count: 2 });
    expect(totals.exclusions).toHaveLength(invalid.length);
  });
  it('links operating configuration and local sync receipts to their actual read models', () => {
    const store = new DemoStore(),
      base = '/api/v1/annotation-projects/';
    const path = base + 'operating-sources/12';
    store.dispatch('POST', url(path + '/monthly-days'), { month: '2026-12', required_days: '22', version: 1 });
    expect(store.dispatch('GET', url(path)).body).toMatchObject({
      monthly_days: expect.arrayContaining([expect.objectContaining({ month: '2026-12' })]),
    });
    const proposed = store.dispatch('POST', url(base + 'projects/12/output-sync-requests'), {});
    const job = proposed.body as { id: number };
    expect(store.dispatch('GET', url(base + 'output-jobs/' + job.id)).body).toMatchObject({
      job: {id: job.id, status: 'SUCCEEDED', project_id: 12}, error_count: 0,
    });
  });
  it('returns synthetic PDF bytes and rejects absent routes and unknown fixture IDs', () => {
    const store = new DemoStore();
    expect(store.dispatch('GET', url('/api/v1/hr/historical-contracts/1/pdf')).type).toBe('application/pdf');
    expect(store.dispatch('GET', url('/api/v1/absent')).status).toBe(404);
    expect(store.dispatch('GET', url('/api/v1/annotation-projects/projects/999')).status).toBe(404);
    expect(isRow(store.dispatch('GET', url('/api/v1/iam/session')).body)).toBe(true);
  });
});

it('links approved prices to the actual quotation, round and signing record', () => {
  const store = new DemoStore();
  const read = (path: string) => store.dispatch('GET', url('/api/v1/annotation-projects/' + path)).body;
  const project = 'projects/13';
  const approved = { id: 50013, pricing_method: '计件', unit_price: '5.00' };
  const quote = { project_id: 13, quote_id: approved.id, status: 'SUCCEEDED', submitted_round_count: 1,
    pricing_method: approved.pricing_method, unit_price: approved.unit_price };
  expect(read('operating-sources/13')).toMatchObject({ approved_quote: approved });
  expect(read(project + '/quotation-context')).toMatchObject({ latest_quote: quote, history: [{ ...approved, round: 1 }] });
  expect(read('quotations/' + approved.id)).toMatchObject(quote);
  expect(read(project + '/signing')).toMatchObject({ quote_id: approved.id, quote_round: 1 });
  expect(read('projects/14/quotation-context')).toMatchObject({ latest_quote: null, history: [] });
});
