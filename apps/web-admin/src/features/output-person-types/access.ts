import type { Capabilities } from '../projects/api';

export function canManageOutputPersonTypes(capabilities: Capabilities) {
  return capabilities.operations?.['annotation.configure_output_person_types'] === true;
}
export function canViewOutputPersonTypes(capabilities: Capabilities) {
  return canManageOutputPersonTypes(capabilities) || capabilities.operations?.['annotation.view_project_output'] === true;
}
