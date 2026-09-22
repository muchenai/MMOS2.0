import type { components } from "@enterprise-erp/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../../shared/api/result";

export type Application = components["schemas"]["InitiationApplicationOut"];
export type ApplicationPage =
  components["schemas"]["InitiationApplicationPage"];
export type ApplicationStatus = Application["status"];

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
};
