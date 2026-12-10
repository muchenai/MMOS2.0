import type { CandidateDetail } from "./api";
import type { TrainingRecord } from "./candidateSourceLabels";
import { projectTrainingApi } from "./projectTrainingApi";
import { useMutation } from "../projects/useResource";

const CN_DAYS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"] as const;

export function dayLabel(day: number): string {
  return day >= 1 && day <= CN_DAYS.length ? `第${CN_DAYS[day - 1]}天` : `第 ${day} 天`;
}

export function businessToday(): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const byType = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return `${byType.year}-${byType.month}-${byType.day}`;
}

export function resolveActiveProjectTrainingDay(
  training: NonNullable<CandidateDetail["project_training"]>,
): number {
  const today = businessToday();
  const dates = training.schedule_dates ?? [];
  const todayIndex = dates.findIndex((date) => date === today);
  if (todayIndex >= 0 && todayIndex < training.locked_days) {
    return todayIndex + 1;
  }
  let latestElapsed = -1;
  for (let i = 0; i < Math.min(dates.length, training.locked_days); i += 1) {
    const date = dates[i];
    if (date && date <= today) {
      latestElapsed = i;
    }
  }
  return latestElapsed >= 0 ? latestElapsed + 1 : 0;
}

export function useProjectTrainingAssessment(
  candidateId: number,
  expectedVersion: number | undefined,
  saved: () => void,
) {
  const mutation = useMutation();
  const submit = (
    outcome: "passed" | "eliminated",
    days?: number,
    assessedDay?: number,
    onDone?: () => void,
  ) => {
    if (expectedVersion === undefined) return;
    void mutation.run(
      () =>
        projectTrainingApi.assess(candidateId, {
          outcome,
          expected_version: expectedVersion,
          subsidy_days: days === undefined ? undefined : String(days),
          ...(assessedDay !== undefined && assessedDay > 0 ? { day: assessedDay } : {}),
        }),
      () => {
        onDone?.();
        saved();
      },
    );
  };
  return { mutation, submit };
}

export type LegacyTrainingDay = 1 | 2 | 3;

export const LEGACY_DAY_NAMES: Record<LegacyTrainingDay, string> = {
  1: "一",
  2: "二",
  3: "三",
};

export function isValidLegacySubsidyInput(input: string): boolean {
  return /^(?:[012](?:\.\d)?|3(?:\.0)?)$/.test(input.trim());
}

export function resolveLegacyPendingDay(row: TrainingRecord): {
  day?: LegacyTrainingDay;
  canEliminate: boolean;
} {
  const terminalLocked =
    row.day_three_outcome === "passed" || row.day_three_outcome === "eliminated";
  if (!row.can_edit || terminalLocked) {
    return { canEliminate: false };
  }
  const dayOne = row.day_one_outcome ?? "pending";
  const dayTwoOwn =
    ("day_two_own_outcome" in row && row.day_two_own_outcome !== undefined
      ? row.day_two_own_outcome
      : row.day_two_outcome) ?? "pending";
  const dayThree = row.day_three_outcome ?? "pending";

  if (dayOne === "pending" && !row.day_one_passed) {
    return { day: 1, canEliminate: row.can_eliminate_first_day !== false };
  }
  if (
    (row.day_one_passed || dayOne === "passed") &&
    dayTwoOwn === "pending" &&
    dayThree === "pending"
  ) {
    return { day: 2, canEliminate: true };
  }
  if (
    dayThree === "pending" &&
    dayOne !== "eliminated" &&
    dayTwoOwn !== "passed" &&
    dayTwoOwn !== "eliminated" &&
    !row.has_onboarding &&
    !row.onboarding_id
  ) {
    return { day: 3, canEliminate: true };
  }
  return { canEliminate: false };
}
