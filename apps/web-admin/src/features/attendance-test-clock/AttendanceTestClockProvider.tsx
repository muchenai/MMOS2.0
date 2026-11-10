import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../projects/api";
import { testClockApi, type SetTestClock, type TestClockStatus } from "./api";
import { ATTENDANCE_CLOCK_CHANGED, AttendanceClockContext } from "./context";

export function AttendanceTestClockProvider({ enabled, children }: { enabled: boolean; children: ReactNode }) {
  const [data, setData] = useState<TestClockStatus>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);
  const latest = useRef<TestClockStatus | undefined>(undefined);
  const request = useRef<AbortController | null>(null);
  const changing = useRef(false);
  const mounted = useRef(false);
  const accept = useCallback((value: TestClockStatus) => {
    const previous = latest.current;
    latest.current = value;
    setData(value);
    if (previous && (previous.active !== value.active || previous.revision !== value.revision || previous.enabled !== value.enabled))
      window.dispatchEvent(new Event(ATTENDANCE_CLOCK_CHANGED));
  }, []);
  const load = useCallback(async () => {
    if (!enabled || request.current || changing.current) return;
    const controller = new AbortController(); request.current = controller;
    try {
      const value = await testClockApi.get(controller.signal);
      if (controller.signal.aborted || !mounted.current) return;
      accept(value); setError(undefined);
    } catch (cause) {
      if (controller.signal.aborted || !mounted.current) return;
      if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) { latest.current = undefined; setData(undefined); }
      setError("时钟状态刷新失败，请重试；此前状态可能已过期。");
    } finally { if (request.current === controller) request.current = null; }
  }, [enabled, accept]);
  useEffect(() => {
    mounted.current = true;
    const visible = () => { if (document.visibilityState === "visible") void load(); };
    visible();
    const timer = window.setInterval(visible, 30_000);
    window.addEventListener("focus", visible);
    document.addEventListener("visibilitychange", visible);
    return () => {
      mounted.current = false; request.current?.abort(); request.current = null;
      window.clearInterval(timer);
      window.removeEventListener("focus", visible);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [load]);
  useEffect(() => {
    if (!data?.active || !data.expires_at) return;
    // Use the server observation interval, never a browser wall-clock comparison.
    const delay = Math.max(0, Date.parse(data.expires_at) - Date.parse(data.real_now)) + 100;
    const timer = window.setTimeout(() => { if (document.visibilityState === "visible") void load(); }, delay);
    return () => window.clearTimeout(timer);
  }, [data, load]);
  const change = async (body: SetTestClock | { revision: number }) => {
    if (!enabled || !latest.current?.can_manage || changing.current) return false;
    changing.current = true; setPending(true); setError(undefined);
    request.current?.abort(); request.current = null;
    try {
      const value = "business_now" in body ? await testClockApi.set(body) : await testClockApi.reset(body);
      if (!mounted.current) return false;
      accept(value); return true;
    } catch (cause) {
      changing.current = false;
      await load();
      if (mounted.current) setError(cause instanceof ApiError && cause.status === 409
        ? "其他管理员已更改时钟，已重新读取状态，请核对后重试。"
        : "时钟设置失败，请核对当前状态后重试。");
      return false;
    } finally { changing.current = false; if (mounted.current) setPending(false); }
  };
  return <AttendanceClockContext value={{ data: enabled ? data : undefined, error: enabled ? error : undefined, pending, refresh: () => { void load(); }, change }}>{children}</AttendanceClockContext>;
}
