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

// 审批记录里的 approval_type 与目录 category 不是同一套枚举：
// 请假、加班在记录侧是 LEAVE / OVERTIME，在目录侧是 LEAVE_REQUEST / OVERTIME_REQUEST。
const categoryAlias = { LEAVE: 'LEAVE_REQUEST', OVERTIME: 'OVERTIME_REQUEST' } as const;
export const approvalCategoryPath = (
  category: ApprovalDefinition['category'] | keyof typeof categoryAlias,
) => `${HR_APPROVAL_TYPES}/${(categoryAlias as Record<string, string>)[category] ?? category}`;

const legacyApprovalPaths = new Map([
  ['/hr-approvals/probation', approvalCategoryPath('PROBATION_CONVERSION')],
  ['/hr-approvals/transfer', approvalCategoryPath('POSITION_TRANSFER')],
  ['/hr-approvals/resignation', approvalCategoryPath('RESIGNATION')],
]);

export const canonicalApprovalPath = (path: string) => legacyApprovalPaths.get(path) ?? path;

export const isApprovalCategoryPath = (path: string) => path.startsWith(`${HR_APPROVAL_TYPES}/`);

const RETURN_PATH_KEY = 'mmos:hr-approval-return-path';
let rememberedReturnPath: string | null = null;

export function rememberApprovalReturnPath(path: string) {
  const canonical = canonicalApprovalPath(path);
  if (!isApprovalCategoryPath(canonical)) return;
  rememberedReturnPath = canonical;
  try {
    window.sessionStorage.setItem(RETURN_PATH_KEY, canonical);
  } catch {
    // 忽略无痕/受限环境下的存储异常
  }
}

export function lastApprovalReturnPath(): string | null {
  if (rememberedReturnPath && isApprovalCategoryPath(rememberedReturnPath)) {
    return rememberedReturnPath;
  }
  try {
    const stored = window.sessionStorage.getItem(RETURN_PATH_KEY);
    if (stored && isApprovalCategoryPath(stored)) {
      rememberedReturnPath = stored;
      return stored;
    }
  } catch {
    // ignore
  }
  return null;
}

export function clearApprovalReturnPath() {
  rememberedReturnPath = null;
  try {
    window.sessionStorage.removeItem(RETURN_PATH_KEY);
  } catch {
    // ignore
  }
}
