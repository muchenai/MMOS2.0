import type { Capabilities } from '../projects/api';

export function incentiveAccess(capabilities: Capabilities) {
  return {
    configure: capabilities.operations?.['integration.manage_project_incentive_sync'] === true,
    retry: capabilities.operations?.['integration.retry_project_incentive_sync'] === true,
    link: capabilities.operations?.['annotation.link_project_incentive_plans'] === true,
  };
}

export function canOpenIncentiveSettings(capabilities: Capabilities) {
  return Object.values(incentiveAccess(capabilities)).some(Boolean);
}
