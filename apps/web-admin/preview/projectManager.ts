import { isRow, reference, type Row } from './contractSamples';

// All entries are active internal staff with employee numbers (the backend's valid_pm rules).
export const demoProjectPeople = ['林清', '周然', '沈晓', '陈宁', '许安', '宋言'].map((name, i) => ({
  id: 7 + i, name, employee_no: 'DEMO-E' + String(7 + i).padStart(3, '0'),
  employment_status: 'EMPLOYED', status: 'ACTIVE',
}));

export const hrPeoplePath = '/api/v1/hr/people';
export const demoAdminPerson = demoProjectPeople.find(person => person.name === '陈宁')!;

export function upgradeLegacyProjectPeople(pages: Record<string, unknown>, directory: unknown) {
  if (!isRow(directory) || !Array.isArray(directory.items)) return;
  const seeds = directory.items.filter(isRow);
  const seed = seeds.find(row => row.person_id === 7);
  if (!seed) return;
  const isLegacy = (row: unknown): row is Row => isRow(row) && row.person_id === 7 &&
    row.employee_no === 'SYNTH-007' && row.name === '合成人员';
  const upgrade = (row: Row) => ({ ...row, name: seed.name, employee_no: seed.employee_no,
    person_type: row.person_type === 'EMPLOYEE' ? seed.person_type : row.person_type });
  const savedDetail = pages[hrPeoplePath + '/7'];
  if (isLegacy(savedDetail)) pages[hrPeoplePath + '/7'] = upgrade(savedDetail);
  const saved = pages[hrPeoplePath];
  if (!isRow(saved) || !Array.isArray(saved.items) || !saved.items.some(isLegacy)) return;
  const items = saved.items.map(row => isLegacy(row) ? upgrade(row) : row);
  const ids = new Set(items.filter(isRow).map(row => row.person_id));
  for (const row of seeds) {
    if (!ids.has(row.person_id) && pages[hrPeoplePath + '/' + row.person_id] !== null) items.push(row);
  }
  pages[hrPeoplePath] = { ...saved, items, count: items.length };
}

export function projectManagerPeople(directory: unknown, pages: Record<string, unknown>) {
  if (!isRow(directory) || !Array.isArray(directory.items)) return [];
  return directory.items.filter(isRow).flatMap(row => {
    const detail = pages[hrPeoplePath + '/' + row.person_id];
    return detail === null ? [] : [{ ...row, ...(isRow(detail) ? detail : {}) }];
  });
}

export function eligibleProjectManager(person: Row): person is Row & { person_id: number; name: string; employee_no: string } {
  return typeof person.person_id === 'number' && Number.isInteger(person.person_id) && person.person_id > 0 &&
    typeof person.name === 'string' &&
    typeof person.employee_no === 'string' && Boolean(person.employee_no.trim()) &&
    person.status === 'ACTIVE' && person.person_type === 'INTERNAL';
}

// Mirrors annotation.project_status.TERMINAL_PROJECT_STATUSES. Historical imports
// can be reassigned once backfilled; is_legacy is a separate server-side flag.
const terminal = new Set(['CLOSED', 'DELIVERY_COMPLETED', 'ENDED', 'VOIDED', 'CANCELLED']);
export function canReassignDemoProject(project: Row) {
  return project.is_legacy !== true && reference('ProjectStatus').enum?.includes(project.status) === true
    && !terminal.has(String(project.status));
}

export function savedProjectManager(pages: Record<string, unknown>, projectId: unknown) {
  const saved = pages['/api/v1/annotation-projects/projects/' + projectId];
  return isRow(saved) && typeof saved.pm_id === 'number' && typeof saved.pm_name === 'string'
    ? { pm_id: saved.pm_id, pm_name: saved.pm_name } : undefined;
}

// These endpoints read the current owner from Project. Audit actors, invoice
// snapshots and individual report submissions retain the recorded identities.
export function projectManagerProjection(path: string, data: unknown, pages: Record<string, unknown>) {
  if (!isRow(data)) return data;
  const root = '/api/v1/annotation-projects/';
  const route = path.slice(root.length);
  if (!path.startsWith(root) || !/^(?:operations\/(?:reports(?:\/\d+)?|unsubmitted|projects\/\d+\/weeks\/[\d-]+)|acceptances(?:\/\d+|\/project-options)?)$/.test(route))
    return data;
  const update = (row: unknown) => {
    if (!isRow(row)) return row;
    if (isRow(row.source)) {
      const manager = savedProjectManager(pages, row.source.project_id);
      return manager ? { ...row, source: { ...row.source, ...manager } } : row;
    }
    const manager = savedProjectManager(pages, row.project_id);
    return manager && 'pm_name' in row ? { ...row, ...manager } : row;
  };
  return Array.isArray(data.items) ? { ...data, items: data.items.map(update) } : update(data);
}
