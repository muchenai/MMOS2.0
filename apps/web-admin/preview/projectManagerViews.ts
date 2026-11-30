import { isRow, type Row } from './contractSamples';
import { arrayOf, fixed, withItems } from './demoRoutes';

type ProjectManager = { id: number; name: string; employee_no?: string; position?: string };
const root = '/api/v1/annotation-projects/';
const pmRoles = new Set(['PM', '项目经理']);
const strings = (value: unknown) => Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];

function matchesPerson(row: Row, person: ProjectManager) {
  if (row.member_type === 'EXTERNAL' || String(row.key).startsWith('candidate:')) return false;
  const personId = row.person_id ?? /^person:(\d+)$/.exec(String(row.key))?.[1];
  if (personId != null) return String(personId) === String(person.id);
  return Boolean(person.employee_no && row.employee_no === person.employee_no) || row.name === person.name;
}

function hasOtherResponsibility(project: Row, personId: number) {
  return [project.deputy_pm_id, project.mentor_pm_id].includes(personId)
    || ['pa_ids', 'qa_lead_ids'].some(field => Array.isArray(project[field]) && project[field].includes(personId));
}

function refreshPersonnel(pages: Record<string, unknown>, before: Row, after: Row, pm: ProjectManager) {
  const path = root + 'projects/' + after.project_id + '/personnel';
  const value = pages[path] ?? fixed[path];
  const people = arrayOf(value);
  if (!people) return;
  const previous = { id: Number(before.pm_id), name: String(before.pm_name ?? '') };
  const memberHadPmRole = (arrayOf(fixed[path]) ?? []).filter(isRow).some(person =>
    matchesPerson(person, previous) && strings(person.sources).includes('项目成员')
      && strings(person.roles).some(role => pmRoles.has(role)));
  const retained = people.filter(isRow).map<Row>(person => {
    if (!matchesPerson(person, previous)) return { ...person };
    const sources = strings(person.sources);
    const otherDuties = hasOtherResponsibility(after, previous.id);
    // A PM reassignment changes the duty owner. Existing member and output
    // relationships retain their own roles, dates and current-member state.
    const roles = strings(person.roles).filter(role => !pmRoles.has(role) || memberHadPmRole);
    return { ...person, roles, sources: sources.filter(source => source !== '职责配置' || otherDuties) };
  }).filter(person => strings(person.sources).length > 0 || person.current_member === true);
  const existing = retained.find(person => matchesPerson(person, pm));
  if (existing) {
    existing.roles = [...new Set([...strings(existing.roles), '项目经理'])];
    existing.sources = [...new Set([...strings(existing.sources), '职责配置'])];
  } else {
    retained.push({
      key: 'person:' + pm.id, employee_no: pm.employee_no ?? '', name: pm.name,
      position: pm.position ?? '', roles: ['项目经理'], sources: ['职责配置'],
      current_member: false, member_type: 'INTERNAL', external_subject_id: null,
      identity_status: null, work_types: [], first_work_date: null, last_work_date: null,
      relation_review_state: 'NORMAL',
    });
  }
  pages[path] = withItems(value, retained);
}

function quotationWithManager(quote: Row, projectId: number, pm: ProjectManager): Row {
  if (Number(quote.project_id) !== projectId) return quote;
  const source = isRow(quote.source) ? { ...quote.source, pm_id: pm.id, pm_name: pm.name } : quote.source;
  // Current project ownership is projected on every quote. Quote submission
  // identities and historical event actors remain attached to their records.
  return {
    ...quote, pm_name: pm.name,
    ...('pm_id' in quote ? { pm_id: pm.id } : {}),
    ...('source' in quote ? { source } : {}),
  };
}

/** Refresh current-owner projections inside the caller's atomic preview state. */
export function refreshProjectManagerViews(
  pages: Record<string, unknown>, before: Row, after: Row, pm: ProjectManager,
): void {
  const projectId = Number(after.project_id);
  refreshPersonnel(pages, before, after, pm);

  const listPath = root + 'quotations';
  const list = pages[listPath] ?? fixed[listPath];
  const quotes = arrayOf(list);
  if (quotes) pages[listPath] = withItems(list, quotes.map(quote => isRow(quote) ? quotationWithManager(quote, projectId, pm) : quote));

  const contextPath = root + 'projects/' + projectId + '/quotation-context';
  const context = pages[contextPath] ?? fixed[contextPath];
  if (isRow(context)) {
    pages[contextPath] = {
      ...context,
      source: isRow(context.source) ? { ...context.source, pm_id: pm.id, pm_name: pm.name } : context.source,
      latest_quote: isRow(context.latest_quote) ? quotationWithManager(context.latest_quote, projectId, pm) : context.latest_quote,
    };
  }

  for (const path of new Set([...Object.keys(fixed), ...Object.keys(pages)])) {
    if (!/^\/api\/v1\/annotation-projects\/quotations\/\d+$/.test(path)) continue;
    const quote = pages[path] ?? fixed[path];
    if (isRow(quote) && Number(quote.project_id) === projectId) pages[path] = quotationWithManager(quote, projectId, pm);
  }
}
