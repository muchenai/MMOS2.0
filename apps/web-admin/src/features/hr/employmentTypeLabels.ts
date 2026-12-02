const employmentTypeLabels: Record<string, string> = {
  FULL_TIME: "全职",
  PART_TIME: "兼职",
  INTERN: "实习生",
  INTERNSHIP: "实习生",
  STUDENT_INTERN: "在校实习生",
  FORMER_INTERN: "往届实习生",
  REEMPLOYED: "返聘",
  REHIRED: "返聘",
  LABOR_REHIRED: "劳务返聘",
};

export function employmentTypeLabel(value?: string | null): string | null {
  const trimmed = value?.trim();
  if (!trimmed) return null;
  return employmentTypeLabels[trimmed] ?? employmentTypeLabels[trimmed.toUpperCase()] ?? trimmed;
}
