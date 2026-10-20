/// <reference types="node" />
import { createRequire } from "node:module";
import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

// Exercise the exact hook used by Ant Design, not a replacement mock.
const requireAnt = createRequire(createRequire(import.meta.url).resolve("antd"));
const { default: useDelayState } = requireAnt("@rc-component/util/lib/hooks/useDelayState") as {
  default: (initial: number) => [number, (value: number, delay: { ms: number } | { frame: number }) => void];
};

afterEach(() => vi.useRealTimers());

it.each([{ ms: 100 }, { frame: 1 }])("cancels pending Ant Design delayed updates on unmount: %j", delay => {
  vi.useFakeTimers();
  const { result, unmount } = renderHook(() => useDelayState(0));
  act(() => result.current[1](1, delay));
  expect(vi.getTimerCount()).toBe(1);
  unmount();
  expect(vi.getTimerCount()).toBe(0);
});

it("keeps the latest delayed update while the component is mounted", () => {
  vi.useFakeTimers();
  const { result } = renderHook(() => useDelayState(0));
  act(() => { result.current[1](1, { ms: 100 }); result.current[1](2, { ms: 100 }); });
  act(() => vi.advanceTimersByTime(100));
  expect(result.current[0]).toBe(2);
});
