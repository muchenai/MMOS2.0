import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { ApiError, result as apiResult } from "./api";
import { useResource } from "./useResource";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

// Drain app-wide denied-request notifications before another test mounts listeners.
afterEach(async () => { await new Promise<void>((resolve) => setTimeout(resolve, 0)); });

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

it("clears the previous page immediately and ignores a late page response after searching", async () => {
  const first = () => Promise.resolve("第一页");
  let finishPage!: (value: string) => void;
  const second = () => new Promise<string>((resolve) => { finishPage = resolve; });
  let finishSearch!: (value: string) => void;
  const search = () => new Promise<string>((resolve) => { finishSearch = resolve; });
  const { result, rerender } = renderHook(({ load }) => useResource(load), { initialProps: { load: first } });
  await waitFor(() => expect(result.current.data).toBe("第一页"));
  rerender({ load: second });
  expect(result.current.loading).toBe(true);
  expect(result.current.data).toBeUndefined();
  expect(result.current.loadedAt).toBeUndefined();
  rerender({ load: search });
  await act(async () => finishSearch("搜索结果"));
  await act(async () => finishPage("第二页"));
  expect(result.current.data).toBe("搜索结果");
  expect(result.current.loading).toBe(false);
});

it("does not revive an earlier result when switching back before the next query settles", async () => {
  let requests = 0;
  const first = () => ++requests === 1 ? Promise.resolve("原始结果") : new Promise<string>(() => {});
  const second = () => new Promise<string>(() => {});
  const { result, rerender } = renderHook(({ load }) => useResource(load, { preserveDataOnReload: true }), {
    initialProps: { load: first },
  });
  await waitFor(() => expect(result.current.data).toBe("原始结果"));
  rerender({ load: second });
  rerender({ load: first });
  rerender({ load: first });
  expect(result.current.loading).toBe(true);
  expect(result.current.data).toBeUndefined();
  expect(requests).toBe(2);
});

it("never restores another query's data or error when a replacement fails", async () => {
  const first = () => Promise.resolve("旧结果");
  const failure = () => Promise.reject<string>(new Error("加载中断"));
  const { result, rerender } = renderHook(({ load }) => useResource(load, { preserveDataOnError: true }), {
    initialProps: { load: first },
  });
  await waitFor(() => expect(result.current.data).toBe("旧结果"));
  rerender({ load: failure });
  await waitFor(() => expect(result.current.error?.message).toBe("加载中断"));
  expect(result.current.data).toBeUndefined();
  rerender({ load: () => new Promise<string>(() => {}) });
  expect(result.current.error).toBeUndefined();
  expect(result.current.loading).toBe(true);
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
    await new Promise<void>((resolve) => setTimeout(resolve, 0));
    resolvers[0]("stale record");
  });
  expect(result.current.data).toBeUndefined();
  await waitFor(() => expect(resolvers).toHaveLength(2));
  await act(async () => resolvers[1]("current record"));
  expect(result.current.data).toBe("current record");
});

it.each([401, 403, 404].flatMap((status) => ["before replacement", "after replacement"].flatMap((phase) => [true, false].map((canEdit) => ({ status, phase, canEdit })))))(
  "ignores obsolete $status $phase and uses the new object can_edit=$canEdit",
  async ({ status, phase, canEdit }) => {
    const pending: { resolve: (value: { can_edit: boolean }) => void; reject: (error: Error) => void; signal: AbortSignal }[] = [];
    const loader = (signal: AbortSignal) => new Promise<{ can_edit: boolean }>((resolve, reject) => pending.push({ resolve, reject, signal }));
    const { result } = renderHook(() => useResource(loader, { refreshOnPermissionsChanged: true }));
    await act(async () => {
      window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT));
      if (phase === "before replacement") {
        expect(pending[0].signal.aborted).toBe(false);
        pending[0].reject(new ApiError(status, "superseded failure"));
      }
    });
    expect(result.current.error).toBeUndefined();
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(pending).toHaveLength(2));
    if (phase === "after replacement") {
      await act(async () => pending[0].reject(new ApiError(status, "superseded failure")));
      expect(result.current.error).toBeUndefined();
    }
    await act(async () => pending[1].resolve({ can_edit: canEdit }));
    expect(result.current.data).toEqual({ can_edit: canEdit });
    expect(result.current.error).toBeUndefined();
    expect(result.current.loading).toBe(false);
  },
);

it("a superseded result() 403 cannot make the replacement terminal", async () => {
  const responses: ((response: { data?: string; response: Response }) => void)[] = [];
  const loader = () => apiResult<string>(new Promise((resolve) => responses.push(resolve)));
  const { result } = renderHook(() => useResource(loader, { refreshOnPermissionsChanged: true }));
  await act(async () => {
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT));
    responses[0]({ response: new Response(null, { status: 403 }) });
  });
  expect(result.current.error).toBeUndefined();
  await act(async () => { await new Promise<void>((resolve) => setTimeout(resolve, 0)); });
  // Its delayed global notification may revalidate the replacement again, but cannot deny it.
  await act(async () => responses.at(-1)!({ data: "current authority", response: new Response() }));
  expect(result.current.data).toBe("current authority");
  expect(result.current.error).toBeUndefined();
});

it("co-settled forbidden reads both become terminal without mutually reloading", async () => {
  type Reply = { data?: string; response: Response };
  const firstResponses: ((value: Reply) => void)[] = [];
  const secondResponses: ((value: Reply) => void)[] = [];
  const firstLoader = () => apiResult<string>(new Promise((resolve) => firstResponses.push(resolve)));
  const secondLoader = () => apiResult<string>(new Promise((resolve) => secondResponses.push(resolve)));
  const { result } = renderHook(() => ({
    first: useResource(firstLoader, { refreshOnPermissionsChanged: true }),
    second: useResource(secondLoader, { refreshOnPermissionsChanged: true }),
  }));
  await act(async () => {
    firstResponses[0]({ response: new Response(null, { status: 403 }) });
    secondResponses[0]({ response: new Response(null, { status: 403 }) });
  });
  expect(result.current.first.error).toBeInstanceOf(ApiError);
  expect(result.current.second.error).toBeInstanceOf(ApiError);
  await act(async () => { await new Promise<void>((resolve) => setTimeout(resolve, 0)); });
  expect(firstResponses).toHaveLength(1);
  expect(secondResponses).toHaveLength(1);
  expect(result.current.first.loading).toBe(false);
  expect(result.current.second.loading).toBe(false);
  expect(result.current.first.error).toBeInstanceOf(ApiError);
  expect(result.current.second.error).toBeInstanceOf(ApiError);
});

it("delayed denial notification survives owner unmount but only refreshes mounted listeners", async () => {
  let finishDenied!: (value: { response: Response }) => void;
  let deniedCalls = 0;
  const deniedLoader = () => {
    deniedCalls++;
    return apiResult<string>(new Promise((resolve) => { finishDenied = resolve; }));
  };
  const peerResponses: ((value: string) => void)[] = [];
  const peerLoader = () => new Promise<string>((resolve) => peerResponses.push(resolve));
  const owner = renderHook(() => useResource(deniedLoader, { refreshOnPermissionsChanged: true }));
  const peer = renderHook(() => useResource(peerLoader, { refreshOnPermissionsChanged: true }));
  await act(async () => {
    finishDenied({ response: new Response(null, { status: 403 }) });
    await Promise.resolve();
    owner.unmount();
  });
  await waitFor(() => expect(peerResponses).toHaveLength(2));
  await act(async () => {
    peerResponses[0]("stale peer");
    peerResponses[1]("current peer");
  });
  expect(peer.result.current.data).toBe("current peer");
  expect(deniedCalls).toBe(1);
});

it("quiet refresh keeps settled data on network failure but clears it for a new query", async () => {
 let fail!: (error: Error) => void;
 let calls = 0;
 const loader = () => ++calls === 1 ? Promise.resolve("previous") : new Promise<string>((_, reject) => { fail = reject; });
 const { result, rerender } = renderHook(({ load }) => useResource(load, { preserveDataOnReload: true, preserveDataOnError: true }), { initialProps: { load: loader } });
 await waitFor(() => expect(result.current.data).toBe("previous"));
 act(() => result.current.reload());
 expect(result.current.data).toBe("previous");
 await act(async () => fail(new Error("offline")));
 expect(result.current.data).toBe("previous"); expect(result.current.error?.message).toBe("offline");
 rerender({ load: () => new Promise<string>(() => {}) });
 expect(result.current.data).toBeUndefined(); expect(result.current.loading).toBe(true);
});
it.each([401, 403, 404])("quiet refresh never retains protected data after %s", async (status) => {
 let calls = 0;
 const loader = () => ++calls === 1 ? Promise.resolve("protected") : Promise.reject(new ApiError(status, "denied"));
 const { result } = renderHook(() => useResource(loader, { preserveDataOnReload: true, preserveDataOnError: true, refreshOnPermissionsChanged: true }));
 await waitFor(() => expect(result.current.data).toBe("protected"));
 act(() => result.current.reload());
 await waitFor(() => expect(result.current.error).toBeInstanceOf(ApiError));
 expect(result.current.data).toBeUndefined();
});

it("a late mutation denial for the old filter cannot cancel the new query", async () => {
  const first = () => Promise.resolve("previous");
  let finish!: (data: string) => void;
  const next = () => new Promise<string>((resolve) => { finish = resolve; });
  const { result, rerender } = renderHook(({ load }) => useResource(load), { initialProps: { load: first } });
  await waitFor(() => expect(result.current.data).toBe("previous"));
  const rejectPrevious = result.current.deny;
  rerender({ load: next });
  act(() => rejectPrevious(new ApiError(404, "no longer available")));
  await act(async () => finish("current"));
  expect(result.current.data).toBe("current");
});

it("switching resetKey after a 403 denial clears terminal denial while same-key loader changes stay closed", async () => {
  let calls = 0;
  const forbidden = () => {
    calls += 1;
    return apiResult<string>(
      Promise.resolve({ error: { detail: "无权查看" }, response: new Response(null, { status: 403 }) }),
    );
  };
  const sameScopeNewLoader = () => {
    calls += 1;
    return Promise.resolve("不应自动重发");
  };
  const authorized = () => {
    calls += 1;
    return Promise.resolve("有权限的新项目资料");
  };
  const { result, rerender } = renderHook(
    ({ load, resetKey }) => useResource(load, { refreshOnPermissionsChanged: true, resetKey }),
    { initialProps: { load: forbidden, resetKey: "target-A" } },
  );
  await waitFor(() => expect(result.current.error).toBeInstanceOf(ApiError));
  rerender({ load: sameScopeNewLoader, resetKey: "target-A" });
  await act(async () => { await new Promise<void>((resolve) => setTimeout(resolve, 0)); });
  expect(calls).toBe(1);
  expect(result.current.error).toBeInstanceOf(ApiError);
  rerender({ load: authorized, resetKey: "target-B" });
  await waitFor(() => expect(result.current.data).toBe("有权限的新项目资料"));
  expect(result.current.error).toBeUndefined();
  expect(result.current.loading).toBe(false);
  expect(calls).toBe(2);
});
