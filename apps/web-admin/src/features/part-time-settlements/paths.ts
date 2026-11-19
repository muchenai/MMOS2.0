import { financeApprovalSectionPath } from '../finance-approvals/presentation';

export const projectPaymentPath = financeApprovalSectionPath('PROJECT_PAYMENT');
export const projectPaymentRecordPath = (id: number) => `${projectPaymentPath}/records/${id}`;

export function legacyProjectPaymentPath(path: string): string | undefined {
  const match = /^\/finance\/part-time-settlements(?:\/([1-9]\d*))?$/.exec(path);
  if (!match) return undefined;
  if (!match[1]) return projectPaymentPath;
  const id = Number(match[1]);
  return Number.isSafeInteger(id) ? projectPaymentRecordPath(id) : undefined;
}
