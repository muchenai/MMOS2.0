import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { ApiError, result as apiResult } from "./api";
import { useResource } from "./useResource";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

it("revoking access invalidates an already in-flight read even if transport ignores abort", async () => {
  let resolve: (value: string) => void = () => undefined;
  const loader = () =>
    new Promise<string>((done) => {
      resolve = done;
    });
  const { result } = renderHook(() => useResource(loader));
  act(() => result.current.deny(new ApiError(403, "已撤销")));
  await act(async () => resolve("工资与项目资料"));
  expect(result.current.data).toBeUndefined();
  expect(result.current.error).toBeInstanceOf(ApiError);
});

it("refresh does not accept an older response over the current record", async () => {
  const resolvers: ((value: string) => void)[] = [];
  const loader = () => new Promise<string>((done) => resolvers.push(done));
  const { result } = renderHook(() => useResource(loader));
  act(() => result.current.reload());
  await waitFor(() => expect(resolvers).toHaveLength(2));
  await act(async () => resolvers[1]("新的 PM"));
  await act(async () => resolvers[0]("旧的 PM"));
  expect(result.current.data).toBe("新的 PM");
});

it.each(["initial", "reload"])("permission change invalidates the %s in-flight response even when transport ignores abort", async (phase) => {
  const resolvers: ((value: { can_edit: boolean }) => void)[] = [];
  const loader = () => new Promise<{ can_edit: boolean }>((done) => resolvers.push(done));
  const { result } = renderHook(() => useResource(loader, { refreshOnPermissionsChanged: true }));
  if (phase === "reload") {
    await act(async () => resolvers[0]({ can_edit: true }));
    act(() => result.current.reload());
  }
  const old = resolvers.at(-1)!;
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await act(async () => old({ can_edit: true }));
  expect(result.current.data).toBeUndefined();
  expect(result.current.loading).toBe(true);
  await act(async () => resolvers.at(-1)!({ can_edit: false }));
  expect(result.current.data).toEqual({ can_edit: false });
});

it("permission events cannot clear terminal denial but explicit retry can", async () => {
  const resolvers: ((value: string) => void)[] = [];
  const loader = () => new Promise<string>((done) => resolvers.push(done));
  const { result } = renderHook(() => useResource(loader, { refreshOnPermissionsChanged: true }));
  const error = new ApiError(403, "已撤权");
  act(() => {
    result.current.deny(error);
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT));
  });
  await act(async () => resolvers[0]("旧资料"));
  expect(result.current.error).toBe(error);
  expect(result.current.data).toBeUndefined();
  expect(resolvers).toHaveLength(1);
  act(() => result.current.reload());
  await act(async () => resolvers[1]("新资料"));
  expect(result.current.data).toBe("新资料");
});

it("an initial forbidden read cannot trigger an automatic permission-refresh loop", async () => {
  let calls = 0;
  const loader = () => {
    calls++;
    if (calls > 2) return new Promise<string>(() => {});
    return apiResult<string>(Promise.resolve({ error: { detail: "已撤权" }, response: new Response(null, { status: 403 }) }));
  };
  const { result } = renderHook(() => useResource(loader, { refreshOnPermissionsChanged: true }));
  await waitFor(() => expect(result.current.error).toBeInstanceOf(ApiError));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await act(async () => { await new Promise<void>((resolve) => setTimeout(resolve, 0)); });
  expect(result.current.error).toBeInstanceOf(ApiError);
  expect(result.current.data).toBeUndefined();
  expect(calls).toBe(1);
});

it("another request's denial invalidates and refreshes this resource without making it terminal", async () => {
  const resolvers: ((value: string) => void)[] = [];
  const loader = () => new Promise<string>((done) => resolvers.push(done));
  const { result } = renderHook(() => useResource(loader, { refreshOnPermissionsChanged: true }));
  await act(async () => {
    await expect(apiResult(Promise.resolve({ response: new Response(null, { status: 403 }) }))).rejects.toBeInstanceOf(ApiError);
    resolvers[0]("stale record");
  });
  expect(result.current.data).toBeUndefined();
  await waitFor(() => expect(resolvers).toHaveLength(2));
  await act(async () => resolvers[1]("current record"));
  expect(result.current.data).toBe("current record");
});
