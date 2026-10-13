export const requirementSections = [
  { path: "/requirements", label: "全部需求", status: undefined },
  { path: "/requirements/available", label: "可承接", status: "AVAILABLE" },
  { path: "/requirements/applying", label: "承接中", status: "CLAIMING" },
  { path: "/requirements/claimed", label: "已承接", status: "CLAIMED" },
  { path: "/requirements/offline", label: "已下架", status: "OFFLINE" },
] as const;

export const requirementSection = (path: string) => requirementSections.find((section) => section.path === path);
