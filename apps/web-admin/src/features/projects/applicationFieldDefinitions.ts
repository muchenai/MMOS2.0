export const applicationRoleFields = [
  { name: "pa_id", snapshot: "pa", label: "PA" },
  { name: "qa_lead_id", snapshot: "qa_lead", label: "QA 负责人" },
  { name: "deputy_pm_id", snapshot: "deputy_pm", label: "代理 PM" },
  { name: "mentor_pm_id", snapshot: "mentor_pm", label: "带教 PM" },
] as const;

export const applicationBusinessNames = ["customer_id", "customer_manager", "task_type", "start_date", "terminal", "security_level", "pa_id", "qa_lead_id", "deputy_pm_id", "mentor_pm_id", "project_tag"] as const;

export function applicationBusinessValues(snapshot: Record<string, unknown>) {
  return Object.fromEntries(applicationBusinessNames.map(name => [name, snapshot[name] ?? undefined]));
}
