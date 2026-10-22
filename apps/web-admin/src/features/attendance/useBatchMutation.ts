import { useEffect, useRef, useState } from "react";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

export function useBatchMutation(
  onDenied: (error: Error) => void,
  onConflict?: () => void,
) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const epoch = useRef(0),
    lock = useRef(false),
    active = useRef(true);
  useEffect(() => {
    active.current = true;
    const clear = () => {
      epoch.current++;
      active.current = false;
      setError("");
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => {
      active.current = false;
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    };
  }, []);
  async function run<T>(work: () => Promise<T>, saved: (data: T) => void) {
    if (lock.current || !active.current) return;
    lock.current = true;
    const generation = epoch.current;
    setPending(true);
    setError("");
    try {
      const value = await work();
      if (active.current && generation === epoch.current) saved(value);
    } catch (cause) {
      if (!active.current || generation !== epoch.current) return;
      if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) {
        active.current = false;
        epoch.current++;
        onDenied(cause);
      } else {
        if (cause instanceof ApiError && cause.status === 409) onConflict?.();
        setError(
          cause instanceof ApiError && cause.status === 409
            ? "预览已变化或已有待处理申请，请重新预览后确认。"
            : cause instanceof ApiError && cause.status === 422
              ? "请核对月份、链接、岗位和异常确认后重试。"
              : "请求结果尚未确认，请重试；相同请求不会重复提交。",
        );
      }
    } finally {
      lock.current = false;
      if (active.current && generation === epoch.current) setPending(false);
    }
  }
  return { pending, error, run };
}
