import type { paths } from "@mmos/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";

export type PeopleDashboardQuery =
  NonNullable<paths["/api/v1/hr/people-dashboard"]["get"]["parameters"]["query"]>;
export type PeopleDashboardDetailsQuery =
  NonNullable<paths["/api/v1/hr/people-dashboard/details"]["get"]["parameters"]["query"]>;

export const peopleDashboardApi = {
  read: (query: PeopleDashboardQuery, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/hr/people-dashboard", { params: { query }, signal })),
  details: (query: PeopleDashboardDetailsQuery, signal?: AbortSignal) =>
    result(erpApi.GET("/api/v1/hr/people-dashboard/details", { params: { query }, signal })),
};
