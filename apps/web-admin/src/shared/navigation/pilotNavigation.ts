import { createContext, useContext, useState, type Dispatch, type SetStateAction } from "react";
import type { QuoteStage } from "../../features/quotations/api";

export type PilotFilters = {
  quotations: { stage: QuoteStage; search: string; page: number };
  outputs: { search: string; source: string; syncStatus: string; projectId?: number; page: number; dates?: [string, string] };
};
export const initialPilotFilters: PilotFilters = {
  quotations: { stage: "ALL", search: "", page: 1 },
  outputs: { search: "", source: "", syncStatus: "", page: 1 },
};
export const PilotNavigationContext = createContext<{
  filters: PilotFilters;
  setFilters: Dispatch<SetStateAction<PilotFilters>>;
  quotationProject?: string;
} | null>(null);

// Exactly two bounded slots, containing UI filters only. Standalone pages retain
// ordinary component state; authenticated routes use the account-keyed provider.
export function usePilotFilters<K extends keyof PilotFilters>(key: K): [PilotFilters[K], Dispatch<SetStateAction<PilotFilters[K]>>] {
  const context = useContext(PilotNavigationContext);
  const [local, setLocal] = useState(initialPilotFilters[key]);
  if (!context) return [local, setLocal];
  return [context.filters[key], action => context.setFilters(previous => ({
    ...previous,
    [key]: typeof action === "function" ? action(previous[key]) : action,
  }))];
}
export function useProjectListReturn(projectId: number): "/quotations" | "/projects" {
  const context = useContext(PilotNavigationContext);
  return context?.quotationProject === String(projectId) ? "/quotations" : "/projects";
}
