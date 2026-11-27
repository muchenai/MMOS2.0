// @vitest-environment node
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, expect, it } from 'vitest';
import { DemoStore } from './demoStore';
import type { Row } from './contractSamples';

const root = '/api/v1/annotation-projects/';
const project = 'projects/13';
const url = (path: string) => new URL(path.startsWith('/api/') ? path : root + path, 'http://localhost');
const get = (store: DemoStore, path: string) => store.dispatch('GET', url(path)).body;
const detail = (store: DemoStore) => get(store, project) as Row;
const reassign = (store: DemoStore, input: Row) => store.dispatch('POST', url(project + '/reassign'), input);
const temporary: string[] = [];

afterEach(() => {
  for (const directory of temporary.splice(0)) rmSync(directory, { recursive: true, force: true });
});

function savedProject(changes: Row = {}, pages: Record<string, unknown> = {}, created: number[] = []) {
  const directory = mkdtempSync(join(tmpdir(), 'mmos-reassign-'));
  temporary.push(directory);
  const file = join(directory, 'preview.json');
  const seed = detail(new DemoStore());
  writeFileSync(file, JSON.stringify({ next: 1001, pages: {
    [root + project]: { ...seed, ...changes }, ...pages,
  }, created, repeats: {}, events: [] }));
  return { file, store: new DemoStore(file) };
}

it('binds the local superuser and their permissions to the same HR employee as the login', () => {
  const store = new DemoStore();
  expect(get(store, '/api/v1/iam/session')).toMatchObject({ user: { display_name: '陈宁', employee_no: 'DEMO-E010' } });
  expect(get(store, 'capabilities')).toMatchObject({ person_id: 10, operations: { 'annotation.reassign_project': true } });
  expect(get(store, '/api/v1/iam/authorization/people/10')).toMatchObject({ person_id: 10, name: '陈宁', is_superuser: true });
  expect(get(store, '/api/v1/hr/people/10')).toMatchObject({ person_id: 10, name: '陈宁', employee_no: 'DEMO-E010' });
});

it('upgrades an old saved sample directory without reactivating staff or resurrecting a deletion', () => {
  const path = '/api/v1/hr/people';
  const old = { person_id: 7, employee_no: 'SYNTH-007', name: '合成人员', status: 'INACTIVE', person_type: 'EMPLOYEE' };
  const { store } = savedProject({}, { [path]: { count: 1, items: [old] }, [path + '/7']: old, [path + '/9']: null });
  expect(get(store, path + '/7')).toMatchObject({ name: '林清', status: 'INACTIVE', person_type: 'INTERNAL' });
  const options = get(store, 'options/people') as {items: {id: number}[]};
  expect(options.items.map(person => person.id)).toEqual([8, 10, 11, 12]);
});

it('searches and pages active internal PM candidates with employee numbers', () => {
  const store = new DemoStore();
  const people = get(store, 'options/people') as { count: number; items: { id: number; label: string }[] };
  expect(people.count).toBeGreaterThanOrEqual(6);
  expect(new Set(people.items.map(person => person.id)).size).toBe(people.items.length);
  expect(people.items).toEqual(expect.arrayContaining([
    expect.objectContaining({ id: 7, label: expect.stringContaining('林清') }),
    expect.objectContaining({ id: 8, label: expect.stringContaining('周然') }),
  ]));
  const directoryPerson = get(store, '/api/v1/hr/people/7') as Row;
  expect(directoryPerson).toMatchObject({ person_id: 7, name: '林清', employee_no: 'DEMO-E007', status: 'ACTIVE', person_type: 'INTERNAL' });
  expect(people.items.find(person => person.id === directoryPerson.person_id)?.label)
    .toBe(directoryPerson.employee_no + ' · ' + directoryPerson.name);
  expect(get(store, 'options/people?search=' + encodeURIComponent('林清'))).toMatchObject({
    count: 1, items: [{ id: 7 }],
  });
  expect(get(store, 'options/people?search=DEMO-E008')).toMatchObject({ count: 1, items: [{ id: 8 }] });
  expect(get(store, 'options/people?offset=1&limit=1')).toMatchObject({ count: people.count, items: [people.items[1]] });
  expect(get(store, 'options/people?search=no-such-person')).toMatchObject({ count: 0, items: [] });
});

it('excludes locally disabled or external directory staff and rejects a direct reassignment atomically', () => {
  const seed = new DemoStore();
  const directory = get(seed, '/api/v1/hr/people/7') as Row;
  for (const change of [{ status: 'INACTIVE' }, { person_type: 'EXTERNAL' }]) {
    const changedPerson = { ...directory, ...change };
    const { file, store } = savedProject({}, { '/api/v1/hr/people/7': changedPerson });
    const before = detail(store);
    const disk = readFileSync(file, 'utf8');
    const choices = get(store, 'options/people') as { items: Row[] };
    expect(choices.items.some(person => person.id === 7), JSON.stringify(change)).toBe(false);
    expect(reassign(store, { version: before.version, pm_id: 7, reason: '人员交接' }).status).toBe(422);
    expect(detail(store)).toEqual(before);
    expect(get(store, '/api/v1/hr/people/7')).toMatchObject(changedPerson);
    expect(readFileSync(file, 'utf8')).toBe(disk);
    expect(reassign(store, { version: before.version, pm_id: 9, reason: '选择有效人员' })).toMatchObject({
      status: 200, body: { pm_id: 9, pm_name: '沈晓' },
    });
    expect(get(new DemoStore(file), '/api/v1/hr/people/7')).toMatchObject(changedPerson);
  }
});

it('includes a newly stored eligible directory person and leaves personnel master data intact', () => {
  const seed = new DemoStore();
  const directory = get(seed, '/api/v1/hr/people') as Row;
  const template = get(seed, '/api/v1/hr/people/7') as Row;
  const added = { ...template, person_id: 1001, name: '何知远', employee_no: 'MCE1001' };
  const items = [...directory.items as Row[], added];
  const { file, store } = savedProject({}, {
    '/api/v1/hr/people': { ...directory, items, count: items.length },
    '/api/v1/hr/people/1001': added,
  }, [1001]);
  const masterBefore = get(store, '/api/v1/hr/people');
  expect(get(store, 'options/people?search=MCE1001')).toMatchObject({
    count: 1, items: [{ id: 1001, label: 'MCE1001 · 何知远' }],
  });
  expect(reassign(store, { version: detail(store).version, pm_id: 1001, reason: '新负责人交接' })).toMatchObject({
    status: 200, body: { pm_id: 1001, pm_name: '何知远' },
  });
  const reopened = new DemoStore(file);
  expect(get(reopened, '/api/v1/hr/people')).toEqual(masterBefore);
  expect(get(reopened, '/api/v1/hr/people/1001')).toMatchObject(added);
  expect(get(reopened, '/api/v1/hr/people/7')).toEqual(template);
});

it('removes a temporary PM responsibility on subsequent reassignments while retaining independent roles', () => {
  const { file, store } = savedProject();
  const original = get(store, project + '/personnel') as Row[];
  for (const pmId of [10, 11]) {
    expect(reassign(store, { version: detail(store).version, pm_id: pmId, reason: '轮换负责人' }).status).toBe(200);
  }
  const reopened = new DemoStore(file);
  expect(detail(reopened)).toMatchObject({ pm_id: 11, pm_name: '许安' });
  const personnel = get(reopened, project + '/personnel') as Row[];
  const previous = personnel.find(person => person.name === '陈宁')!;
  const prior = original.find(person => person.name === '陈宁')!;
  expect(previous.roles).toEqual(prior.roles);
  expect(previous.sources).toEqual(prior.sources);
  expect(previous.current_member).toBe(prior.current_member);
  expect(personnel.find(person => person.name === '许安')).toMatchObject({
    roles: expect.arrayContaining(['质检负责人', '项目经理']), sources: expect.arrayContaining(['职责配置']),
  });
});

it('allows every nonterminal project state and repairs an old saved false capability', () => {
  const states = ['WAITING_TRIAL', 'TRIAL', 'TRIAL_SUCCEEDED', 'RETROSPECTIVE', 'TRIAL_FAILED',
    'WAITING_QUOTE', 'QUOTING', 'ESTABLISHED', 'WAITING_START', 'OPERATING', 'PAUSED',
    'STAGE_DELIVERED', 'FINAL_DELIVERED', 'ACCEPTING', 'SETTLING'];
  for (const status of states) {
    const { store } = savedProject({ status, can_reassign: false });
    const before = detail(store);
    expect(before.can_reassign, status).toBe(true);
    expect(reassign(store, { version: before.version, pm_id: 7, reason: '项目交接' }), status).toMatchObject({
      status: 200, body: { status, pm_id: 7, pm_name: '林清', version: Number(before.version) + 1 },
    });
  }
});

it('rejects all five terminal states without writing any data', () => {
  for (const status of ['CLOSED', 'DELIVERY_COMPLETED', 'ENDED', 'VOIDED', 'CANCELLED']) {
    const { file, store } = savedProject({ status, can_reassign: true });
    const before = detail(store);
    const disk = readFileSync(file, 'utf8');
    expect(before.can_reassign, status).toBe(false);
    expect(reassign(store, { version: before.version, pm_id: 7, reason: '项目交接' }).status, status).toBe(409);
    expect(detail(store), status).toEqual(before);
    expect(readFileSync(file, 'utf8'), status).toBe(disk);
  }
});

it('keeps project, history and disk atomic for the same PM, invalid input and stale versions', () => {
  const { store, file } = savedProject({ version: 3 });
  const before = detail(store);
  const history = get(store, project + '/history');
  const disk = readFileSync(file, 'utf8');
  const valid = { version: 3, pm_id: 7, reason: '交接' };
  const attempts: [Row, number][] = [
    [{ ...valid, pm_id: before.pm_id }, 422],
    [{ ...valid, reason: '  \n  ' }, 422],
    [{ ...valid, reason: '交'.repeat(1001) }, 422],
    [{ ...valid, version: 2 }, 409],
    [{ ...valid, pm_id: 999999 }, 404],
    [{ ...valid, pm_id: 0 }, 422],
    [{ ...valid, unexpected: true }, 422],
  ];
  for (const [input, status] of attempts) {
    expect(reassign(store, input).status, JSON.stringify(input)).toBe(status);
    expect(detail(store)).toEqual(before);
    expect(get(store, project + '/history')).toEqual(history);
    expect(readFileSync(file, 'utf8')).toBe(disk);
  }
});

it('persists one reassignment across the project list, history, personnel and quotation chain', () => {
  const { store, file } = savedProject({ can_reassign: false });
  const before = detail(store);
  const history = get(store, project + '/history') as Row;
  const context = get(store, project + '/quotation-context') as Row;
  const originalPersonnel = get(store, project + '/personnel') as Row[];
  const quote = context.latest_quote as Row;
  const quoteId = Number(quote.quote_id ?? quote.id);
  expect(quoteId).toBeGreaterThan(0);
  const command = { version: before.version, pm_id: 7, reason: '  负责人轮换  ' };
  expect(reassign(store, command)).toMatchObject({ status: 200, body: { pm_id: 7, pm_name: '林清', can_reassign: true } });
  expect(existsSync(file)).toBe(true);

  const reopened = new DemoStore(file);
  const saved = detail(reopened);
  expect(saved).toMatchObject({ pm_id: 7, pm_name: '林清', version: Number(before.version) + 1, status: before.status });
  expect(get(reopened, 'projects?search=' + encodeURIComponent(String(before.project_code)))).toMatchObject({
    items: expect.arrayContaining([expect.objectContaining({ project_id: 13, pm_id: 7, pm_name: '林清', version: saved.version })]),
  });
  const updatedHistory = get(reopened, project + '/history') as Row;
  expect(updatedHistory.statuses).toEqual(history.statuses);
  const operations = (updatedHistory.operations as Row[]).filter(operation => operation.action === 'project.reassigned');
  expect(operations).toHaveLength(1);
  expect(operations[0]).toMatchObject({ reason: '负责人轮换',
    before: { pm_id: before.pm_id, pm_name: before.pm_name, version: before.version },
    after: { pm_id: 7, pm_name: '林清', version: saved.version },
  });
  const personnel = get(reopened, project + '/personnel') as Row[];
  const managers = personnel.filter(person => Array.isArray(person.roles) && person.roles.includes('项目经理')
    && Array.isArray(person.sources) && person.sources.includes('职责配置'));
  expect(managers).toHaveLength(1);
  expect(managers[0]).toMatchObject({ name: '林清' });
  const previousMember = originalPersonnel.find(person => person.name === before.pm_name)!;
  expect(personnel.find(person => person.key === previousMember.key)).toMatchObject({
    name: previousMember.name, current_member: previousMember.current_member,
    first_work_date: previousMember.first_work_date, last_work_date: previousMember.last_work_date,
    sources: expect.arrayContaining(['项目成员']),
  });
  const updatedContext = get(reopened, project + '/quotation-context') as Row;
  expect(updatedContext).toMatchObject({ source: { pm_id: 7, pm_name: '林清' }, latest_quote: {
    pm_name: '林清', source: { pm_id: 7, pm_name: '林清' },
  } });
  const updatedQuote = get(reopened, 'quotations/' + quoteId) as Row;
  expect(updatedQuote).toMatchObject({ pm_name: '林清', source: { pm_id: 7, pm_name: '林清' },
    created_by_id: quote.created_by_id, submitted_by_id: quote.submitted_by_id, history: quote.history, events: quote.events });
  expect(get(reopened, 'quotations?search=' + encodeURIComponent(String(before.project_code)))).toMatchObject({
    items: expect.arrayContaining([expect.objectContaining({ project_id: 13, pm_name: '林清' })]),
  });
  const disk = readFileSync(file, 'utf8');
  expect(reassign(reopened, command).status).toBe(409);
  expect(readFileSync(file, 'utf8')).toBe(disk);
});
