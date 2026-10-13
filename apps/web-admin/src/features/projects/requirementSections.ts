export const requirementSections = [
  { path: "/requirements", label: "全部需求", status: undefined },
  { path: "/requirements/available", label: "可申请需求", status: "AVAILABLE" },
  { path: "/requirements/applying", label: "申请中的需求", status: "CLAIMING" },
  { path: "/requirements/claimed", label: "已承接需求", status: "CLAIMED" },
  { path: "/requirements/offline", label: "已下架的需求", status: "OFFLINE" },
] as const;

export const requirementSection = (path: string) => requirementSections.find((section) => section.path === path);
