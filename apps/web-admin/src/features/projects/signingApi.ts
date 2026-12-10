import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "./api";

export const signingApi = {
  detail: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/signing", { params: { path: { project_id } }, signal })),
  save: (project_id: number, body: Schema["ProjectSigningUpdate"]) => result(erpApi.PUT("/api/v1/annotation-projects/projects/{project_id}/signing", { params: { path: { project_id } }, body })),
  todos: (
    offset: number,
    signal: AbortSignal,
    limit = 20,
    filters: { status?: "OPEN" | "DONE" | "CANCELLED"; search?: string } = {},
  ) => {
    const query = {
      offset,
      limit,
      ...(filters.status && filters.status !== "OPEN" ? { status: filters.status } : {}),
      ...(filters.search ? { search: filters.search } : {}),
    };
    return result(erpApi.GET("/api/v1/annotation-projects/project-signing-todos", { params: { query }, signal }));
  },
};
