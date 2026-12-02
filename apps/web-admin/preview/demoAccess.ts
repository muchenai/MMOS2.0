import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { allFields, readFields, isRow, type Row } from './contractSamples';
import { canReassignDemoProject, demoAdminPerson } from './projectManager';

// Collect the operation names referenced by this checkout, including lazy pages.
// This profile is served by the loopback demo only; it never changes an IAM grant.
function collectOperations(directory: string, codes: Set<string>) {
  for (const file of readdirSync(directory, { withFileTypes: true })) {
    const path = join(directory, file.name);
    if (file.isDirectory()) {
      if (!['test', '__tests__', '__mocks__'].includes(file.name)) collectOperations(path, codes);
    } else if (/\.tsx?$/.test(file.name) && !file.name.includes('.test.')) {
      const source = readFileSync(path, 'utf8');
      for (const match of source.matchAll(
        /['"]((?:annotation|hr|organization|integration|iam|audit|payroll)\.[a-z][a-z0-9_]*)['"]/g,
      ))
        codes.add(match[1]);
    }
  }
}
// Use the repository's audited catalog for composed operation names (e.g. banking).
// Keep only the public catalog fields used by the web client.
const manifest = JSON.parse(
  readFileSync(resolve(__dirname, '../../../docs/permissions/2026-11-13-phase1/catalog.json'), 'utf8'),
) as { entries: Row[] };
const catalogFields = [
  'code',
  'name',
  'module',
  'object',
  'action',
  'deprecated',
  'supported_scopes',
  'integration_status',
  'finance_resource',
  'finance_field',
  'finance_action',
  'dependencies',
  'dependency_names',
  'scope_description',
  'conditions',
];
const catalog = manifest.entries.map((entry) => Object.fromEntries(catalogFields.map((k) => [k, entry[k]])));
const codes = new Set(
  catalog
    .filter((entry) => !entry.deprecated && entry.integration_status === 'integrated')
    .map((entry) => String(entry.code)),
);
collectOperations(resolve(__dirname, '../src'), codes);
export const previewPermissions = [...codes].sort();
const flags = Object.fromEntries(previewPermissions.map((code) => [code, true]));
const role = {
  id: 1,
  name: '本地演示管理员',
  description: '本机虚拟数据的完整业务权限',
  version: 1,
  is_active: true,
  permission_codes: previewPermissions,
};
export const demoAuthorization = {
  notice: '本地演示权限配置',
  revision: 1,
  catalog,
  roles: [role],
  people: [
    { id: demoAdminPerson.id, name: demoAdminPerson.name, employee_no: demoAdminPerson.employee_no, status: 'ACTIVE', department_id: 2, parent_id: null },
  ],
  bindings: [
    {
      id: 1,
      kind: 'binding',
      name: role.name,
      person_id: demoAdminPerson.id,
      role_id: role.id,
      target_type: 'person',
      effect: 'allow',
      is_active: true,
      is_legacy_source: false,
      reason: role.description,
      scopes: [],
      person_ids: [demoAdminPerson.id],
    },
  ],
  departments: [],
  positions: [],
  exceptions: [],
  events: [],
  legacy: [],
};
const costPermissions = [
  'view_position_costs',
  'view_current_position_cost_summary',
  'create_position_costs',
  'change_position_costs',
  'delete_position_costs',
  'import_position_costs',
];
function grant(value: unknown, capability: boolean): unknown {
  if (Array.isArray(value)) return value.map((v) => grant(v, capability));
  if (!isRow(value)) return value;
  const result: Row = {};
  for (const [key, child] of Object.entries(value)) {
    if (key === 'field_access') result[key] = { ...(isRow(child) ? child : {}), ...allFields };
    else if (key === 'finance_fields') result[key] = readFields;
    else if (key === 'amount_permissions' && isRow(child))
      result[key] = Object.fromEntries(Object.keys(child).map((k) => [k, true]));
    else if (
      typeof child === 'boolean' &&
      (/^(can_view|can_read|can_export|can_manage_|can_configure_|can_sync_permission|has_.*permission|permitted$)/.test(
        key,
      ) ||
        (capability && /^(can_|manage_|view_|edit_|create_|change_|import_|delete_|finance_access$)/.test(key)))
    )
      result[key] = true;
    else result[key] = grant(child, capability);
  }
  return result;
}
export function previewAccess(path: string, value: unknown) {
  const data = grant(value, path.endsWith('/capabilities'));
  if (!isRow(data)) return data;
  if (/^\/api\/v1\/annotation-projects\/projects\/\d+$/.test(path))
    data.can_reassign = canReassignDemoProject(data);
  if (path === '/api/v1/annotation-projects/projects' && Array.isArray(data.items))
    for (const project of data.items) {
      if (isRow(project)) project.can_reassign = canReassignDemoProject(project);
    }
  if (path === '/api/v1/annotation-projects/capabilities') {
    data.person_id = demoAdminPerson.id;
    data.operations = { ...(isRow(data.operations) ? data.operations : {}), ...flags };
    data.position_costs = Object.fromEntries(costPermissions.map((k) => [k, true]));
    data.contracts = {
      ...(isRow(data.contracts) ? data.contracts : {}),
      view: true,
      configure: true,
      delete: true,
      sync: true,
      retry: true,
      history: true,
    };
  }
  if (path === '/api/v1/iam/authorization/people/' + demoAdminPerson.id) {
    Object.assign(data, {
      person_id: demoAdminPerson.id,
      name: demoAdminPerson.name,
      login_ready: true,
      status: 'ACTIVE',
      is_superuser: true,
      notice: '本地演示角色',
      operations: previewPermissions.map((permission_code) => ({
        permission_code,
        effective_scope: 'all',
        allows: [],
        denies: [],
      })),
    });
  }
  if (path === '/api/v1/iam/session' && isRow(data.user)) {
    data.user = {
      ...data.user,
      display_name: demoAdminPerson.name,
      employee_no: demoAdminPerson.employee_no,
      permissions: [
        ...new Set([
          ...(Array.isArray(data.user.permissions) ? data.user.permissions : []),
          ...previewPermissions,
        ]),
      ],
    };
  }
  return data;
}
