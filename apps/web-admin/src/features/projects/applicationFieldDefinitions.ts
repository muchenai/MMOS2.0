import { customerContactValues } from "./customerContactDefinitions";
import type { Schema } from "./api";

export const applicationRoleFields = [
  { name: "pa_ids", snapshot: "pa", label: "PA", multiple: true },
  { name: "qa_lead_ids", snapshot: "qa_lead", label: "QA 负责人", multiple: true },
  { name: "deputy_pm_id", snapshot: "deputy_pm", label: "代理 PM", multiple: false },
  { name: "mentor_pm_id", snapshot: "mentor_pm", label: "带教 PM", multiple: false },
] as const;

export const applicationBusinessNames = ["customer_id", "company_id", "customer_type", "customer_poc_ids", "customer_pm_ids", "resource_bp_ids", "task_type", "start_date", "terminal", "security_level", "pa_ids", "qa_lead_ids", "deputy_pm_id", "mentor_pm_id", "project_tag"] as const;

function roleIds(snapshot: Record<string, unknown>, role: string): number[] {
  const value = snapshot[`${role}_ids`];
  if (Array.isArray(value)) return [...new Set(value.filter((id): id is number => typeof id === "number" && Number.isSafeInteger(id) && id > 0))];
  const scalar = snapshot[`${role}_id`];
  return typeof scalar === "number" && scalar > 0 ? [scalar] : [];
}

export function rolePeople(snapshot: Record<string, unknown>, role: "pa" | "qa_lead"): Schema["ProjectRolePerson"][] {
  const people = snapshot[`${role}_people`];
  return roleIds(snapshot, role).map(id => {
    const person: unknown = Array.isArray(people) ? people.find((row: unknown) => !!row && typeof row === "object" && "id" in row && row.id === id) : undefined;
    if (person && typeof person === "object" && "name" in person && typeof person.name === "string" && "employee_no" in person && typeof person.employee_no === "string")
      return { id, name: person.name, employee_no: person.employee_no,
        status: "status" in person && typeof person.status === "string" ? person.status : null,
        employment_status: "employment_status" in person && typeof person.employment_status === "string" ? person.employment_status : null };
    return { id, name: String(snapshot[role] ?? snapshot[`${role}_name`] ?? ""), employee_no: String(snapshot[`${role}_employee_no`] ?? "") };
  });
}

export function roleDisplay(snapshot: Record<string, unknown>, role: "pa" | "qa_lead"): string {
  const people = rolePeople(snapshot, role);
  if (people.length) return people.map(person => `${person.name || "姓名未维护"}${person.employee_no ? ` · ${person.employee_no}` : ""}`).join("、");
  // An explicit empty legacy label is a deliberate clear, even when an older
  // inherited _name is still present in the independent snapshot evidence.
  const text = Object.hasOwn(snapshot, role) ? snapshot[role] : snapshot[`${role}_name`];
  return typeof text === "string" && text ? text : "—";
}

export function applicationBusinessValues(snapshot: Record<string, unknown>) {
  return { ...Object.fromEntries(applicationBusinessNames.map(name => [name, snapshot[name] ?? undefined])), ...customerContactValues(snapshot), company_id: typeof snapshot.company_id === "number" ? snapshot.company_id : null, pa_ids: roleIds(snapshot, "pa"), qa_lead_ids: roleIds(snapshot, "qa_lead") };
}

export function applicationRoleChanges(values: Record<string, unknown>, snapshot: Record<string, unknown>, isTouched: (name: typeof applicationRoleFields[number]["name"]) => boolean = () => false): Partial<Schema["ApplicationUpdate"]> {
  const changes: Partial<Schema["ApplicationUpdate"]> = {};
  for (const field of applicationRoleFields) {
    if (!Object.hasOwn(values, field.name) && !isTouched(field.name)) continue;
    if (field.multiple) {
      const next = roleIds(values, field.snapshot);
      const before = roleIds(snapshot, field.snapshot);
      if (isTouched(field.name) || next.length !== before.length || next.some(id => !before.includes(id))) changes[field.name] = next;
    } else {
      const value = values[field.name];
      const next = typeof value === "number" ? value : null;
      if (isTouched(field.name) || next !== (snapshot[field.name] ?? null)) changes[field.name] = next;
    }
  }
  return changes;
}
