import { createContext, useContext, useState, type Dispatch, type SetStateAction } from "react";
import type { QuoteStage } from "../../features/quotations/api";
import type { Schema } from "../../features/projects/api";
import type { ApprovalQuery } from "../../features/hr/api";
import type { AccountPageStore } from "./pageStateStore";

export type HrFilterSlot = "hrProbation" | "hrTransfer" | "hrResignation";
export type QuotationReturnContext = {
  projectId: string;
  path: string;
  projectList?: "/projects" | "/acceptances" | "/quotations";
};
export type ReturnOrigin = {
  path: string;
  pathname: string;
};
type HrFilters = Pick<
  ApprovalQuery,
  "q" | "offset" | "limit" | "feishu_status" | "erp_status" | "received_from" | "received_to"
>;

export type PilotFilters = {
  projectSearch: string;
  applications: { stage: string; search: string };
  quotations: { stage: QuoteStage; search: string; page: number };
  outputs: {
    search: string;
    source: string;
    syncStatus: string;
    projectId?: number;
    page: number;
    dates?: [string, string];
  };
  acceptances: {
    pageSize?: number;
    search: string;
    status?: Schema["AcceptanceStatus"];
    stage: "ALL" | "REVIEW" | "CHANGES" | "ACCEPTED";
    page: number;
  };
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

export const PILOT_FILTER_KEYS = Object.keys(initialPilotFilters) as (keyof PilotFilters)[];

export function sanitizeLocalPath(value: string): ReturnOrigin | undefined {
  if (
    !value ||
    !value.startsWith("/") ||
    value.startsWith("//") ||
    value.length > 4096 ||
    Array.from(value).some((char) => {
      const code = char.charCodeAt(0);
      return code <= 32 || code === 127 || code === 92;
    })
  ) {
    return undefined;
  }
  try {
    const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost";
    const url = new URL(value, origin);
    if (url.origin !== origin) return undefined;
    const pathname = url.pathname.replace(/\/$/, "") || "/";
    return { path: pathname + url.search, pathname };
  } catch {
    return undefined;
  }
}

const LEGACY_HR_APPROVAL_SEGMENTS = new Set(["types", "onboarding", "probation", "transfer", "resignation"]);

export function detailScopeKey(pathname: string): string | null {
  const normalized = pathname.replace(/\/$/, "") || "/";
  const project = /^\/projects\/([1-9]\d*)(?:\/.*)?$/.exec(normalized);
  if (project) return `project:${project[1]}`;
  const quotation = /^\/quotations\/([1-9]\d*)(?:\/.*)?$/.exec(normalized);
  if (quotation) return `quotation:${quotation[1]}`;
  const requirement = /^\/requirements\/([1-9]\d*)$/.exec(normalized);
  if (requirement) return `requirement:${requirement[1]}`;
  const application = /^\/applications\/([1-9]\d*)$/.exec(normalized);
  if (application) return `application:${application[1]}`;
  const subprojectParent = /^\/applications\/subprojects\/new\/parent\/([1-9]\d*)$/.exec(normalized);
  if (subprojectParent) return `subproject-parent:${subprojectParent[1]}`;
  const trial = /^\/trials\/([1-9]\d*)$/.exec(normalized);
  if (trial) return `trial:${trial[1]}`;
  const person = /^\/people\/([1-9]\d*)$/.exec(normalized);
  if (person) return `person:${person[1]}`;
  const externalPerson = /^\/external-people\/([1-9]\d*)$/.exec(normalized);
  if (externalPerson) return `external-person:${externalPerson[1]}`;
  const candidate = /^\/hr\/candidates\/([1-9]\d*)$/.exec(normalized);
  if (candidate) return `candidate:${candidate[1]}`;
  const onboarding = /^\/hr\/onboarding\/([1-9]\d*)$/.exec(normalized);
  if (onboarding) return `onboarding:${onboarding[1]}`;
  const hrApproval = /^\/hr-approvals\/([^/]+)$/.exec(normalized);
  if (hrApproval && !LEGACY_HR_APPROVAL_SEGMENTS.has(hrApproval[1])) {
    return `hr-approval:${hrApproval[1]}`;
  }
  const change = /^\/personnel-changes\/([1-9]\d*)$/.exec(normalized);
  if (change) return `personnel-change:${change[1]}`;
  const recruitment = /^\/recruitment-requests\/([1-9]\d*)$/.exec(normalized);
  if (recruitment) return `recruitment:${recruitment[1]}`;
  const outputProject = /^\/outputs\/projects\/([1-9]\d*)(?:\/people\/.+)?$/.exec(normalized);
  if (outputProject) return `output-project:${outputProject[1]}`;
  const outputJob = /^\/outputs\/jobs\/([1-9]\d*)$/.exec(normalized);
  if (outputJob) return `output-job:${outputJob[1]}`;
  const weeklyReport = /^\/workbench\/reports\/([1-9]\d*)$/.exec(normalized);
  if (weeklyReport) return `weekly-report:${weeklyReport[1]}`;
  const weeklyPreview = /^\/workbench\/projects\/([1-9]\d*)\/weeks\/(\d{4}-\d{2}-\d{2})$/.exec(normalized);
  if (weeklyPreview) return `weekly-preview:${weeklyPreview[1]}:${weeklyPreview[2]}`;
  const todo = /^\/todos\/([1-9]\d*)$/.exec(normalized);
  if (todo) return `todo:${todo[1]}`;
  return null;
}

export const PilotNavigationContext = createContext<{
  filters: PilotFilters;
  setFilters: Dispatch<SetStateAction<PilotFilters>>;
  store: AccountPageStore;
  origins: Record<string, ReturnOrigin>;
  quotationProject?: string;
  quotationReturn?: QuotationReturnContext;
  acceptanceProject?: string;
} | null>(null);

// Bounded slots, containing UI filters only. Standalone pages retain
// ordinary component state; authenticated routes use the account-keyed provider.
export function usePilotFilters<K extends keyof PilotFilters>(
  key: K,
  remember = true,
): [PilotFilters[K], Dispatch<SetStateAction<PilotFilters[K]>>] {
  const context = useContext(PilotNavigationContext);
  const [local, setLocal] = useState(initialPilotFilters[key]);
  if (!context || !remember) return [local, setLocal];
  return [
    context.filters[key],
    (action) =>
      context.setFilters((previous) => {
        const nextValue =
          typeof action === "function"
            ? (action as (prev: PilotFilters[K]) => PilotFilters[K])(previous[key])
            : action;
        context.store.write(`pilot.${key}`, nextValue);
        return { ...previous, [key]: nextValue };
      }),
  ];
}

export function useReturnOrigin(scopeKey: string | null): ReturnOrigin | undefined {
  const context = useContext(PilotNavigationContext);
  if (!context || !scopeKey) return undefined;
  return (
    context.origins[scopeKey] ??
    context.store.readLru<ReturnOrigin | undefined>("nav.origins", scopeKey, undefined)
  );
}

export function useProjectListReturn(projectId: number): "/quotations" | "/acceptances" | "/projects" {
  const context = useContext(PilotNavigationContext);
  return context?.quotationProject === String(projectId)
    ? "/quotations"
    : context?.acceptanceProject === String(projectId)
      ? "/acceptances"
      : "/projects";
}

export function useProjectBackTarget(projectId: number): { path: string; label: string } {
  const listReturn = useProjectListReturn(projectId);
  const origin = useReturnOrigin(`project:${projectId}`);
  if (listReturn === "/quotations") return { path: "/quotations", label: "返回报价列表" };
  if (listReturn === "/acceptances") return { path: "/acceptances", label: "返回验收列表" };
  if (origin) {
    if (origin.pathname === "/applications") return { path: "/applications", label: "返回立项申请" };
    if (origin.pathname === "/project-people") return { path: origin.path, label: "返回在项人员" };
    const parentProject = /^\/projects\/([1-9]\d*)(?:\/.*)?$/.exec(origin.pathname);
    if (parentProject && Number(parentProject[1]) !== projectId) {
      return { path: origin.path, label: "返回父项目" };
    }
    if (/^\/workbench\/reports\/[1-9]\d*$/.test(origin.pathname)) {
      return { path: origin.path, label: "返回周报详情" };
    }
    if (origin.pathname === "/todos") return { path: "/todos", label: "返回待办中心" };
    if (/^\/todos\/[1-9]\d*$/.test(origin.pathname)) {
      return { path: origin.path, label: "返回待办详情" };
    }
  }
  return { path: "/projects", label: "返回项目列表" };
}

export function useQuotationReturn(projectId: number): string {
  const context = useContext(PilotNavigationContext);
  return context?.quotationReturn?.projectId === String(projectId)
    ? context.quotationReturn.path
    : "/quotations";
}
