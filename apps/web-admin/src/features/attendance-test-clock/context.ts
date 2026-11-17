import { createContext, useContext, useEffect } from "react";
import type { SetTestClock, TestClockStatus } from "./api";

export const ATTENDANCE_CLOCK_CHANGED = "mmos:attendance-clock-changed";
export const AttendanceClockContext = createContext<{
  data?: TestClockStatus;
  error?: string;
  pending: boolean;
  refresh: () => void;
  change: (body: SetTestClock | { revision: number }) => Promise<boolean>;
} | null>(null);
export const useAttendanceTestClock = () => useContext(AttendanceClockContext);

export function useAttendanceClockRefresh(reload: () => void) {
  useEffect(() => {
    const visible = () => { if (document.visibilityState === "visible") reload(); };
    window.addEventListener(ATTENDANCE_CLOCK_CHANGED, reload);
    window.addEventListener("focus", visible);
    document.addEventListener("visibilitychange", visible);
    return () => {
      window.removeEventListener(ATTENDANCE_CLOCK_CHANGED, reload);
      window.removeEventListener("focus", visible);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [reload]);
}
