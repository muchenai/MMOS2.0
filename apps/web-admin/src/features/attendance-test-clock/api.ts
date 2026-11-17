import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";

export type TestClockStatus = Schema["AttendanceTestClockStatus"];
export type SetTestClock = { business_now: string; duration_minutes: number; revision: number; acknowledge_business_data?: boolean };
export const testClockApi = {
  get: (signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/attendance/test-clock", { signal })),
  set: (body: SetTestClock) => result(erpApi.PUT("/api/v1/annotation-projects/attendance/test-clock", { body: { ...body, acknowledge_business_data: body.acknowledge_business_data ?? false } })),
  reset: (body: { revision: number }) => result(erpApi.POST("/api/v1/annotation-projects/attendance/test-clock/reset", { body })),
};
