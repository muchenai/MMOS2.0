const employmentTypeLabels: Record<string, string> = {
  FULL_TIME: "全职",
  FULLTIME: "全职",
  PART_TIME: "兼职",
  PART_TIME_LABOR: "兼职劳务",
  INTERN: "实习生",
  INTERNSHIP: "实习生",
  STUDENT_INTERN: "在校实习生",
  FORMER_INTERN: "往届实习生",
  REEMPLOYED: "返聘",
  REHIRED: "返聘",
  LABOR_REHIRED: "劳务返聘",
  CONTRACTOR: "外包/劳务",
  LABOR: "外包/劳务",
  OUTSOURCED: "外包",
  DISPATCH: "劳务派遣",
};

export const onboardingEmploymentTypeOptions = [
  { value: "FULL_TIME", label: "全职" },
  { value: "STUDENT_INTERN", label: "在校实习生" },
  { value: "FORMER_INTERN", label: "往届实习生" },
  { value: "PART_TIME_LABOR", label: "兼职劳务" },
  { value: "REEMPLOYED", label: "返聘" },
  { value: "CONTRACTOR", label: "外包/劳务" },
];

export function onboardingContractTypePreview(value?: string | null): string {
  const normalized = value?.trim().toUpperCase();
  if (!normalized) return "未确认（暂不自动发起法大大合同）";
  if (
    normalized === "FULL_TIME" ||
    normalized === "FULLTIME" ||
    normalized === "全职" ||
    normalized === "全职员工" ||
    normalized === "实习转全职"
  ) {
    return "劳动合同";
  }
  if (normalized === "STUDENT_INTERN" || normalized === "在校实习生") {
    return "实习生协议";
  }
  if (
    normalized === "FORMER_INTERN" ||
    normalized === "往届实习生" ||
    normalized === "PART_TIME_LABOR" ||
    normalized === "PART_TIME" ||
    normalized === "兼职劳务" ||
    normalized === "兼职"
  ) {
    return "兼职劳务合同";
  }
  if (
    normalized === "REEMPLOYED" ||
    normalized === "REHIRED" ||
    normalized === "LABOR_REHIRED" ||
    normalized === "CONTRACTOR" ||
    normalized === "返聘" ||
    normalized === "劳务返聘" ||
    normalized === "外包/劳务" ||
    normalized === "劳务"
  ) {
    return "劳务协议";
  }
  if (normalized === "INTERN" || normalized === "INTERNSHIP" || normalized === "实习" || normalized === "实习生") {
    return "待区分在校/往届实习生（暂不自动发起合同）";
  }
  return "待核对（暂不自动发起合同）";
}

export function employmentTypeLabel(value?: string | null): string | null {
  const trimmed = value?.trim();
  if (!trimmed) return null;
  return employmentTypeLabels[trimmed] ?? employmentTypeLabels[trimmed.toUpperCase()] ?? trimmed;
}
