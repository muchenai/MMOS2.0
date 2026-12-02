import { api, type Schema } from "./api";
import { enumLabel } from "../../shared/presentation/enumPresentation";

const choiceFields = ["customer_id", "pm_id", "project_status"] as const;
type ChoiceField = typeof choiceFields[number];
type Trial = Schema["TrialListItem"];
type TrialQuery = Parameters<typeof api.trials>[0];

// These values are numeric IDs or enum codes. Old single-value session filters also work.
export function selectedTrialValues(value?: string) {
  return value ? value.split(",") : [];
}

export function hasMultipleTrialValues(filters: Record<string, string>) {
  return choiceFields.some(key => selectedTrialValues(filters[key]).length > 1);
}

export function trialFilterText(key: string, value: string) {
  const values = selectedTrialValues(value);
  if (key === "customer_id" || key === "pm_id") return `已选 ${values.length} 项`;
  if (key === "project_status") return "：" + values.map(status => enumLabel("project", status)).join("、");
  return "：" + value;
}

async function collectMatches(query: TrialQuery, field: ChoiceField, values: string[], signal: AbortSignal) {
  const matches = new Map<number, Trial>();
  for (const value of values) {
    let offset = 0;
    while (true) {
      signal.throwIfAborted();
      const page = await api.trials({ ...query, [field]: value, limit: 100, offset }, signal);
      for (const trial of page.items) matches.set(trial.trial_id, trial);
      offset += page.items.length;
      if (!page.items.length || offset >= page.count) break;
    }
  }
  return matches;
}

export async function loadTrialList(query: TrialQuery, signal: AbortSignal) {
  const common = { ...query };
  const groups: { field: ChoiceField; values: string[] }[] = [];
  for (const field of choiceFields) {
    const values = selectedTrialValues(query[field]);
    if (values.length > 1) {
      groups.push({ field, values });
      delete common[field];
    }
  }
  const [first, ...remaining] = groups;
  if (!first) return api.trials(query, signal);

  // Customer and PM IDs are absent from trial rows. Ask the scoped endpoint for
  // each selected value and intersect by trial ID, without a Cartesian product.
  const matching = await collectMatches(common, first.field, first.values, signal);
  for (const { field, values } of remaining) {
    if (!matching.size) break;
    if (field === "project_status") {
      for (const [id, trial] of matching) if (!values.includes(trial.project_status)) matching.delete(id);
    } else {
      const group = await collectMatches(common, field, values, signal);
      for (const id of matching.keys()) if (!group.has(id)) matching.delete(id);
    }
  }
  const items = [...matching.values()].sort((a, b) => b.trial_id - a.trial_id);
  return { count: items.length, items };
}
