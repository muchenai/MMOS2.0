import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";

export function runtimeStatus(signal: AbortSignal) {
  return result(erpApi.GET("/api/v1/integrations/runtime-status", { signal }));
}
