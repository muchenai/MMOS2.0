// @vitest-environment node
import { describe, expect, it } from 'vitest';
import type { Schema } from '../src/features/projects/api';
import { DemoStore } from './demoStore';
import { acceptancePath } from './acceptanceFixtures';

type Acceptance = Schema['AcceptanceOut'];
const url = (path: string) => new URL(path, 'http://127.0.0.1');
const get = (store: DemoStore, path: string) => store.dispatch('GET', url(path)).body;
const list = (store: DemoStore, query = '') => get(store, acceptancePath + query) as { count: number; items: Acceptance[] };

describe('linked project acceptance preview', () => {
  it.each([13, 104])('uses identical stage records in project %i, management, detail and settlement summary', projectId => {
    const store = new DemoStore();
    const page = list(store, '?project_id=' + projectId + '&limit=20');
    expect(page.count).toBe(3);
    expect(page.items.map(row => row.status)).toEqual(['ACCEPTED', 'ACCEPTED', 'SUBMITTED']);
    const summary = get(store, `/api/v1/annotation-projects/projects/${projectId}/settlement-summary`) as { batches: Acceptance[]; accepted_amount: string };
    for (const row of page.items) {
      expect(row.project_id).toBe(projectId);
      expect(row.workflow_version).toBe(2);
      expect(row.acceptance_no).toHaveLength(10);
      expect(row.period_start! <= row.period_end!).toBe(true);
      expect(row.revisions.at(-1)?.after ?? {}).toBeDefined();
      expect(get(store, acceptancePath + '/' + row.acceptance_id)).toMatchObject(row);
      expect(summary.batches.find(batch => batch.acceptance_id === row.acceptance_id)).toMatchObject({
        acceptance_no: row.acceptance_no, amount: row.amount, status: row.status,
      });
    }
    expect(Number(summary.accepted_amount)).toBe(page.items.filter(row => row.status === 'ACCEPTED').reduce((total, row) => total + Number(row.amount), 0));
    expect((get(store, `/api/v1/annotation-projects/projects/${projectId}`) as { acceptance_summary: string }).acceptance_summary).toBe('2 批已通过，1 批待审核');
  });

  it('filters stage tabs and project IDs before pagination without inventing early-project acceptances', () => {
    const store = new DemoStore();
    expect(list(store, '?project_id=104&stage=REVIEW').items.map(row => row.status)).toEqual(['SUBMITTED']);
    expect(list(store, '?project_id=104&stage=ACCEPTED').count).toBe(2);
    expect(list(store, '?project_id=104&offset=2&limit=1').items[0].status).toBe('SUBMITTED');
    expect(list(store, '?project_id=101').count).toBe(0);
    expect(list(store, '?project_id=125').count).toBe(0);
  });

  it('keeps create, edit, submit, withdraw and resubmit in the same project list and history', () => {
    const store = new DemoStore();
    const createBody = { project_id: 104, workflow_version: 2, idempotency_key: 'local-stage-create', amount: '1200.00',
      period_start: '2026-11-21', period_end: '2026-11-23', quantity_description: '20', evidence_file_id: 1, is_final: false };
    const created = store.dispatch('POST', url(acceptancePath), createBody);
    expect(created.status).toBe(200);
    const draft = created.body as Acceptance;
    expect(draft).toMatchObject({ project_id: 104, project_code: 'MC2026100104', project_name: '仓库货架空位检测',
      status: 'DRAFT', can_edit: true, can_submit: true, amount: '1200.00', acceptance_no: null });
    expect(store.dispatch('POST', url(acceptancePath), createBody).body).toEqual(draft);
    expect(list(store, '?project_id=104').count).toBe(4);
    const path = acceptancePath + '/' + draft.acceptance_id;
    const edited = store.dispatch('PATCH', url(path), { ...createBody, amount: '1500.00', version: draft.version }).body as Acceptance;
    expect(edited.amount).toBe('1500.00');
    const submitted = store.dispatch('POST', url(path + '/submit'), { version: edited.version }).body as Acceptance;
    expect(submitted).toMatchObject({ status: 'SUBMITTED', can_edit: false, can_withdraw: true, submission_number: 1 });
    expect(submitted.acceptance_no).toHaveLength(10);
    expect(store.dispatch('POST', url(path + '/withdraw'), { version: draft.version }).status).toBe(409);
    const withdrawn = store.dispatch('POST', url(path + '/withdraw'), { version: submitted.version }).body as Acceptance;
    expect(withdrawn).toMatchObject({ status: 'WITHDRAWN', can_edit: true, can_submit: true });
    const resubmitted = store.dispatch('POST', url(path + '/submit'), { version: withdrawn.version }).body as Acceptance;
    expect(resubmitted.acceptance_no).toBe(submitted.acceptance_no);
    expect(resubmitted.submission_number).toBe(2);
    expect(resubmitted.revisions.map(event => event.action)).toEqual(['CREATE', 'EDIT', 'SUBMIT', 'WITHDRAW', 'SUBMIT']);
    expect(list(store, '?project_id=104&stage=REVIEW').items).toContainEqual(resubmitted);
  });

  it('reviews an existing stage using the real ACCEPTED and NEEDS_CHANGES status values', () => {
    const store = new DemoStore();
    const pending = list(store, '?project_id=13&stage=REVIEW').items[0];
    const path = acceptancePath + '/' + pending.acceptance_id;
    expect(store.dispatch('POST', url(path + '/review'), { version: pending.version, approve: false }).status).toBe(422);
    const returned = store.dispatch('POST', url(path + '/review'), { version: pending.version, approve: false, reason: '补充抽检截图' }).body as Acceptance;
    expect(returned.status).toBe('NEEDS_CHANGES');
    const submitted = store.dispatch('POST', url(path + '/submit'), { version: returned.version }).body as Acceptance;
    expect(store.dispatch('POST', url(path + '/review'), { version: submitted.version, approve: true }).status).toBe(403);
    const reviewer = new DemoStore();
    const approved = reviewer.dispatch('POST', url(path + '/review'), { version: pending.version, approve: true }).body as Acceptance;
    expect(approved).toMatchObject({ status: 'ACCEPTED', billing_request_status: 'PENDING', can_edit: false, can_submit: false });
    expect(list(reviewer, '?project_id=13&stage=ACCEPTED').count).toBe(3);
    expect(reviewer.dispatch('PATCH', url(path), { version: approved.version, amount: '0' }).status).toBe(409);
  });

  it('rejects missing projects, invalid amounts, malformed periods and incomplete submissions', () => {
    const store = new DemoStore();
    expect(store.dispatch('POST', url(acceptancePath), {}).status).toBe(422);
    const base = { project_id: 104, workflow_version: 2, idempotency_key: 'incomplete-stage', amount: '-1' };
    expect(store.dispatch('POST', url(acceptancePath), base).status).toBe(422);
    expect(store.dispatch('POST', url(acceptancePath), { ...base, amount: '1.234' }).status).toBe(422);
    expect(store.dispatch('POST', url(acceptancePath), { ...base, amount: '1', period_start: '2026-11-31', period_end: '2026-12-01' }).status).toBe(422);
    const draft = store.dispatch('POST', url(acceptancePath), { ...base, amount: '0' }).body as Acceptance;
    expect(store.dispatch('POST', url(`${acceptancePath}/${draft.acceptance_id}/submit`), { version: draft.version }).status).toBe(422);
  });
});
