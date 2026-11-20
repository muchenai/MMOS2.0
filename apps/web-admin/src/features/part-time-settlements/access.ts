import type { Capabilities } from '../projects/api';
import { canViewFinanceApprovals, canReadFinanceApprovals } from '../finance-approvals/access';
export const canViewSettlements = (caps: Capabilities) => caps.operations?.['annotation.view_part_time_settlements_all'] === true || (canViewFinanceApprovals(caps) && caps.finance_fields?.finance_approval?.approval_type?.read === 'full');
export const canRefreshSettlements = canReadFinanceApprovals;
export const canLinkPeople = (caps: Capabilities) => canViewFinanceApprovals(caps) && caps.operations?.['annotation.link_part_time_settlement_person'] === true;
export const canRevealIdentity = (caps: Capabilities) => caps.operations?.['annotation.reveal_part_time_identity'] === true;
