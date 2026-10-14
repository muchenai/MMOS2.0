import type { Schema, Query } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";
export type OutputConfig = Schema["OutputConfigurationOut"];
export const outputApi = {
  list: (query: Query & { state?: string }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/output-sources", { params: { query }, signal })),
  config: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/output-config", { params: { path: { project_id } }, signal })),
  save: (project_id: number, body: Schema["OutputConfigurationInput"]) => result(erpApi.PUT("/api/v1/annotation-projects/projects/{project_id}/output-config", { params: { path: { project_id } }, body })),
  upload: (project_id: number, file: File) => {
    const payload = new FormData(); payload.append("file", file); payload.append("project_id", String(project_id)); payload.append("purpose", "OUTPUT");
    return result(erpApi.POST("/api/v1/integrations/files", { body: { file: file.name, project_id, purpose: "OUTPUT" }, bodySerializer: () => payload }));
  },
};


export const sourceStatus: Record<string, string> = { UNCONFIGURED: "未配置", CONFIGURED: "已校验", DISABLED: "已停用", NEEDS_VALIDATION: "待校验" };
