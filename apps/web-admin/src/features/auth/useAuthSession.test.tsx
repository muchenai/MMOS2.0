import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { useAuthSession, type Session } from "./useAuthSession";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get },
  AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));

const cached = {
  authenticated: true,
  configured: true,
  sso_enabled: true,
  user: {
    id: 1,
    display_name: "测试员工",
    employee_no: "E001",
    permissions: [],
  },
} satisfies Session;

beforeEach(() => {
  sessionStorage.clear();
  get.mockReset();
});

it("shows the cached session immediately and still revalidates", async () => {
  sessionStorage.setItem("erp.session", JSON.stringify(cached));
  let finish: (value: { data: Session; response: Response }) => void = () => {};
  get.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  const { result } = renderHook(useAuthSession);
  expect(result.current.loading).toBe(false);
  expect(result.current.session?.user?.display_name).toBe("测试员工");

  await act(async () =>
    finish({ data: cached, response: new Response(null, { status: 200 }) }),
  );
  expect(result.current.session?.authenticated).toBe(true);
  expect(sessionStorage.getItem("erp.session")).toContain("测试员工");
});

it("drops the cached session when the server says logged out", async () => {
  sessionStorage.setItem("erp.session", JSON.stringify(cached));
  get.mockResolvedValue({
    data: { ...cached, authenticated: false, user: null },
    response: new Response(null, { status: 200 }),
  });
  const { result } = renderHook(useAuthSession);
  await waitFor(() => expect(result.current.session?.authenticated).toBe(false));
  expect(sessionStorage.getItem("erp.session")).toBeNull();
});

it("rechecks a pending login avatar and stops as soon as it is available", async () => {
  vi.useFakeTimers();
  try {
    const src = "/api/v1/iam/avatar/" + "d".repeat(64);
    get.mockResolvedValueOnce({
      data: { ...cached, user: { ...cached.user, avatar_refresh_pending: true } },
      response: new Response(),
    }).mockResolvedValue({
      data: { ...cached, user: { ...cached.user, avatar_url: src, avatar_refresh_pending: false } },
      response: new Response(),
    });
    const { result, unmount } = renderHook(useAuthSession);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(result.current.session?.authenticated).toBe(true);
    await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
    expect(result.current.session?.user?.avatar_url).toBe(src);
    await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
    expect(get).toHaveBeenCalledTimes(2);
    unmount();
  } finally {
    vi.useRealTimers();
  }
});

it("cancels pending avatar checks when the session expires", async () => {
  vi.useFakeTimers();
  try {
    get.mockResolvedValue({
      data: { ...cached, user: { ...cached.user, avatar_refresh_pending: true } },
      response: new Response(),
    });
    const { result, unmount } = renderHook(useAuthSession);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    act(() => window.dispatchEvent(new Event("erp:auth-expired")));
    await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
    expect(get).toHaveBeenCalledTimes(1);
    expect(result.current.session?.authenticated).toBe(false);
    unmount();
  } finally {
    vi.useRealTimers();
  }
});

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
