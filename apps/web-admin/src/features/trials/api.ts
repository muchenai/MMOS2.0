import type { components } from "@enterprise-erp/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../../shared/api/result";

type Schema = components["schemas"];
export type Trial = Schema["TrialOut"];
export type TrialProject = Schema["ProjectOut"];
export type TrialResultInput = Schema["TrialResultInput"];
export type TrialCorrection = Schema["TrialCorrection"];

export const trialApi = {
  project: (projectId: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/projects/{project_id}", {
        params: { path: { project_id: projectId } },
        signal,
      }),
    ),
  detail: (projectId: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/trial", {
        params: { path: { project_id: projectId } },
        signal,
      }),
    ),
  recordResult: (trialId: number, body: TrialResultInput) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/result", {
        params: { path: { trial_id: trialId } },
        body,
      }),
    ),
  correct: (trialId: number, body: TrialCorrection) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/correction", {
        params: { path: { trial_id: trialId } },
        body,
      }),
    ),
  completeRetrospective: (trialId: number, version: number) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/trials/{trial_id}/retrospective/complete",
        {
          params: { path: { trial_id: trialId } },
          body: { version },
        },
      ),
    ),
};
