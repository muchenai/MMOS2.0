import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useAuthSession, type Session } from "./useAuthSession";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get },
  AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));

it("a stale session response cannot restore identity after 401", async () => {
  let finish: (value: { data: Session; response: Response }) => void = () => {};
  get.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  const { result } = renderHook(useAuthSession);
  act(() => window.dispatchEvent(new Event("erp:auth-expired")));
  await act(async () =>
    finish({
      data: {
        authenticated: true,
        configured: true,
        sso_enabled: true,
        user: {
          id: 1,
          display_name: "不应恢复",
          employee_no: "E001",
          permissions: [],
        },
      },
      response: new Response(),
    }),
  );
  await waitFor(() => expect(result.current.loading).toBe(false));
  expect(result.current.session?.authenticated).not.toBe(true);
  expect(result.current.error).toContain("登录已失效");
});
