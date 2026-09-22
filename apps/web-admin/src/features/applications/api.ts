import type { components } from "@enterprise-erp/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../../shared/api/result";

export type Application = components["schemas"]["InitiationApplicationOut"];
export type ApplicationPage =
  components["schemas"]["InitiationApplicationPage"];
export type ApplicationStatus = Application["status"];
export type ApplicationUpdate = components["schemas"]["ApplicationUpdate"];

export interface ApplicationQuery {
  status?: ApplicationStatus;
  search: string;
  offset: number;
  limit: number;
}

export const applicationApi = {
  list: (query: ApplicationQuery, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/applications", {
        params: { query },
        signal,
      }),
    ),
  detail: (applicationId: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/applications/{application_id}",
        {
          params: { path: { application_id: applicationId } },
          signal,
        },
      ),
    ),
  update: (applicationId: number, body: ApplicationUpdate) =>
    result(
      erpApi.PATCH(
        "/api/v1/annotation-projects/applications/{application_id}",
        {
          params: { path: { application_id: applicationId } },
          body,
        },
      ),
    ),
  submit: (applicationId: number, version: number) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/applications/{application_id}/submit",
        {
          params: { path: { application_id: applicationId } },
          body: { version },
        },
      ),
    ),
  withdraw: (applicationId: number, version: number, reason: string) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/applications/{application_id}/withdraw",
        {
          params: { path: { application_id: applicationId } },
          body: { version, reason },
        },
      ),
    ),
  review: (
    applicationId: number,
    body: components["schemas"]["ApplicationReview"],
  ) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/applications/{application_id}/review",
        { params: { path: { application_id: applicationId } }, body },
      ),
    ),
};
