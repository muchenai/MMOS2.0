/* eslint-disable react-refresh/only-export-components */
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button } from "antd";
import { PageState } from "@enterprise-erp/ui";
import { ApiError } from "./api/result";

export function useResource<T>(loader: (signal: AbortSignal) => Promise<T>) {
  const [state, setState] = useState<{
    data?: T;
    error?: Error;
    loading: boolean;
  }>({ loading: true });
  const [revision, setRevision] = useState(0);
  const generation = useRef(0);
  const reload = useCallback(() => {
    generation.current++;
    setState({ loading: true });
    setRevision((n) => n + 1);
  }, []);
  const deny = useCallback((error: Error) => {
    generation.current++;
    setState({ loading: false, error });
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    const token = ++generation.current;
    void loader(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted && token === generation.current)
          setState({ loading: false, data });
      },
      (error: unknown) => {
        if (!controller.signal.aborted && token === generation.current)
          setState({
            loading: false,
            error: error instanceof Error ? error : new Error("加载失败"),
          });
      },
    );
    return () => {
      controller.abort();
    };
  }, [loader, revision]);
  return { ...state, reload, deny };
}

export function useMutation(onDenied?: (error: Error) => void) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Error>();
  const lock = useRef(false);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  async function run<T>(work: () => Promise<T>, success: (data: T) => void) {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(undefined);
    try {
      const data = await work();
      if (active.current) success(data);
    } catch (cause) {
      if (active.current) {
        const next =
          cause instanceof Error ? cause : new Error("请求未完成，请重试。");
        setError(next);
        if (next instanceof ApiError && [401, 403, 404].includes(next.status))
          onDenied?.(next);
      }
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  }
  return { pending, error, run };
}

export function ResourceState({
  error,
  reload,
}: {
  error?: Error;
  reload: () => void;
}) {
  if (!error) return <PageState state="loading" />;
  return (
    <Alert
      type="error"
      showIcon
      title={
        error instanceof ApiError && [401, 403, 404].includes(error.status)
          ? "当前无权访问或记录不存在，已清除页面资料。"
          : error.message
      }
      action={<Button onClick={reload}>刷新</Button>}
    />
  );
}
