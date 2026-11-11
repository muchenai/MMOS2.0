import { beforeEach, expect, it, vi } from "vitest";
import { runtimeStatus } from "./api";
import { ApiError } from "../projects/api";
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
beforeEach(() => get.mockReset());
it("uses the generated GET endpoint and forwards caller cancellation", async () => {
  get.mockResolvedValue({ data: { checked_at: "observed" }, response: new Response(null, { status: 200 }) });
  const controller = new AbortController();
  await expect(runtimeStatus(controller.signal)).resolves.toEqual({ checked_at: "observed" });
  expect(get).toHaveBeenCalledWith("/api/v1/integrations/runtime-status", { signal: controller.signal });
});
it.each([401, 403])("preserves API %s for sensitive-state clearing", async status => {
  get.mockResolvedValue({ error: { detail: "denied" }, response: new Response(null, { status }) });
  const failure = await runtimeStatus(new AbortController().signal).catch(error => error);
  expect(failure).toBeInstanceOf(ApiError); expect(failure.status).toBe(status);
});
