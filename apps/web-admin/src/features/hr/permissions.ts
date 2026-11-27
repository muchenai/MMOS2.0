import type { Capabilities } from '../projects/api';
import { canOperate } from '../projects/permissions';

export const canReadApprovals = (caps: Capabilities) => caps.permissions_mode === 'GRANULAR' && canOperate(caps, 'hr.view_people') && canOperate(caps, 'integration.view_approval_events');
export const canReadChanges = (caps: Capabilities) => caps.permissions_mode === 'GRANULAR' && canOperate(caps, 'hr.view_people') && canOperate(caps, 'hr.view_assignment_history');

export const canReadPersonDetail = (caps: Capabilities) => caps.permissions_mode === 'GRANULAR' && canOperate(caps, 'hr.view_people');

export const canOpenRenewalManagement = (caps: Capabilities) =>
  canOperate(caps, 'hr.view_employmentcontract') && canOperate(caps, 'hr.change_employmentcontract');

export const canReleasePastChange = (caps: Capabilities, changeType: string) =>
  caps.permissions_mode === 'GRANULAR' &&
  canOperate(caps, changeType === 'RESIGNATION' ? 'hr.set_person_status' : 'hr.change_primary_assignment');
