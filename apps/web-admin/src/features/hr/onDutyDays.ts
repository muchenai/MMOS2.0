import { businessToday } from "./trainingModalHelpers";

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** Format on-duty tenure clearly without confusing pending onboarding or future start dates with unverified data. */
export function formatOnDutyDays(
  onDutyDays: number | null | undefined,
  employmentStatus?: string | null,
  hireDate?: string | null,
): string {
  if (employmentStatus === "PENDING_ONBOARDING") {
    return "未入职";
  }
  if (onDutyDays != null) {
    return `${onDutyDays} 天`;
  }
  if (hireDate && ISO_DATE_RE.test(hireDate) && hireDate > businessToday()) {
    return "尚未到岗";
  }
  return "待核实";
}
