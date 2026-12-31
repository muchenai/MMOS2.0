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

const DETAIL_TITLES: Record<string, string> = {
  OUTING_REQUEST: '外出详情',
  PERSONAL_INFO_CHANGE: '个人信息变更详情',
  BUSINESS_TRIP: '出差详情',
  SALARY_ADJUSTMENT: '薪资变动详情',
  POSITION_TRANSFER: '岗位变动详情',
  PROBATION_CONVERSION: '转正详情',
  REMOTE_WORK: '居家办公详情',
  RESIGNATION: '离职详情',
  LEAVE: '请假详情',
  LEAVE_REQUEST: '请假详情',
  OVERTIME: '加班详情',
  OVERTIME_REQUEST: '加班详情',
};

export function approvalDetailTitle(typeOrPath?: string | null): string {
  if (!typeOrPath) return '人事审批详情';
  const key = typeOrPath.startsWith(`${HR_APPROVAL_TYPES}/`)
    ? typeOrPath.slice(HR_APPROVAL_TYPES.length + 1)
    : typeOrPath;
  return DETAIL_TITLES[key] ?? '人事审批详情';
}

export function hasApprovalCategoryPage(typeOrCategory?: string | null): boolean {
  if (!typeOrCategory) return false;
  const resolved = (categoryAlias as Record<string, string>)[typeOrCategory] ?? typeOrCategory;
  return resolved in DETAIL_TITLES && !(resolved in categoryAlias);
}

export const APPROVAL_RETURN_PATH_CHANGED_EVENT = 'mmos:hr-approval-return-path-changed';

export const APPROVAL_DIRECTORY_CACHE_PREFIX = 'mmos.hr-approval-directory.v1.';

function isValidApprovalDefinition(item: unknown): item is ApprovalDefinition {
  if (!item || typeof item !== 'object') return false;
  const candidate = item as Partial<ApprovalDefinition>;
  return (
    typeof candidate.category === 'string' &&
    typeof candidate.name === 'string' &&
    typeof candidate.route === 'string'
  );
}

export function readCachedApprovalDirectory(
  userId: number,
): Schema['HRApprovalDefinitions'] | undefined {
  try {
    if (typeof window === 'undefined') return undefined;
    const raw = window.sessionStorage.getItem(`${APPROVAL_DIRECTORY_CACHE_PREFIX}${userId}`);
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as Partial<Schema['HRApprovalDefinitions']>;
    if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.items)) return undefined;
    if (!parsed.items.every(isValidApprovalDefinition)) return undefined;
    return parsed as Schema['HRApprovalDefinitions'];
  } catch {
    return undefined;
  }
}

export function writeCachedApprovalDirectory(
  userId: number,
  data: Schema['HRApprovalDefinitions'],
): void {
  try {
    if (typeof window === 'undefined') return;
    const ownKey = `${APPROVAL_DIRECTORY_CACHE_PREFIX}${userId}`;
    const staleKeys: string[] = [];
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const key = window.sessionStorage.key(i);
      if (key && key.startsWith(APPROVAL_DIRECTORY_CACHE_PREFIX) && key !== ownKey) {
        staleKeys.push(key);
      }
    }
    for (const key of staleKeys) window.sessionStorage.removeItem(key);
    window.sessionStorage.setItem(ownKey, JSON.stringify(data));
  } catch {
    // 忽略无痕/受限环境下的存储异常
  }
}

export function clearCachedApprovalDirectory(userId?: number): void {
  try {
    if (typeof window === 'undefined') return;
    if (userId !== undefined) {
      window.sessionStorage.removeItem(`${APPROVAL_DIRECTORY_CACHE_PREFIX}${userId}`);
      return;
    }
    const keys: string[] = [];
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const key = window.sessionStorage.key(i);
      if (key && key.startsWith(APPROVAL_DIRECTORY_CACHE_PREFIX)) keys.push(key);
    }
    for (const key of keys) window.sessionStorage.removeItem(key);
  } catch {
    // ignore
  }
}

const RETURN_PATH_KEY = 'mmos:hr-approval-return-path';
let rememberedReturnPath: string | null = null;
let activeDetailContext: { instanceCode: string; path: string | null } | null = null;

function notifyReturnPathChanged() {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(APPROVAL_RETURN_PATH_CHANGED_EVENT));
  }
}

export function setActiveApprovalDetailContext(instanceCode: string, approvalType?: string | null) {
  const nextPath =
    approvalType && hasApprovalCategoryPage(approvalType)
      ? approvalCategoryPath(approvalType as ApprovalDefinition['category'] | keyof typeof categoryAlias)
      : null;
  const changed =
    activeDetailContext?.instanceCode !== instanceCode || activeDetailContext?.path !== nextPath;
  activeDetailContext = { instanceCode, path: nextPath };
  if (changed) notifyReturnPathChanged();
}

export function clearActiveApprovalDetailContext(instanceCode?: string) {
  if (!activeDetailContext) return;
  if (instanceCode && activeDetailContext.instanceCode !== instanceCode) return;
  activeDetailContext = null;
  notifyReturnPathChanged();
}

export function activeApprovalDetailPath(instanceCode: string): string | null {
  if (!activeDetailContext || activeDetailContext.instanceCode !== instanceCode) return null;
  return activeDetailContext.path;
}

export function rememberApprovalReturnPath(path: string) {
  const canonical = canonicalApprovalPath(path);
  if (!isApprovalCategoryPath(canonical)) return;
  const changed = rememberedReturnPath !== canonical;
  rememberedReturnPath = canonical;
  try {
    window.sessionStorage.setItem(RETURN_PATH_KEY, canonical);
  } catch {
    // 忽略无痕/受限环境下的存储异常
  }
  if (changed) notifyReturnPathChanged();
}

export function lastApprovalReturnPath(): string | null {
  try {
    const stored = window.sessionStorage.getItem(RETURN_PATH_KEY);
    if (stored && isApprovalCategoryPath(stored)) {
      rememberedReturnPath = stored;
      return stored;
    }
    // sessionStorage 可用但已清空（如退出或切换账号后）时，同步清空内存缓存，防止串号
    if (stored === null) {
      rememberedReturnPath = null;
      return null;
    }
  } catch {
    // 无痕或受限环境退回内存值
  }
  if (rememberedReturnPath && isApprovalCategoryPath(rememberedReturnPath)) {
    return rememberedReturnPath;
  }
  return null;
}

export function clearApprovalReturnPath() {
  const changed = rememberedReturnPath !== null || activeDetailContext !== null;
  rememberedReturnPath = null;
  activeDetailContext = null;
  try {
    window.sessionStorage.removeItem(RETURN_PATH_KEY);
  } catch {
    // ignore
  }
  if (changed) notifyReturnPathChanged();
}
