import type { components } from "@mmos/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";

type Schema = components["schemas"];
export type RecruitmentForm = Schema["RecruitmentForm"];
export type RecruitmentOptions = Schema["RecruitmentOptions"];
export type RecruitmentRequest = Schema["RecruitmentRequestOut"];
export type RecruitmentDelivery = Schema["RecruitmentDeliveryOut"];
export type RecruitmentBatch = Schema["RecruitmentAssignmentBatch"];
export const recruitmentApi = {
  options: (signal?: AbortSignal, projectId?: number, refreshOnDenied = true, trialId?: number) => result(erpApi.GET("/api/v1/hr/recruitment-requests/options", { params: { query: { project_id: projectId, trial_id: trialId } }, signal }), refreshOnDenied),
  list: (query: { project_id?: number; search?: string; status?: string; hr_person_id?: number; submitted_from?: string; submitted_to?: string; delivery_status?: string; offset: number; limit: number }, signal?: AbortSignal) => result(erpApi.GET("/api/v1/hr/recruitment-requests", { params: { query }, signal })),
  detail: (id: number, signal?: AbortSignal, projectId?: number) => result(erpApi.GET("/api/v1/hr/recruitment-requests/{request_id}", { params: { path: { request_id: id }, query: { project_id: projectId } }, signal })),
  create: (body: Schema["RecruitmentSubmit"]) => result(erpApi.POST("/api/v1/hr/recruitment-requests", { body })),
  resubmit: (id: number, body: Schema["RecruitmentResubmit"]) => result(erpApi.POST("/api/v1/hr/recruitment-requests/{request_id}/resubmit", { params: { path: { request_id: id } }, body })),
  review: (id: number, body: Schema["RecruitmentReview"]) => result(erpApi.POST("/api/v1/hr/recruitment-requests/{request_id}/review", { params: { path: { request_id: id } }, body })),
  assign: (body: Schema["RecruitmentAssign"]) => result(erpApi.POST("/api/v1/hr/recruitment-requests/assign", { body })),
  reassign: (id: number, body: Schema["RecruitmentReassign"]) => result(erpApi.POST("/api/v1/hr/recruitment-requests/{request_id}/reassign", { params: { path: { request_id: id } }, body })),
  retry: (id: number, deliveryId?: number) => result(erpApi.POST("/api/v1/hr/recruitment-requests/{request_id}/retry", { params: { path: { request_id: id }, query: { delivery_id: deliveryId } } })),
};
