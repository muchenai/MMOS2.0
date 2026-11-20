import type { Schema } from '../projects/api';

export type ApprovalDefinition = Schema['HRApprovalDefinition'];
export type ApprovalDirectory = {
  data?: Schema['HRApprovalDefinitions'];
  error?: Error;
  reload: () => void;
};

export const HR_APPROVAL_ROOT = '/hr-approvals';
export const HR_APPROVAL_TYPES = '/hr-approvals/types';
export const LEGACY_ONBOARDING_APPROVAL = '/hr-approvals/onboarding';

export const approvalCategoryPath = (category: ApprovalDefinition['category']) => `${HR_APPROVAL_TYPES}/${category}`;

const legacyApprovalPaths = new Map([
  ['/hr-approvals/probation', approvalCategoryPath('PROBATION_CONVERSION')],
  ['/hr-approvals/transfer', approvalCategoryPath('POSITION_TRANSFER')],
  ['/hr-approvals/resignation', approvalCategoryPath('RESIGNATION')],
]);

export const canonicalApprovalPath = (path: string) => legacyApprovalPaths.get(path) ?? path;

export const isApprovalCategoryPath = (path: string) => path.startsWith(`${HR_APPROVAL_TYPES}/`);
