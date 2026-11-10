import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useWorkspacePolling } from "./useWorkspacePolling";
beforeEach(() => { vi.useFakeTimers(); Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" }); });
afterEach(() => { vi.useRealTimers(); Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" }); });
const options = () => ({ running: true, loading: false, error: undefined as Error | undefined, snapshot: {}, queryKey: "page1", reload: vi.fn() });
it("polls only active settled requests and stops on completion or failure", () => {
 const initial = options(); const { rerender } = renderHook((props) => useWorkspacePolling(props), { initialProps: initial });
 act(() => vi.advanceTimersByTime(5000)); expect(initial.reload).toHaveBeenCalledTimes(1);
 rerender({ ...initial, loading: true }); act(() => vi.advanceTimersByTime(15000)); expect(initial.reload).toHaveBeenCalledTimes(1);
 rerender({ ...initial, snapshot: {}, running: false }); act(() => vi.advanceTimersByTime(5000)); expect(initial.reload).toHaveBeenCalledTimes(1);
 rerender({ ...initial, error: new Error("network") }); act(() => vi.advanceTimersByTime(5000)); expect(initial.reload).toHaveBeenCalledTimes(1);
});
it("pauses hidden pages and checks once on return without overlapping a request", () => {
 const initial = options(); const { rerender } = renderHook((props) => useWorkspacePolling(props), { initialProps: initial });
 act(() => { Object.defineProperty(document, "visibilityState", { value: "hidden" }); document.dispatchEvent(new Event("visibilitychange")); vi.advanceTimersByTime(10000); });
 expect(initial.reload).not.toHaveBeenCalled();
 act(() => { Object.defineProperty(document, "visibilityState", { value: "visible" }); document.dispatchEvent(new Event("visibilitychange")); });
 expect(initial.reload).toHaveBeenCalledTimes(1);
 act(() => document.dispatchEvent(new Event("visibilitychange"))); expect(initial.reload).toHaveBeenCalledTimes(1);
 rerender({ ...initial, loading: true }); act(() => document.dispatchEvent(new Event("visibilitychange"))); expect(initial.reload).toHaveBeenCalledTimes(1);
});
it("enforces a wall-clock deadline even across slow requests, resets only for an explicit refresh or new query", () => {
 const initial = options(); const { result, rerender } = renderHook((props) => useWorkspacePolling(props), { initialProps: initial });
 act(() => vi.advanceTimersByTime(5000)); rerender({ ...initial, loading: true });
 act(() => vi.advanceTimersByTime(120000)); rerender({ ...initial, snapshot: {} }); act(() => vi.advanceTimersByTime(5000)); expect(initial.reload).toHaveBeenCalledTimes(1);
 act(() => result.current()); expect(initial.reload).toHaveBeenCalledTimes(2);
 rerender({ ...initial, loading: true }); rerender({ ...initial, snapshot: {} }); act(() => vi.advanceTimersByTime(5000)); expect(initial.reload).toHaveBeenCalledTimes(3);
 rerender({ ...initial, queryKey: "page2", snapshot: {} }); act(() => vi.advanceTimersByTime(5000)); expect(initial.reload).toHaveBeenCalledTimes(4);
});
it("cancels on unmount", () => { const initial = options(); const { unmount } = renderHook(() => useWorkspacePolling(initial)); unmount(); act(() => vi.advanceTimersByTime(5000)); expect(initial.reload).not.toHaveBeenCalled(); });
it("supports a shorter directory cadence without extending the time budget", () => {
 const initial = { ...options(), intervalMs: 2000 };
 const { rerender } = renderHook(props => useWorkspacePolling(props), { initialProps: initial });
 act(() => vi.advanceTimersByTime(1999)); expect(initial.reload).not.toHaveBeenCalled();
 act(() => vi.advanceTimersByTime(1)); expect(initial.reload).toHaveBeenCalledTimes(1);
 rerender({ ...initial, loading: true });
 act(() => vi.advanceTimersByTime(120000));
 rerender({ ...initial, snapshot: {} });
 act(() => vi.advanceTimersByTime(2000)); expect(initial.reload).toHaveBeenCalledTimes(1);
});
