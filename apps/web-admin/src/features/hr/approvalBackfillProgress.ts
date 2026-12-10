import type { Schema } from "../projects/api";

export type BackfillApprovalType = NonNullable<
  NonNullable<Schema["AttendanceApprovalBackfillIn"]["approval_types"]>[number]
>;

export function formatBackfillProgressText(
  state: string | null | undefined,
  progress?: Schema["ApprovalHistoryProgress"] | null,
  pendingReads?: number,
): string {
  const isReading = state === "READING" || (pendingReads ?? 0) > 0;
  if (isReading) {
    const discovered = progress?.discovered_count ?? 0;
    const completed = progress?.completed_count ?? 0;
    const remaining = Math.max(progress?.pending_count ?? 0, pendingReads ?? 0);
    const failed = progress?.failed_count ?? 0;
    if (discovered > 0) {
      return `正在补读历史审批：已读取 ${completed} / 共发现 ${discovered} 条，剩余 ${remaining} 条${failed > 0 ? `（失败 ${failed} 条）` : ""}`;
    }
    return "正在补读历史审批：后台正在按 7 天窗口从飞书拉取记录…";
  }
  if (state === "FAILED") {
    return "历史审批补读失败，当前结果尚未完整";
  }
  return "历史审批尚未补读，当前显示已取得的记录";
}
