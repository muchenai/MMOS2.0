import type { components } from "@mmos/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";

export const MAX_TRAINING_POLICY_DAYS = 365;
export const TRAINING_DAYS_ERROR = `请填写 1～${MAX_TRAINING_POLICY_DAYS} 之间的正整数`;

export function parseTrainingDays(raw: unknown): number | null {
  const text = String(raw ?? "").trim();
  if (!/^\d+$/.test(text)) return null;
  const value = Number(text);
  return Number.isSafeInteger(value) && value >= 1 && value <= MAX_TRAINING_POLICY_DAYS
    ? value
    : null;
}

export type CheckoutInput = components["schemas"]["TrainingCheckoutInput"];
export type ProjectAssessmentInput = components["schemas"]["ProjectTrainingAssessment"];
export type ProjectCandidatePage = components["schemas"]["ProjectCandidatePage"];
export type ProjectCandidateItem = components["schemas"]["ProjectCandidateItem"];
export type ArrivalCandidatePage = components["schemas"]["ArrivalCandidatePage"];
export type ArrivalCandidate = components["schemas"]["ArrivalCandidate"];
export type ArrivalQuery = {
  day?: string;
  unsigned?: boolean;
  q?: string;
  project?: string;
  recruiter?: string;
  first_day_status?: string;
};
export type TrainingCheckoutPage = components["schemas"]["TrainingCheckoutPage"];
export type TrainingCheckoutQuery = {
  page?: number;
  page_size?: number;
  q?: string;
  submitted_from?: string;
  submitted_to?: string;
  intention?: string;
  match_state?: string;
  project?: string;
  training_location?: string;
};

export const projectTrainingApi = {
  projectCandidates: (
    project_id: number,
    query: { q?: string; status?: string; page?: number; page_size?: number },
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET("/api/v1/hr/projects/{project_id}/candidates", {
        params: { path: { project_id }, query },
        signal,
      }),
      false,
    ),
  detail: (candidate_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/hr/candidates/{candidate_id}/project-training", {
        params: { path: { candidate_id } },
        signal,
      }),
    ),
  retryWriteback: (candidate_id: number) =>
    result(
      erpApi.POST("/api/v1/hr/candidates/{candidate_id}/training-writeback/retry", {
        params: { path: { candidate_id } },
      }),
    ),
  repairCalendar: (candidate_id: number) =>
    result(
      erpApi.POST("/api/v1/hr/candidates/{candidate_id}/training-calendar/retry", {
        params: { path: { candidate_id } },
      }),
    ),
  session: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/hr/training-checkout/session", { signal })),
  submitCheckout: (body: CheckoutInput) =>
    result(erpApi.POST("/api/v1/hr/training-checkout", { body })),
  updateCheckout: (body: CheckoutInput) =>
    result(erpApi.PUT("/api/v1/hr/training-checkout", { body })),
  resetCheckoutSession: () =>
    result(erpApi.POST("/api/v1/hr/training-checkout/reset", {})),
  arrivals: (query: ArrivalQuery, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/hr/candidate-arrivals", { params: { query }, signal }),
    ),
  checkouts: (query: TrainingCheckoutQuery, signal: AbortSignal, refreshOnDenied = true) =>
    result(
      erpApi.GET("/api/v1/hr/training-checkouts", {
        params: { query: { page: 1, page_size: 20, ...query } },
        signal,
      }),
      refreshOnDenied,
    ),
  resolve: (checkout_id: string, body: components["schemas"]["CheckoutResolveInput"]) =>
    result(
      erpApi.POST("/api/v1/hr/training-checkouts/{checkout_id}/resolve", {
        params: { path: { checkout_id } },
        body,
      }),
    ),
  assess: (candidate_id: number, body: ProjectAssessmentInput) =>
    result(
      erpApi.POST("/api/v1/hr/candidates/{candidate_id}/project-assessment", {
        params: { path: { candidate_id } },
        body,
      }),
    ),
  policies: (search: string, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/hr/project-training-policies", {
        params: { query: search ? { search } : {} },
        signal,
      }),
    ),
  policy: (project_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/hr/project-training-policies/{project_id}", {
        params: { path: { project_id } },
        signal,
      }),
      // This optional read controls the training action on the personnel tab.
      false,
    ),
  savePolicy: (project_id: number, body: components["schemas"]["TrainingPolicyInput"]) =>
    result(
      erpApi.PUT("/api/v1/hr/project-training-policies/{project_id}", {
        params: { path: { project_id } },
        body,
      }),
    ),
};
