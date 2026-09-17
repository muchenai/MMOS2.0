import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { ApiError } from "./api";
import { useResource } from "./useResource";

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
