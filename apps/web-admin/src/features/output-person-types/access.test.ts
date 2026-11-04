import { expect, it } from 'vitest';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { canManageOutputPersonTypes, canViewOutputPersonTypes } from './access';

it.each(['LEGACY', 'GRANULAR'] as const)('requires exact operations in %s', permissions_mode => {
  const base = { ...EMPTY_CAPABILITIES, permissions_mode, can_view_projects: true, manage_all_projects: true };
  expect(canViewOutputPersonTypes(base)).toBe(false); expect(canManageOutputPersonTypes(base)).toBe(false);
  const reader = { ...base, operations: { 'annotation.view_project_output': true } };
  expect(canViewOutputPersonTypes(reader)).toBe(true); expect(canManageOutputPersonTypes(reader)).toBe(false);
  const configure = { ...base, operations: { 'annotation.configure_output_person_types': true, 'annotation.view_project_output': false } };
  expect(canViewOutputPersonTypes(configure)).toBe(true); expect(canManageOutputPersonTypes(configure)).toBe(true);
  expect(canViewOutputPersonTypes({ ...base, operations: { 'annotation.view_project_output': false, 'annotation.sync_project_output': true, 'annotation.manage_operating_sources': true } })).toBe(false);
});
