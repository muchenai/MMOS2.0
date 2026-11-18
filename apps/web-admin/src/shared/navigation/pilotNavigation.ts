import { createContext, useContext, useState, type Dispatch, type SetStateAction } from "react";
import type { QuoteStage } from "../../features/quotations/api";
import type { Schema } from "../../features/projects/api";
import type { ApprovalQuery } from "../../features/hr/api";

export type HrFilterSlot = "hrProbation" | "hrTransfer" | "hrResignation";
export type QuotationReturnContext = { projectId: string; path: string; projectList?: "/projects" | "/acceptances" | "/quotations" };
type HrFilters = Pick<ApprovalQuery, "q" | "offset" | "limit" | "feishu_status" | "erp_status" | "received_from" | "received_to">;

export type PilotFilters = {
  projectSearch: string;
  applications: { stage: string; search: string };
  quotations: { stage: QuoteStage; search: string; page: number };
  outputs: { search: string; source: string; syncStatus: string; projectId?: number; page: number; dates?: [string, string] };
  acceptances: { search: string; projectId?: number; status?: Schema["AcceptanceStatus"]; stage: "ALL" | "REVIEW" | "CHANGES" | "ACCEPTED"; page: number };
  hrProbation: HrFilters;
  hrTransfer: HrFilters;
  hrResignation: HrFilters;
};
export const initialPilotFilters: PilotFilters = {
  projectSearch: "",
  applications: { stage: "available", search: "" },
  quotations: { stage: "ALL", search: "", page: 1 },
  outputs: { search: "", source: "", syncStatus: "", page: 1 },
  acceptances: { search: "", stage: "ALL", page: 1 },
  hrProbation: { q: "", offset: 0, limit: 20 },
  hrTransfer: { q: "", offset: 0, limit: 20 },
  hrResignation: { q: "", offset: 0, limit: 20 },
};
export const PilotNavigationContext = createContext<{
  filters: PilotFilters;
  setFilters: Dispatch<SetStateAction<PilotFilters>>;
  quotationProject?: string;
  quotationReturn?: QuotationReturnContext;
  acceptanceProject?: string;
} | null>(null);

// Bounded slots, containing UI filters only. Standalone pages retain
// ordinary component state; authenticated routes use the account-keyed provider.
export function usePilotFilters<K extends keyof PilotFilters>(key: K, remember = true): [PilotFilters[K], Dispatch<SetStateAction<PilotFilters[K]>>] {
  const context = useContext(PilotNavigationContext);
  const [local, setLocal] = useState(initialPilotFilters[key]);
  if (!context || !remember) return [local, setLocal];
  return [context.filters[key], action => context.setFilters(previous => ({
    ...previous,
    [key]: typeof action === "function" ? action(previous[key]) : action,
  }))];
}
export function useProjectListReturn(projectId: number): "/quotations" | "/acceptances" | "/projects" {
  const context = useContext(PilotNavigationContext);
  return context?.quotationProject === String(projectId) ? "/quotations" : context?.acceptanceProject === String(projectId) ? "/acceptances" : "/projects";
}

export function useQuotationReturn(projectId: number): string {
  const context = useContext(PilotNavigationContext);
  return context?.quotationReturn?.projectId === String(projectId) ? context.quotationReturn.path : "/quotations";
}
