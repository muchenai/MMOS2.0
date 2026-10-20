import type { ApprovalQuery } from './api';

type ApprovalType = NonNullable<ApprovalQuery['approval_type']>;
export type ApprovalSection = { path: string; label: string; approvalType?: ApprovalType };

export const approvalSections: readonly ApprovalSection[] = [
  { path: '/hr-approvals/onboarding', label: '入职' },
  { path: '/hr-approvals/probation', label: '转正', approvalType: 'PROBATION_CONVERSION' },
  { path: '/hr-approvals/transfer', label: '调岗', approvalType: 'POSITION_TRANSFER' },
  { path: '/hr-approvals/resignation', label: '离职', approvalType: 'RESIGNATION' },
];

export const approvalSection = (path: string) =>
  path === '/hr-approvals' ? approvalSections[0] : approvalSections.find(section => section.path === path);

export const approvalSectionForType = (type: ApprovalType) =>
  approvalSections.find(section => section.approvalType === type);
